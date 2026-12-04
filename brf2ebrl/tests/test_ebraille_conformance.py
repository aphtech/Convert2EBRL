#  Copyright (c) 2026. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""Checks the package metadata against the required properties of eBraille 1.0, section 5.3.3.

https://daisy.github.io/ebraille/published/1.0/#meta-req
"""
import re

import pytest
from lxml import etree

from brf2ebrl.plugin import _create_opf_str, OpfFileEntry
from brf2ebrl.utils.opf import OPF_NAMESPACE, DC_NAMESPACE

NS = {"opf": OPF_NAMESPACE, "dc": DC_NAMESPACE}
ISO_DATE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")

# (xpath relative to metadata, minimum count, maximum count or None, value check)
REQUIRED = {
    "dc:format": ("dc:format", 1, 1, lambda v: v == "eBraille 1.0"),
    "dc:identifier": ("dc:identifier", 1, None, bool),
    "dc:title": ("dc:title", 1, None, bool),
    "dc:language": ("dc:language", 1, None, lambda v: "-Brai" in v),
    "dc:creator": ("dc:creator", 1, None, bool),
    "dc:date": ("dc:date", 1, 1, ISO_DATE.match),
    "dcterms:dateCopyrighted": ("opf:meta[@property='dcterms:dateCopyrighted']", 1, 1, ISO_DATE.match),
    "dcterms:modified": ("opf:meta[@property='dcterms:modified']", 1, 1,
                         re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$").match),
    "a11y:brailleCellType": ("opf:meta[@property='a11y:brailleCellType']", 1, 1,
                             lambda v: v in ("6", "8", "6, 8", "8, 6")),
    "a11y:brailleSystem": ("opf:meta[@property='a11y:brailleSystem']", 1, None, bool),
    "a11y:completeTranscription": ("opf:meta[@property='a11y:completeTranscription']", 1, 1,
                                   lambda v: v in ("true", "false")),
    "a11y:producer": ("opf:meta[@property='a11y:producer']", 1, None, bool),
    "a11y:tactileGraphics": ("opf:meta[@property='a11y:tactileGraphics']", 1, 1,
                             re.compile(r"^(none|(JPG|PNG|SVG|PDF)(, (JPG|PNG|SVG|PDF))*)$").match),
}
REMOVED_PROPERTIES = ("a11y:cellType", "a11y:graphicType", "a11y:dateTranscribed")


def package(file_entries=None):
    return etree.fromstring(_create_opf_str(file_entries or {}))


@pytest.mark.parametrize("name", REQUIRED)
def test_required_property(name):
    path, minimum, maximum, check = REQUIRED[name]
    values = package().xpath(f"/opf:package/opf:metadata/{path}/text()", namespaces=NS)
    assert len(values) >= minimum, f"{name} is missing"
    assert maximum is None or len(values) <= maximum, f"{name} appears {len(values)} times"
    for value in values:
        assert check(value), f"{name} has invalid value {value!r}"


@pytest.mark.parametrize("prop", REMOVED_PROPERTIES)
def test_removed_properties_not_written(prop):
    assert package().xpath(f"//opf:meta[@property='{prop}']", namespaces=NS) == []


def test_package_attributes():
    opf = package()
    assert opf.get("version") == "3.0"
    unique_id = opf.get("unique-identifier")
    assert len(opf.xpath(f"/opf:package/opf:metadata/dc:identifier[@id='{unique_id}']", namespaces=NS)) == 1


def tactile_graphics(file_entries):
    return package(file_entries).xpath("//opf:meta[@property='a11y:tactileGraphics']/text()", namespaces=NS)


def test_tactile_graphics_none():
    assert tactile_graphics({"vol1.html": OpfFileEntry("application/xhtml+xml", True)}) == ["none"]


def test_tactile_graphics_most_used_first():
    entries = {
        "a.pdf": OpfFileEntry("application/pdf", False, tactile_graphic=True),
        "b.png": OpfFileEntry("image/png", False, tactile_graphic=True),
        "c.png": OpfFileEntry("image/png", False, tactile_graphic=True),
        "d.jpg": OpfFileEntry("image/jpeg", False, tactile_graphic=True),
        "e.jpg": OpfFileEntry("image/jpeg", False, tactile_graphic=True),
        "f.jpg": OpfFileEntry("image/jpeg", False, tactile_graphic=True),
        "logo.png": OpfFileEntry("image/png", False),  # not a tactile graphic
    }
    assert tactile_graphics(entries) == ["JPG, PNG, PDF"]


def test_tactile_graphics_svg():
    assert tactile_graphics({"g.svg": OpfFileEntry("image/svg+xml", False, tactile_graphic=True)}) == ["SVG"]


def test_default_braille_system_is_registry_value():
    # Proposed value from the eBraille Braille Codes Registry (draft, 17 October 2024).
    values = package().xpath("//opf:meta[@property='a11y:brailleSystem']/text()", namespaces=NS)
    assert values == ["ueb grade2"]


def test_default_language_has_braille_script_and_region():
    assert package().xpath("//dc:language/text()", namespaces=NS) == ["en-Brai-US"]
