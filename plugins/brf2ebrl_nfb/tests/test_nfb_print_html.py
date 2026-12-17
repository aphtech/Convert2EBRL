#  Copyright (c) 2026. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""The print HTML chosen on its own: converted straight to NFB eBraille with liblouis, without BRFs."""
import zipfile

import louis
import lxml.html
from louis.bundled import table_path

from brf2ebrl import convert
from brf2ebrl.common import PageLayout
from brf2ebrl.parser import ParserContext, parse
from brf2ebrl.plugin import check_input_files, create_plugin
from brf2ebrl_nfb import PLUGIN, create_brf2ebrl_parser
from brf2ebrl_nfb.html_source import SEPARATOR

_TABLES = [table_path("unicode.dis"), table_path("en-ueb-g2.ctb")]


def ueb(text: str) -> str:
    """Contracted UEB as it appears in the output, where braille blanks are ordinary spaces."""
    return louis.translateString(_TABLES, text, mode=louis.ucBrl).replace("⠀", " ")


ISSUE = """<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.0//EN">
<html><head><meta charset="UTF-8"><title>Complete Braille Monitor October 2026</title>
<script>var x = 1;</script></head>
<body><div id="wrapper">
  <p align="center">______________________________</p>
  <h1 align="center">Braille Monitor</h1>
  <p align="center">Vol. 69, No. 9 &nbsp;&nbsp;&nbsp;&nbsp;&nbsp; October 2026</p>
  <p align="center"><em>Chris Danielsen, Editor</em></p>
  <p align="center">Mark Riccobono, President<br>
    Email: <a href="mailto:communications@nfb.org">communications@nfb.org</a><br></p>
  <p><a href="#contents"><em>Contents</em></a></p>
  <div align="center"><hr></div>
  <div align="center"><h2><a name="contents"></a>Contents</h2></div>
  <p>Vol. 69, No. 9 &nbsp;&nbsp;&nbsp; October 2026</p>
  <p>From the Editor <br>
  <!--<span class="visually-hidden"><a href="https://www.nfb.org/audio/">From the Editor</a></span> -->
  by Chris Danielsen</p>
  <p>Keep Building Connections<br>by Lia Stone</p>
  <p>It’s Our Turn Now<br>by Jonathan Mosen</p>
  <p align="center">Copyright 2026 by the National Federation of the Blind</p>
  <h2>From the Editor</h2>
  <p>by Chris Danielsen<br></p>
  <p>Read the <em>Braille Monitor</em>. Email me at <a href="mailto:cdanielsen@nfb.org">cdanielsen@nfb.org</a> or visit www.nfb.org.<br>
    We started in ’98.</p>
  <h3>Ways to Access the Monitor</h3>
  <p>The US office.</p>
  <h4>Submission Guidelines</h4>
  <p>Our winners were:<br></p>
  <p>First Place: Angie B. Wonderful, Texas<br>Second Place: Patrick Parker, Louisiana<br></p>
  <h2>Keep Building Connections</h2>
  <p>by Lia Stone<br></p>
  <p><strong>Mark Riccobono:</strong><strong> </strong>This next panel is great.<br></p>
  <p>I would like you to give a warm welcome.<br></p>
  <p>[Applause]</p>
  <p><strong>Lia Stone: </strong>Oh, good morning.<br></p>
  <h2>It’s Our Turn Now</h2>
  <p>by Jonathan Mosen</p>
  <p><strong>From the Editor: Jonathan Mosen gave this presentation.</strong></p>
  <p>August 17, 2026<br></p>
  <p>Dario Amodei<br>Chief Executive Officer<br>500 Howard Street<br></p>
  <p>Dear Mr. Amodei:<br></p>
  <p>We thank you.<br></p>
  <p>Sincerely,<br></p>
  <p>Mark A. Riccobono, President<br></p>
  <h3>With your help, the NFB will continue to:</h3>
  <ul type="disc"><li>Mentor young people.</li><li>Give the gift of literacy.</li></ul>
  <ol><li>Press ALT.<br><br>A context menu appears.</li>
      <li>Configure the reader.<br><br>A. First, be sure.<br><br>B. Then configure it.</li></ol>
  <blockquote><p>Jacobus tenBroek Award presented to Sandy.</p></blockquote>
  <div align="center"><p>(<a href="https://nfb.org/bm2609tc.htm">contents</a>)</p></div>
</div></body></html>"""


def _convert(tmp_path, html: str = ISSUE):
    path = tmp_path / "Complete Braille Monitor October 2026.htm"
    path.write_text(html, encoding="utf-8")
    context = ParserContext()
    result = parse(path.read_text(encoding="utf-8"),
                   create_brf2ebrl_parser(page_layout=PageLayout(), brf_path=str(path), parser_context=context),
                   parser_context=context)
    return result, lxml.html.document_fromstring(result.encode("utf-8"),
                                                 parser=lxml.html.HTMLParser(encoding="utf-8"))


def _text(element) -> str:
    return " ".join(element.text_content().split())


def _classes(root, tag="p"):
    return [(e.get("class") or "", _text(e)) for e in root.iter(tag)]


def test_title_page_groups_lines_and_drops_rules_and_page_links(tmp_path):
    _, root = _convert(tmp_path)
    groups = [[_text(p) for p in g.iter("p")] for g in root.find_class("fm-group")]
    # The masthead title is the document's title heading, in the first group.
    title = root.find_class("fm-group")[0].find("h1")
    assert (title.get("id"), _text(title)) == ("title", ueb("BRAILLE MONITOR"))
    assert groups == [
        [],
        [ueb("Vol. 69, No. 9"), ueb("October 2026")],
        [ueb("Chris Danielsen, Editor")],  # Emphasis is not kept on the title page.
        [ueb("Mark Riccobono, President")],
        [ueb("Email: communications@nfb.org")],  # Contact lines are a group of their own.
    ]
    assert all(p.get("class") == "titlepage" for g in root.find_class("fm-group") for p in g.iter("p"))
    assert root.find_class("fm-group")[4].find(".//a").get("href") == "mailto:communications@nfb.org"
    # The contents do not repeat the volume and date of the title page.
    assert ueb("Vol. 69, No. 9") not in _text(root.find(".//nav"))


def test_contents_link_each_entry_to_its_article(tmp_path):
    _, root = _convert(tmp_path)
    nav = root.find(".//nav")
    assert nav.get("class") == "toc"
    assert _text(nav.find("h1")) == ueb("Contents")
    assert nav.find("ul").get("class") == "toc no-pages"
    entries = [(a.get("href"), _text(a)) for a in nav.iter("a")]
    assert entries == [
        ("#from-the-editor", ueb("From the Editor by Chris Danielsen")),
        ("#keep-building-connections", ueb("Keep Building Connections by Lia Stone")),
        ("#its-our-turn-now", ueb("It’s Our Turn Now by Jonathan Mosen")),
    ]
    ids = [h.get("id") for h in root.find_class("article-title")]
    assert ids == ["from-the-editor", "keep-building-connections", "its-our-turn-now"]


def test_articles_are_separated_like_the_brf(tmp_path):
    _, root = _convert(tmp_path)
    body = [(e.tag, e.get("class")) for e in root.find("body")]
    titles = [i for i, item in enumerate(body) if item == ("h1", "article-title")]
    # No separator before the first article after the contents; one before each of the others.
    # The copyright line under the contents is kept, as it is the issue's only copyright notice.
    assert body[titles[0] - 2:titles[0]] == [("nav", "toc"), ("p", "centered")]
    assert _text(root.find("body")[titles[0] - 1]) == ueb("Copyright 2026 by the National Federation of the Blind")
    assert all(body[i - 1] == ("p", "separator") for i in titles[1:])
    assert _text(root.find_class("separator")[0]) == SEPARATOR
    assert [_text(p) for p in root.find_class("byline")] == [ueb("by Chris Danielsen"), ueb("by Lia Stone"),
                                                             ueb("by Jonathan Mosen")]


def test_text_is_contracted_ueb_with_emphasis_and_links(tmp_path):
    result, root = _convert(tmp_path)
    paragraph = root.find_class("byline")[0].getnext()
    # Two italic words: each has the italic word indicator, and the emphasis takes in the period after
    # it, as in the BRF, so no terminator is needed.
    assert _text(paragraph.find("em")) == "⠨⠂⠠⠃⠗⠇ ⠨⠂" + ueb("Monitor.")
    links = {a.get("href"): _text(a) for a in paragraph.iter("a")}
    # The print's link, and an address that the print did not link. Both are contracted as the
    # newsletter's transcribers do.
    assert links == {"mailto:cdanielsen@nfb.org": ueb("cdanielsen@nfb.org"), "http://www.nfb.org": ueb("www.nfb.org")}
    # A line break inside a print paragraph starts a new paragraph; the apostrophe before digits stays one.
    assert _text(paragraph.getnext()) == ueb("We started in '98.")
    assert "⠀" not in result


def test_heading_levels_and_capital_abbreviations(tmp_path):
    _, root = _convert(tmp_path)
    assert [_text(h) for h in root.iter("h2")][:1] == [ueb("Ways to Access the Monitor")]
    assert [_text(h) for h in root.iter("h3")] == [ueb("Submission Guidelines")]
    # "US" is read letter by letter, so it is not the "us" wordsign.
    assert _text(root.find(".//h2").getnext()) == ueb("The") + " ⠠⠠⠥⠎ " + ueb("office.")


def test_lines_after_a_colon_form_a_list(tmp_path):
    _, root = _convert(tmp_path)
    winners = root.find(".//h3").getnext().getnext()
    assert winners.tag == "ul"
    assert [_text(li) for li in winners] == [ueb("First Place: Angie B. Wonderful, Texas"),
                                             ueb("Second Place: Patrick Parker, Louisiana")]


def test_transcript_turns(tmp_path):
    _, root = _convert(tmp_path)
    transcript = root.find_class("transcript")[0]
    assert [(p.get("class"), _text(p)) for p in transcript] == [
        ("dialogue", ueb("Mark Riccobono: This next panel is great.")),
        ("dialogue-cont", ueb("I would like you to give a warm welcome.")),
        ("direction", ueb("[Applause]")),
        ("dialogue", ueb("Lia Stone: Oh, good morning.")),
    ]
    # The speaker's name is not bold in the braille.
    assert transcript.find(".//strong") is None


def test_editors_note_and_letter(tmp_path):
    _, root = _convert(tmp_path)
    note = root.find_class("left-justified")[0]
    # A wholly bold editor's note is set at the margin with the bold passage indicator, which is not
    # also marked up as <strong>.
    assert note.find("strong") is None and _text(note).startswith("⠘⠶" + ueb("From the Editor:"))
    letter = root.find_class("letter")[0]
    assert [(e.tag, e.get("class")) for e in letter] == [
        ("p", "left-justified"), ("div", "address"), ("p", "salutation"), ("p", None), ("p", "closing"),
        ("p", "closing")]
    assert [_text(p) for p in letter.find_class("address")[0]] == [ueb("Dario Amodei"), ueb("Chief Executive Officer"),
                                                                    ueb("500 Howard Street")]


def test_lists_steps_and_quotes(tmp_path):
    result, root = _convert(tmp_path)
    bullets = root.find_class("steps")[0].getprevious()
    assert [_text(li) for li in bullets] == [ueb("• Mentor young people."), ueb("• Give the gift of literacy.")]
    steps = root.find_class("steps")[0]
    first, second = steps.findall("li")
    assert _text(first).startswith(ueb("1. Press ALT."))
    assert [(p.get("class"), _text(p)) for p in first.findall("p")] == [("note", ueb("A context menu appears."))]
    assert [_text(li) for li in second.find("ul")] == [ueb("A. First, be sure."), ueb("B. Then configure it.")]
    assert [(p.get("class"), _text(p)) for p in root.find(".//blockquote")] == [
        ("quote", ueb("Jacobus tenBroek Award presented to Sandy."))]
    # The "(contents)" link back to the web page's contents is navigation, not text.
    assert ueb("contents").strip() not in _text(root.find("body")).split()[-3:]


def test_print_html_is_one_volume_with_the_nfb_stylesheet(tmp_path):
    path = tmp_path / "Complete Braille Monitor October 2026.htm"
    path.write_text(ISSUE, encoding="utf-8")
    output = tmp_path / "issue.ebrl"
    convert(PLUGIN, [str(path)], str(output))
    with zipfile.ZipFile(output) as z:
        names = z.namelist()
        assert "ebraille/vol0.html" in names and "ebraille/vol1.html" not in names
        assert "no-pages" in z.read("ebraille/css/default.css").decode("utf-8")
        volume = z.read("ebraille/vol0.html").decode("utf-8")
    assert 'href="#keep-building-connections"' in volume
    assert 'class="article-title"' in volume


def test_only_a_lone_print_html_is_accepted(tmp_path):
    assert PLUGIN.print_html_input
    assert check_input_files(PLUGIN, ["a.htm"]) is None
    assert check_input_files(PLUGIN, ["a.brf", "b.brf"]) is None
    assert "not both" in check_input_files(PLUGIN, ["a.brf", "Complete.html"])
    bana_like = create_plugin("X", "Test", brf_parser_factory=lambda **_: [], file_mapper=lambda **_: "")
    assert not bana_like.print_html_input
    assert check_input_files(bana_like, ["a.brf"]) is None
    assert "cannot convert print HTML" in check_input_files(bana_like, ["Complete.html"])
