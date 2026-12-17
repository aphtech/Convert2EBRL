#  Copyright (c) 2024. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""Module used when defining a plugin."""
import os
import shutil
from abc import abstractmethod, ABC
from collections import Counter, deque
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, UTC
from importlib import resources
from importlib.metadata import entry_points
from mimetypes import MimeTypes
from pathlib import Path
from typing import Sequence, AnyStr
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

import lxml.html
from lxml import etree
from lxml.builder import ElementMaker

from brf2ebrl.parser import Parser
from brf2ebrl.utils import list_sub_paths
from brf2ebrl.utils.back_translation import back_translate_page_number
from brf2ebrl.utils.ebrl import create_navigation_html, PageRef, HeadingRef
from brf2ebrl.utils.metadata import MetadataItem, ensure_default_metadata
from brf2ebrl.utils.opf import PACKAGE, METADATA, MANIFEST, SPINE, ITEM, ITEMREF, META, FORMAT, \
    OPF_NAMESPACE, DC_NAMESPACE

_HEADING_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6")
# Extensions of a print HTML file, which a plugin may accept in place of the BRFs.
PRINT_HTML_EXTENSIONS = (".htm", ".html")


def _local_name(element) -> str | None:
    return etree.QName(element).localname if isinstance(element.tag, str) else None


def is_print_html(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in PRINT_HTML_EXTENSIONS


def check_input_files(plugin: "Plugin", input_files: Sequence[str]) -> str | None:
    """Why the inputs cannot be converted by the plugin, or None when they can.

    A print HTML file is only accepted by a plugin that converts print HTML, and only on its own:
    mixed with BRFs it would become an extra volume repeating the issue."""
    html_files = [f for f in input_files if is_print_html(f)]
    if not html_files:
        return None
    if not plugin.print_html_input:
        return f"The {plugin.name} converter cannot convert print HTML files, choose BRF files instead."
    if len(input_files) > 1:
        return "Choose either the BRF files or one print HTML file, not both."
    return None


def find_plugins():
    return {k: v for k, v in {ep.name: ep.load() for ep in (entry_points(group="brf2ebrl.plugins"))}.items()
            if isinstance(v, Plugin)}


class Bundler(ABC):
    """Base class for bundlers"""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    @abstractmethod
    def write_file(self, name: str, path: Path, add_to_spine: bool):
        """Write an existing file to the bundle."""
        pass

    @abstractmethod
    def write_str(self, name: str, data: AnyStr, add_to_spine: bool):
        """Write a file containing the content to the bundle."""
        pass

    def write_image(self, name: str, filename: str):
        """Write an image file to the bundle"""
        self.write_file(name, Path(filename), False)

    def write_volume(self, name: str, data: AnyStr):
        """Write a volume to the bundle."""
        self.write_str(name, data, True)

    @abstractmethod
    def close(self):
        """Close the bundle."""
        pass


_MIMETYPES = MimeTypes()
_OPF_NAME = "package.opf"


def _create_container_xml(opf_name: str):
    e = ElementMaker(namespace="urn:oasis:names:tc:opendocument:xmlns:container",
                     nsmap={None: "urn:oasis:names:tc:opendocument:xmlns:container"})
    container = e.container({"version": "1.0"},
                            e.rootfiles(
                                e.rootfile({"full-path": opf_name, "media-type": "application/oebps-package+xml"})
                            )
                            )
    return etree.tostring(container, xml_declaration=True, encoding="UTF-8", pretty_print=True)


@dataclass(frozen=True)
class OpfFileEntry:
    media_type: str
    in_spine: bool
    tactile_graphic: bool = False
    is_nav_document: bool = False


EBRAILLE_FORMAT = "eBraille 1.0"
# Tactile graphic formats allowed in a11y:tactileGraphics, keyed by media type.
_TACTILE_GRAPHIC_FORMATS = {"image/jpeg": "JPG", "image/png": "PNG", "image/svg+xml": "SVG", "application/pdf": "PDF"}


def _tactile_graphics_value(file_entries: dict[str, OpfFileEntry]) -> str:
    """a11y:tactileGraphics value: "none", or the formats used, most used first (e.g. "PNG, PDF")."""
    def format_name(media_type: str) -> str:
        if media_type in _TACTILE_GRAPHIC_FORMATS:
            return _TACTILE_GRAPHIC_FORMATS[media_type]
        extension = _MIMETYPES.guess_extension(media_type)
        return extension[1:].upper() if extension else media_type
    counts = Counter(format_name(d.media_type) for d in file_entries.values() if d.tactile_graphic)
    if not counts:
        return "none"
    return ", ".join(f for f, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def _create_opf_str(file_entries: dict[str, OpfFileEntry],
                    metadata_entries: Iterable[MetadataItem] = ()) -> bytes:
    files_list = [(f"file{i}", n, d.media_type, d.in_spine, d.is_nav_document) for i, (n, (d)) in
                  enumerate(file_entries.items())]
    opf = PACKAGE(
        {"unique-identifier": "bookid", "version": "3.0"},
        METADATA(
            # Auto generated metadata
            FORMAT(EBRAILLE_FORMAT),
            META({"property": "dcterms:modified"}, datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")),
            META({"property": "a11y:tactileGraphics"}, _tactile_graphics_value(file_entries)),
            # User defined metadata
            *[x.to_xml() for x in ensure_default_metadata(metadata_entries)],
        ),
        MANIFEST(
            *[ITEM({"id": i, "href": n, "media-type": t, **({"properties": "nav"} if nav else {})}) for i, n, t, _, nav
              in files_list]),
        SPINE(*[ITEMREF({"idref": i}) for i, _, _, s, _ in files_list if s])
    )
    # The package's unique-identifier attribute must reference the id of a dc:identifier element.
    identifier = opf.find(f"{{{OPF_NAMESPACE}}}metadata/{{{DC_NAMESPACE}}}identifier")
    if identifier is not None:
        identifier.set("id", "bookid")
    return etree.tostring(opf, xml_declaration=True, pretty_print=True, encoding="UTF-8")


class EBrlZippedBundler(Bundler):
    def __init__(self, name: str, metadata_entries: Iterable[MetadataItem] = (), *args, **kwargs):
        self._files: dict[str, OpfFileEntry] = {}
        self.metadata_entries = metadata_entries
        self._zipfile = ZipFile(name, 'w', compression=ZIP_DEFLATED)
        self._zipfile.writestr("mimetype", b"application/epub+zip", compress_type=ZIP_STORED)
        files = resources.files("brf2ebrl.ebrl.static")
        for k, v in list_sub_paths(files):
            if v.is_file():
                self.write_file("/".join(k[1:]), v, add_to_spine=False)

    def _create_navigation_html(self, opf_name: str) -> str:
        page_refs = []
        headings = deque()
        vols = [k for k, v in self._files.items() if v.in_spine]
        detected_title = None
        for vol_name in vols:
            with self._zipfile.open(vol_name) as f:
                root = lxml.html.parse(f, parser=lxml.html.xhtml_parser).getroot()
                if detected_title is None:
                    detected_title = next((x.text_content for x in root.body.iter()
                                           if _local_name(x) in ("li", *_HEADING_TAGS, "p")), "")
                for element in root.iter():
                    # A volume may be in the XHTML namespace, so compare the element's local name.
                    tag = _local_name(element)
                    if tag in _HEADING_TAGS:
                        heading_id = element.get("id")
                        headings.append(
                            HeadingRef(href=f"{vol_name}#{heading_id}", heading_braille=element.text_content, level=(
                                    _HEADING_TAGS.index(tag) + 1)))
                    elif tag == "span" and element.get("role") == "doc-pagebreak":
                        page_id = element.get("id")
                        page_num_braille = element.text_content()
                        page_refs.append(
                            PageRef(href=f"{vol_name}#{page_id}", page_num_braille=page_num_braille,
                                    title=back_translate_page_number(page_num_braille)))
        if detected_title is None:
            detected_title = ""
        return create_navigation_html(opf_name=opf_name, page_refs=page_refs, heading_refs=headings,
                                      braille_title=detected_title)

    def _add_to_files(self, name, add_to_spine, tactile_graphic: bool, is_nav_document: bool,
                      media_type: str | None = None):
        def get_media_type():
            yield media_type
            yield _MIMETYPES.guess_type(name)[0]
            yield "application/octet-stream"

        media_type = next(m for m in get_media_type() if m is not None)
        self._files[name] = OpfFileEntry(media_type=media_type,
                                         in_spine=add_to_spine, tactile_graphic=tactile_graphic,
                                         is_nav_document=is_nav_document)

    def write_file(self, name: str, path: Path, add_to_spine: bool, tactile_graphic: bool = False,
                   is_nav_document: bool = False, media_type: str | None = None):
        arch_name = Path(name).as_posix()
        with self._zipfile.open(arch_name, mode='w') as dest:
            with path.open(mode='rb') as src:
                shutil.copyfileobj(src, dest)
        self._add_to_files(arch_name, add_to_spine, tactile_graphic=tactile_graphic, is_nav_document=is_nav_document,
                           media_type=media_type)

    def write_str(self, name: str, data: AnyStr, add_to_spine: bool, tactile_graphic: bool = False,
                  is_nav_document: bool = False, media_type: str | None = None):
        arch_name = Path(name).as_posix()
        self._zipfile.writestr(arch_name, data)
        self._add_to_files(arch_name, add_to_spine, tactile_graphic, is_nav_document=is_nav_document,
                           media_type=media_type)

    def write_image(self, name: str, filename: str):
        self.write_file(f"ebraille/{name}", Path(filename), False, tactile_graphic=True)

    def write_volume(self, name: str, data: AnyStr):
        self.write_str(f"ebraille/{name}", data, True, media_type="application/xhtml+xml")

    def close(self):
        try:
            self.write_str("index.html", self._create_navigation_html(_OPF_NAME), True, is_nav_document=True,
                           media_type="application/xhtml+xml")
            self._zipfile.writestr(_OPF_NAME, _create_opf_str(self._files, metadata_entries=self.metadata_entries))
            self._zipfile.writestr("META-INF/container.xml", _create_container_xml(_OPF_NAME))
        finally:
            self._zipfile.close()


class Plugin(ABC):
    """Base class for plugins to convert a BRF to eBraille."""

    def __init__(self, plugin_id: str, name: str):
        self._id = plugin_id
        self._name = name

    @property
    def id(self) -> str:
        """A unique identifier for the plugin"""
        return self._id

    @property
    def name(self) -> str:
        """A name which will be displayed to users"""
        return self._name

    @property
    def print_html_input(self) -> bool:
        """Whether a single print HTML file can be converted in place of the BRFs."""
        return False

    def input_metadata(self, input_files: Sequence[str]) -> list[MetadataItem]:
        """The package metadata that the input files give, such as an issue's title. It fills in the
        metadata the user has not set."""
        return []

    @abstractmethod
    def create_brf_parser(
            self,
            *args,
            **kwargs
    ) -> Sequence[Parser]:
        """Create the parser for converting BRFs into another format"""
        return []

    @abstractmethod
    def file_mapper(self, input_file: str, index: int, *args, **kwargs) -> str:
        """Maps the input file name to the output file name."""
        return os.path.basename(input_file)

    @abstractmethod
    def create_bundler(self, output_file: str, *args, **kwargs) -> Bundler:
        """Creates a bundler for bundling the output"""
        pass


class _DelegatingPluginImpl(Plugin):
    def __init__(self, plugin_id: str, name: str, brf_parser_factory, file_mapper, bundler_factory,
                 print_html_input: bool = False, metadata_reader=None):
        super().__init__(plugin_id, name)
        self._metadata_reader = metadata_reader
        self._brf_parser_factory = brf_parser_factory
        self._file_mapper = file_mapper
        self._bundler_factory = bundler_factory
        self._print_html_input = print_html_input

    @property
    def print_html_input(self) -> bool:
        return self._print_html_input

    def input_metadata(self, input_files: Sequence[str]) -> list[MetadataItem]:
        return self._metadata_reader(input_files) if self._metadata_reader else []

    def create_brf_parser(
            self,
            *args,
            **kwargs
    ) -> Sequence[Parser]:
        return self._brf_parser_factory(*args, **kwargs)

    def file_mapper(self, input_file: str, index: int, *args, **kwargs) -> str:
        return self._file_mapper(input_file=input_file, index=index, *args, **kwargs)

    def create_bundler(self, output_file: str, *args, **kwargs) -> Bundler:
        return self._bundler_factory(output_file, *args, **kwargs)


def create_plugin(plugin_id: str, name: str, brf_parser_factory,
                  file_mapper, bundler_factory=EBrlZippedBundler, print_html_input: bool = False,
                  metadata_reader=None) -> Plugin:
    """Create a plugin by providing the information required.

    With print_html_input the plugin also accepts one print HTML file (see check_input_files); its
    parser factory is then given that file as brf_path and must convert it.

    metadata_reader gives the metadata found in a list of input files (see Plugin.input_metadata)."""
    return _DelegatingPluginImpl(plugin_id, name, brf_parser_factory=brf_parser_factory, file_mapper=file_mapper,
                                 bundler_factory=bundler_factory, print_html_input=print_html_input,
                                 metadata_reader=metadata_reader)
