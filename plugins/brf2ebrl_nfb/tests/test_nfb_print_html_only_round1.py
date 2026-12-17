#  Copyright (c) 2026. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""The print HTML on its own: the problems of HTML-only conversion round 1."""
import re
import zipfile
from importlib import resources

import louis
import lxml.html
import pytest
from louis.bundled import table_path
from lxml import etree

from brf2ebrl import convert
from brf2ebrl.parser import EBrailleParserOptions, ParserContext
from brf2ebrl.utils.metadata import Producer, Title
from brf2ebrl_nfb import PLUGIN
from brf2ebrl_nfb.html_source import Run, Translator, convert_print_html

_TABLES = [table_path("unicode.dis"), table_path("en-ueb-g2.ctb")]
_MASTHEAD = """<h1>Braille Monitor</h1>
<p align="center">Vol. 69, No. 8 &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;August/September 2026</p>
<p align="center">website address: <a href="http://www.nfb.org/">http://www.nfb.org</a><br>
  NFBnet.org: <a href="http://www.nfbnet.org/">http://www.nfbnet.org</a><br>
  Follow us on Facebook:<br><a href="http://facebook.com/nfb">Facebook.com/nfb</a><br>
  Follow us on Mastodon:<br>@nationsblind@nfb.social</p><hr>"""


def ueb(text: str) -> str:
    return louis.translateString(_TABLES, text, mode=louis.ucBrl)


def braille(text: str) -> str:
    return Translator()([Run(text)])


def _root(article: str):
    html = f"<html><head><title>Complete Braille Monitor</title></head><body>{_MASTHEAD}<h2>Title</h2>{article}</body></html>"
    return lxml.html.document_fromstring(convert_print_html(html))


def _texts(elements) -> list[str]:
    return [e.text_content() for e in elements]


# 1. Numbered lists

@pytest.mark.parametrize("attributes,numbers", [
    ('start="1" type="1"', ["1.", "2.", "3."]), ('start="4"', ["4.", "5.", "6."]), ('type="a"', ["a.", "b.", "c."]),
    ('type="A" start="26"', ["Z.", "AA.", "AB."]), ('type="i" start="3"', ["iii.", "iv.", "v."]),
    ('type="I"', ["I.", "II.", "III."]), ('start="x"', ["1.", "2.", "3."])])
def test_each_item_has_the_number_of_the_print(attributes, numbers):
    items = _root(f"<ol {attributes}><li>go;</li><li>stop; and</li><li>wait.</li></ol>").find_class("steps")[0]
    assert _texts(items) == [braille(f"{n} {text}") for n, text in zip(numbers, ["go;", "stop; and", "wait."])]


def test_item_values_and_nested_numbered_lists():
    steps = _root('<ol><li>One<ol type="a"><li>Sub</li></ol></li><li value="5">Five</li><li>Six</li></ol>'
                  '<ul><li>Dot<ol><li>In</li></ol></li></ul>').find_class("steps")[0]
    assert _texts(steps.findall("li/ul/li")) == [braille("a. Sub")]
    assert [li.text for li in steps] == [ueb("1. One"), ueb("5. Five"), ueb("6. Six")]
    assert _texts(steps.getnext().findall("li/ul/li")) == [ueb("1. In")]


# 2. Verse

_POEM = ["My heart was frozen, even as the earth", "That covered thee forever from my sight.",
         "All thoughts of happiness expired at birth.", "Within me, naught but black and starless night."]


@pytest.mark.parametrize("intro", ["The author is noted only as Campbell-Tipton:", "Here is a poem."])
def test_verse_is_a_block_of_lines(intro):
    root = _root(f"<p>{intro}</p><p>{'<br>'.join(_POEM)}</p><p>That was the poem.</p>")
    verse, = root.find_class("verse")
    assert [(p.tag, p.text_content()) for p in verse] == [("p", ueb(line)) for line in _POEM]
    assert root.find(".//ul") is None


@pytest.mark.parametrize("lines", [
    ["Katelyn MacIntyre, President", "Reggie Herbert, Vice-President", "Sharonda Goode, Secretary"],
    ["First Place: Angie B. Wonderful, Texas", "Second Place: Patrick Parker, Louisiana", "Third Place: Jo, Ohio"],
    ["Rocky Hart, Minnesota, President", "Jessie Kramer, Utah, Board Member 1", "Jeff Giffen, Missouri, Member 2"]])
def test_officers_and_winners_stay_lists(lines):
    root = _root(f"<p>They are:</p><p>{'<br>'.join(lines)}</p>")
    assert not root.find_class("verse") and len(root.findall(".//ul/li")) == 3


def test_addresses_are_not_verse():
    root = _root("<p>August 17, 2026</p><p>Dario Amodei<br>Chief Executive Officer<br>500 Howard Street</p><p>Dear Mr. Amodei:</p>")
    assert not root.find_class("verse") and len(root.find_class("address")[0]) == 3


# 3. Translation

_AS_GRADE, _AS_WORD = "⠠⠁⠎", "⠠⠵"


@pytest.mark.parametrize("text", ["These aren’t my As.", "straight As", "They’re our As.", "As and Bs", "mostly Bs and As",
                                  "why As are important", "these are also NFB’s As because"])
def test_as_letter_grades_are_not_the_word_as(text):
    assert _AS_GRADE in braille(text) and _AS_WORD not in braille(text)


@pytest.mark.parametrize("text", ["As we know", "It is so. As we know", "“As a kid", "Waymo Still Needs to Fix As I Park",
                                  "As before"])
def test_the_word_as_keeps_its_wordsign(text):
    assert _AS_WORD in braille(text) and _AS_GRADE not in braille(text)


@pytest.mark.parametrize("text,cells", [
    ("KTAR", "⠅⠞⠁⠗"), ("KSTAR", "⠅⠎⠞⠁⠗"), ("KARN", "⠅⠁⠗⠝"), ("the KTAR’s host", "⠅⠞⠁⠗⠄⠎"), ("KTAR-FM", "⠅⠞⠁⠗⠤⠠⠠⠋⠍"),
    ("KTAR FM", "⠅⠞⠁⠗"), ("radio station KING in Seattle", "⠅⠊⠝⠛"), ("WIND radio", "⠺⠊⠝⠙"), ("KING-TV", "⠅⠊⠝⠛⠤⠠⠠⠞⠧"),
    ("PROWAG", "⠏⠗⠕⠺⠁⠛"), ("(KARN)", "⠅⠁⠗⠝"), ("(KTAR),", "⠅⠞⠁⠗")])
def test_groups_of_letters_are_spelled_out(text, cells):
    assert "⠠⠠" + cells in braille(text)


@pytest.mark.parametrize("text", ["STEM", "BARD", "the KING spoke", "ITS", "LOW", "QWERTY", "NEWSLINE", "SHIFT",
                                  "WILL YOU LISTEN TO THE RADIO"])
def test_words_in_capitals_keep_their_contractions(text):
    assert braille(text) == ueb(text)


def test_a_name_in_capitals_is_not_spelled_out():
    root = _root("<p>Signed by KEANE.</p><p>Mr. Keane drew it.</p>")
    assert ueb("KEANE") in root.text_content()
    assert ueb("KEANE") not in _root("<p>Signed by KEANE.</p>").text_content()


@pytest.mark.parametrize("name,cells", [("Langham", "⠠⠇⠁⠝⠛⠓⠁⠍"), ("Althaus", "⠠⠁⠇⠞⠓⠁⠥⠎"), ("Althoff", "⠠⠁⠇⠞⠓⠷⠋")])
def test_groupsigns_are_not_used_where_the_h_is_sounded(name, cells):
    assert braille(name) == cells


@pytest.mark.parametrize("name", ["Bingham", "Cunningham", "Singh", "Vaughan", "Gresham", "Nichole", "Sanchez", "strength"])
def test_other_names_are_unchanged(name):
    assert braille(name) == ueb(name)


@pytest.mark.parametrize("text,cells", [
    ("DeafBlind", "⠠⠙⠂⠋⠠⠃⠇"), ("Deafblind", "⠠⠙⠂⠋⠃⠇"), ("deafblind", "⠙⠂⠋⠃⠇"),
    ("DeafBlindness-specific", "⠠⠙⠂⠋⠠⠃⠇⠰⠎⠤⠎⠏⠑⠉⠊⠋⠊⠉")])
def test_deafblind_has_the_shortform_for_blind(text, cells):
    assert braille(text) == cells
    # Tags after the word are still in the right place.
    assert Translator()([Run(text), Run(" "), Run("nfb", href="http://nfb.org")]) == \
        f'{cells}⠀<a href="http://nfb.org">{ueb("nfb")}</a>'


def test_apostrophe_after_a_number():
    assert braille("the 1960’s") == ueb("the 1960's")
    assert braille("‘in 1960’ they") == ueb("‘in 1960’ they")


# 4 and 5. Masthead

def test_masthead_links_and_volume_line():
    root = _root("<p>Text.</p>")
    assert [a.get("href") for a in root.iter("a")] == ["http://www.nfb.org/", "http://www.nfbnet.org/",
                                                       "http://facebook.com/nfb"]
    lines = _texts(root.find_class("titlepage"))
    assert lines[:2] == [ueb("Vol. 69, No. 8"), ueb("August/September 2026")]
    assert lines[-1] == ueb("@nationsblind@nfb.social")


# 6. Stylesheet

def test_special_symbols_heading_has_a_blank_line_before_it():
    css = resources.files("brf2ebrl_nfb").joinpath("css", "default.css").read_text(encoding="utf-8")
    assert re.search(r"^h1:has\(\+ ul \+ nav\.toc\) \{\s*margin-top: 1rem;", css, re.M)


# 7. Metadata

def _package(tmp_path, html: str, metadata=()):
    path, output = tmp_path / "Complete.html", tmp_path / "issue.ebrl"
    path.write_text(html, encoding="utf-8")
    convert(PLUGIN, [str(path)], str(output),
            parser_context=ParserContext(options={EBrailleParserOptions.metadata_entries: metadata}))
    with zipfile.ZipFile(output) as z:
        opf = etree.fromstring(z.read("package.opf"))
    values = {e.get("property") or etree.QName(e).localname: e.text for e in opf[0]}
    return opf, values


_ISSUE = ("<html><head><title>Complete Braille Monitor December 2026</title></head><body><h1>Braille Monitor</h1><hr>"
          "<h2>Title</h2><p>Copyright 1999 by someone else.</p></body></html>")


def test_metadata_comes_from_the_print(tmp_path):
    opf, values = _package(tmp_path, _ISSUE)
    expected = {"title": "Braille Monitor December 2026", "creator": "NFB", "dcterms:dateCopyrighted": "2026",
                "format": "eBraille 1.0", "language": "en-Brai-US", "a11y:brailleCellType": "6",
                "a11y:brailleSystem": "ueb grade2", "a11y:tactileGraphics": "none"}
    assert {k: values.get(k) for k in expected} == expected
    assert "a11y:cellType" not in values and "a11y:dateTranscribed" not in values
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", values["dcterms:modified"])
    assert opf.xpath("//*[@id=$i]", i=opf.get("unique-identifier"))[0].tag.endswith("}identifier")


def test_metadata_the_user_entered_is_kept(tmp_path):
    _, values = _package(tmp_path, _ISSUE, [Title("My title"), Producer("APH")])
    assert (values["title"], values["creator"], values["a11y:producer"]) == ("My title", "NFB", "APH")
