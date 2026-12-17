#  Copyright (c) 2026. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""The print HTML on its own: the problems of HTML-only conversion round 2."""
import louis
import lxml.html
import pytest
from louis.bundled import table_path

from brf2ebrl_nfb.html_source import Run, Translator, convert_print_html

_TABLES = [table_path("unicode.dis"), table_path("en-ueb-g2.ctb")]
_LINE = "Copyright 2026 by the National Federation of the Blind"


def ueb(text: str) -> str:
    return louis.translateString(_TABLES, text, mode=louis.ucBrl)


@pytest.mark.parametrize("text", ["CENA", "OSERS", "the CENA program", "(OSERS)", "(CENA),"])
def test_acronyms_said_as_words_keep_their_contractions(text):
    assert Translator()([Run(text)]) == ueb(text)


def _after_contents(front_matter: str) -> list[tuple[str | None, str]]:
    """What is between the contents and the first article, for an issue with this front matter."""
    root = lxml.html.document_fromstring(convert_print_html(
        f"<html><body><h1>Braille Monitor</h1>{front_matter}<h2>Contents</h2><p>Title<br>by Jo Li</p>"
        f'<p align="center">{_LINE}  </p><h2>Title</h2><p>by Jo Li</p><p>© 1999 by someone else.</p></body></html>'))
    body = list(root.find("body"))
    start = body.index(root.find(".//nav")) + 1
    return [(e.get("class"), e.text_content()) for e in body[start:body.index(root.find_class("article-title")[-1])]]


@pytest.mark.parametrize("front_matter", [
    "<hr>", "<hr><h2>Welcome</h2><h3>Copyright and Requests</h3><p>Ask us.</p><hr>"])
def test_the_only_copyright_notice_is_kept_after_the_contents(front_matter):
    assert _after_contents(front_matter) == [("centered", ueb(_LINE))]


@pytest.mark.parametrize("front_matter", [
    "<hr><h2>Welcome</h2><h3>Copyright and Requests</h3><p>© 2026 National Federation of the Blind.</p><hr>",
    "<p>Copyright 2026 by the National Federation of the Blind</p><hr>",
    "<hr><h2>Welcome</h2><ul><li>© 2026 NFB</li></ul><hr>"])
def test_a_copyright_notice_in_the_front_matter_is_not_repeated(front_matter):
    assert _after_contents(front_matter) == []
