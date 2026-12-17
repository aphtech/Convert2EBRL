#  Copyright (c) 2024. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""Module for converting BRF to eBRF"""

import os
from tempfile import TemporaryDirectory
from typing import Iterable, Callable

from brf2ebrl.common import PageLayout
from brf2ebrl.parser import detector_parser, parse, EBrailleParserOptions, ParserContext, ParserException, Parser
from brf2ebrl.plugin import Plugin, EBrlZippedBundler, is_print_html
from brf2ebrl.utils.metadata import fill_unset_metadata

def convert(selected_plugin: Plugin, input_brf_list: Iterable[str], output_ebrf: str,
            progress_callback: Callable[[int, float], None] = lambda x,y: None, parser_passes: int|None =None, parser_context: ParserContext = ParserContext()):
    input_brf_list = list(input_brf_list)
    metadata_key = EBrailleParserOptions.metadata_entries
    # What the input files say about the publication fills in the metadata the user has not set.
    bundler_options = {**parser_context.options, metadata_key: fill_unset_metadata(
        parser_context.options.get(metadata_key, ()), selected_plugin.input_metadata(input_brf_list))}
    with selected_plugin.create_bundler(output_ebrf, **bundler_options) as out_bundle:
        with TemporaryDirectory() as temp_dir:
            os.makedirs(os.path.join(temp_dir, "images"), exist_ok=True)
            for index, brf in enumerate(input_brf_list):
                out_name = selected_plugin.file_mapper(brf, index)
                temp_file = os.path.join(temp_dir, out_name)
                selected_parser = selected_plugin.create_brf_parser(
                    brf_path=brf,
                    output_path=temp_file,
                    parser_context=parser_context,
                    **parser_context.options
                )[:parser_passes]
                parser_steps = len(selected_parser)
                try:
                    out_bundle.write_volume(out_name, convert_brf2ebrl_str(brf, selected_parser,
                                         progress_callback=lambda x: progress_callback(index, x / parser_steps),
                                         parser_context = parser_context))
                except ParserException as e:
                    out_bundle.write_str(f"errors/{out_name}", e.text, False)
                    e.file_name = brf
                    e.add_note(f"Problem processing file {brf}, text is in bundle in file errors/{out_name}")
                    raise
            for root, dirs, files in os.walk(temp_dir):
                arch_path = os.path.relpath(root, start=temp_dir)
                for f in files:
                    arch_name = os.path.join(arch_path, f)
                    out_bundle.write_image(arch_name, os.path.join(root, f))


def convert_brf2ebrl(input_brf: str, output_ebrf: str, brf_parser: Iterable[Parser],
                     progress_callback: Callable[[int], None] = lambda x: None,
                     parser_context: ParserContext = ParserContext()):
    output_text = convert_brf2ebrl_str(input_brf, brf_parser, progress_callback, parser_context)
    with open(output_ebrf, "w", encoding="utf-8") as out_file:
        out_file.write(output_text)


def convert_brf2ebrl_str(input_brf: str, brf_parser: Iterable[Parser],
                         progress_callback: Callable[[int], None] = lambda x: None,
                         parser_context: ParserContext = ParserContext()) -> str:
    # A print HTML file may be in any encoding (often windows-1252, or a web archive), which only the
    # plugin can work out. Its bytes outside UTF-8 are kept as surrogates, so the plugin can get the
    # file's exact bytes back with text.encode("utf-8", "surrogateescape").
    errors, newline = ("surrogateescape", "") if is_print_html(input_brf) else ("strict", None)
    with open(input_brf, "r", encoding="utf-8", errors=errors, newline=newline) as in_file:
        brf = in_file.read()
        return parse(
            brf,
            brf_parser, progress_callback=progress_callback, parser_context=parser_context
        )
