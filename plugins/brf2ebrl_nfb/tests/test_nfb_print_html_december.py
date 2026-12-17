#  Copyright (c) 2026. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""The print HTML on its own: the problems found converting the December 2026 issue."""
import quopri
import re
import zipfile

import louis
import lxml.html
from louis.bundled import table_path

from brf2ebrl import convert
from brf2ebrl_nfb import PLUGIN
from brf2ebrl_nfb.html_source import convert_print_html
from brf2ebrl_nfb.print_source import decode_print_html

_TABLES = [table_path("unicode.dis"), table_path("en-ueb-g2.ctb")]
_FILE_NAME = "Complete Braille Monitor December 2026.html"


def ueb(text: str) -> str:
    return louis.translateString(_TABLES, text, mode=louis.ucBrl).replace("⠀", " ")


ISSUE = """<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.0//EN"><html><head>
<meta http-equiv="Content-Type" content="text/html; charset=windows-1252">
<title>Complete Braille Monitor December 2026</title></head>
<body><div id="wrapper">
  <h1 align="center">Braille Monitor</h1>
  <p align="center">The Flagship Magazine  of the Blind People’s Movement</p>
  <p align="center">Vol. 69, No. 11  &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;December 2026</p>
  <p align="center">Published by the  National Federation of the Blind</p>
  <p align="center">Mark Riccobono,  President<br>
    200 East Wells Street<br>
    Phone: (410) 659-9314<br>
    On the Web: <a href="https://nfb.org/braille-monitor">https://nfb.org/braille-monitor</a><br></p>
  <div align="center"><hr></div>
  <h2>Welcome to the Movement</h2>
  <p>Text.</p>
  <h3>Ways to Access the <em>Monitor</em></h3>
  <p>© 2026 NFB—all rights. Press CTRL+F.</p>
  <h3>Contribute an Article or Letter</h3>
  <h4>Submission Guidelines</h4>
  <p>Guidelines.</p>
  <h3>Views and Corrections Note</h3>
  <p>Views.</p>
  <div align="center"><h2><a name="contents"></a>Contents</h2></div>
  <p>Vol. 69, No. 11 &nbsp;&nbsp;&nbsp; December 2026</p>
  <p><em>Texas v. Kennedy</em> Lawsuit Ends <br>by Chris Danielsen</p>
  <p>The Gentle President <br>by Marc Maurer</p>
  <p>In the Archives <br>by Nichole Chrissis</p>
  <h2><em>Texas v. Kennedy</em> Lawsuit Ends<strong></strong></h2>
  <p>The <em>Monitor</em>’s report of 45 C.F.R. § 84.76. Read <em>Women in Cuba</em>; <em>Socialism and Man in Cuba</em>, by Che.</p>
  <p>The order leaves untouched:</p>
  <ol><li>the text of Section 504  itself;</li><li>the Act; and</li><li>state funding.</li></ol>
  <h2>The Gentle President</h2>
  <p>by Marc Maurer</p>
  <p>Gary Wunder put together a brief biography, part of which said:</p>
  <p>Barbara Loos stands as one of the most respected leaders of the movement for decades and decades.</p>
  <p>Under her leadership, the Action Fund has:</p>
  <ul type="disc"><li>Expanded the distribution of Braille books.</li><li>Managed the Free White Cane program.</li></ul>
  <p>Although these facts tell you some of the things that she did, there is more.</p>
  <h2>In the Archives</h2>
  <p>Presented by Nichole Chrissis</p>
  <p>[PHOTO CAPTION: A hand-drawn comic of a man in a small sailboat in Guiné.<br></p>
  <p>The comic is signed.</p>
  <figure><img src="x.jpg" alt="Rachel Christian"></figure>
</div></body></html>"""


def _volume(tmp_path, data: bytes, name: str = _FILE_NAME) -> tuple[str, str, str]:
    """The volume, navigation document and package converted from a print HTML file with these bytes."""
    path = tmp_path / name
    path.write_bytes(data)
    output = tmp_path / "issue.ebrl"
    convert(PLUGIN, [str(path)], str(output))
    with zipfile.ZipFile(output) as z:
        return z.read("ebraille/vol0.html").decode("utf-8"), z.read("index.html").decode("utf-8"), \
            z.read("package.opf").decode("utf-8")


def _body() -> str:
    """The issue's body markup, with braille blanks as spaces as in the output."""
    return convert_print_html(ISSUE).replace("\u2800", " ")


def _root(volume: str):
    return lxml.html.document_fromstring(volume.encode("utf-8"), parser=lxml.html.HTMLParser(encoding="utf-8"))


def _text(element) -> str:
    return " ".join(element.text_content().split())


def _mhtml(html: str) -> bytes:
    """The page as Chrome's "Save as single file" writes it: a web archive with quoted-printable HTML."""
    body = quopri.encodestring(html.encode("cp1252")).decode("ascii")
    return ("From: <Saved by Blink>\r\nSubject: Complete Braille Monitor December 2026\r\nMIME-Version: 1.0\r\n"
            "Content-Type: multipart/related;\r\n\ttype=\"text/html\";\r\n\tboundary=\"----B----\"\r\n\r\n\r\n"
            "------B----\r\nContent-Type: text/html\r\nContent-Transfer-Encoding: quoted-printable\r\n"
            "Content-Location: https://nfb.org/bm.htm\r\n\r\n" + body.replace("\n", "\r\n") +
            "\r\n------B------\r\n").encode("ascii")


def test_every_way_the_page_is_saved_gives_the_same_braille(tmp_path):
    # The package has its own identifier and time each time, so only the braille is compared.
    utf8 = _volume(tmp_path, ISSUE.encode("utf-8"))[:2]
    # Windows-1252, as the page declares: the curly apostrophe is the byte 0x92, not valid UTF-8.
    assert b"\x92" in ISSUE.encode("cp1252")
    assert _volume(tmp_path, ISSUE.encode("cp1252"))[:2] == utf8
    assert _volume(tmp_path, _mhtml(ISSUE))[:2] == utf8
    volume = utf8[0]
    assert ueb("Blind People’s Movement") in volume
    # Nothing untranslated: no 8-dot cells, which is how liblouis writes a character it cannot translate.
    assert not re.search("[⡀-⣿]", volume) and "xfffd" not in volume


def test_decoding_does_not_garble_utf8_that_declares_windows_1252():
    data = ISSUE.encode("utf-8")
    assert b"charset=windows-1252" in data
    assert decode_print_html(data) == ISSUE
    assert decode_print_html(ISSUE.encode("cp1252")) == ISSUE
    assert decode_print_html(_mhtml(ISSUE)).replace("\r\n", "\n") == ISSUE


def test_content_document_is_xhtml_in_the_braille_language(tmp_path):
    volume, navigation, opf = _volume(tmp_path, ISSUE.encode("utf-8"))
    assert '<html xmlns="http://www.w3.org/1999/xhtml" lang="en-Brai-US" xml:lang="en-Brai-US">' in volume
    assert "<title>Braille Monitor December 2026</title>" in volume
    assert 'lang="en-Brai-US"' in navigation and 'lang="en"' not in navigation
    # No page list without print pages, and the contents are not read again after the issue.
    assert "page-list" not in navigation
    assert re.findall(r'<itemref idref="([^"]+)"', opf) == [re.search(r'<item id="([^"]+)" href="ebraille/vol0.html"',
                                                                      opf).group(1)]
    # The navigation still finds the headings of the namespaced volume, starting with the title.
    assert 'href="ebraille/vol0.html#title"' in navigation


def test_title_page_lines_and_groups(tmp_path):
    root = _root(_body())
    groups = [[(e.tag, _text(e)) for e in g] for g in root.find_class("fm-group")]
    assert groups == [
        [("h1", ueb("BRAILLE MONITOR"))],
        [("p", ueb("The Flagship Magazine of the")), ("p", ueb("Blind People’s Movement"))],
        [("p", ueb("Vol. 69, No. 11")), ("p", ueb("December 2026"))],
        [("p", ueb("Published by the")), ("p", ueb("National Federation of the Blind")),
         ("p", ueb("Mark Riccobono, President")), ("p", ueb("200 East Wells Street"))],
        [("p", ueb("Phone: (410) 659-9314")), ("p", ueb("On the Web:")), ("p", ueb("https://nfb.org/braille-monitor"))],
    ]


def test_special_symbols_page_before_the_contents(tmp_path):
    root = _root(_body())
    nav = root.find(".//nav")
    symbols = nav.getprevious()
    heading = symbols.getprevious()
    assert (heading.tag, _text(heading)) == ("h1", ueb("SPECIAL SYMBOLS"))
    # The symbols the text uses, in the order they first appear, each after the dot locator.
    assert [_text(li) for li in symbols] == [
        "⠨⠿ " + ueb('Dot locator for "mention"'),
        "⠨⠿⠐⠖ " + ueb("Plus sign"),
        "⠨⠿⠘⠎ " + ueb("Section symbol"),
        "⠨⠿⠘⠌ " + ueb("Acute accent above following letter"),
    ]


def test_italics_in_headings_contents_and_running_text(tmp_path):
    root = _root(_body())
    assert _text(root.find(".//h2")) == ueb("Ways to Access the") + " ⠨⠂" + ueb("Monitor")
    title = root.find_class("article-title")[1]
    assert _text(title).startswith("⠨⠶" + ueb("Texas v. Kennedy") + "⠨⠄")
    assert _text(root.find(".//nav//a")).startswith("⠨⠶" + ueb("Texas v. Kennedy") + "⠨⠄")
    paragraph = _text(title.getnext())
    # The italics take in the possessive, and two titles in a row are italicized each on its own.
    assert paragraph.startswith(ueb("The") + " ⠨⠂" + ueb("Monitor’s"))
    assert "⠨⠄⠆ ⠨⠶" in paragraph


def test_masthead_subheading_levels(tmp_path):
    root = _root(_body())
    headings = [(h.tag, _text(h)) for h in root.iter("h2", "h3")]
    assert ("h3", ueb("Submission Guidelines")) in headings
    assert ("h3", ueb("Views and Corrections Note")) in headings
    assert ("h2", ueb("Contribute an Article or Letter")) in headings


def test_numbered_series_keeps_the_numbers_of_the_print(tmp_path):
    root = _root(_body())
    series = [ul for ul in root.iter("ul") if ueb("the Act; and") in _text(ul)][0]
    assert series.get("class") == "steps"
    assert [_text(li) for li in series] == [ueb("1. the text of Section 504 itself;"), ueb("2. the Act; and"),
                                            ueb("3. state funding.")]


def test_quoted_profile_is_a_blockquote_with_its_list(tmp_path):
    root = _root(_body())
    quote = root.find(".//blockquote")
    assert [(e.tag, e.get("class")) for e in quote] == [("p", "quote"), ("p", "quote"), ("ul", None)]
    assert _text(quote[0]).startswith(ueb("Barbara Loos stands"))
    # The author's own words after the quotation are not quoted.
    assert _text(quote.getnext()).startswith(ueb("Although these facts"))


def test_photo_captions(tmp_path):
    root = _root(_body())
    captions = [_text(p) for p in root.find_class("caption")]
    assert captions == [
        "⠨⠣" + ueb("PHOTO CAPTION:") + " " + ueb("A hand-drawn comic of a man in a small sailboat in Guiné.") + "⠨⠜",
        "⠨⠣" + ueb("PHOTO CAPTION:") + " " + ueb("Rachel Christian") + "⠨⠜",
    ]


def test_addresses_have_break_points(tmp_path):
    result = _body()
    web = re.search(r'<a href="https://nfb.org/braille-monitor">(.*?)</a>', result).group(1)
    assert web.count("<wbr/>") == 3  # After "//", after the "/" before "braille" and after the hyphen
    assert web.replace("<wbr/>", "") == ueb("https://nfb.org/braille-monitor")


def test_copyright_byline_and_contents_follow_the_transcribers(tmp_path):
    root = _root(_body())
    # "© 2026" is closed up.
    assert any(_text(p).startswith("⠘⠉⠼⠃⠚⠃⠋") for p in root.iter("p"))
    assert ueb("Presented by Nichole Chrissis") in [_text(p) for p in root.find_class("byline")]
