#  Copyright (c) 2026. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""Problems found in the third review (Round 3) of the June to October 2026 conversions.

There is no June BRF in the repository, so the June items are modelled on the descriptions in the
review."""
import re
from pathlib import Path

from test_nfb_blocks import TITLE_PAGE, centered, convert, brl, elements, with_page_number
from test_nfb_round2 import ARTICLE

CSS = Path(__file__).parent.parent / "src" / "brf2ebrl_nfb" / "css" / "default.css"


def blockquotes(html: str) -> list[str]:
    return re.findall(r"<blockquote>\s*(.*?)\s*</blockquote>", html, re.S)


def test_heading_after_the_page_number_line_and_before_a_3_1_paragraph():
    # August Part 3: the page's first line holds only its number and is a real blank line, as the
    # heading's first line would have fitted beside the number.
    pages = [TITLE_PAGE, ARTICLE, [
        with_page_number("", "#C"),
        "    ,,RESOLU;N #BJBF-#JE ,REG>D+",
        "    ,COLLABORA;N & ,TRA9+ 9 ! ,$UCA;N &",
        "    ,REHABILITA;N ( ,BL ,9DIVIDUALS",
        "  ,,\":AS1 ! ,NA;NAL ,F$]A;N ( ! ,BL IS !",
        "L>GE/ NA;NWIDE ORGANIZA;N4",
    ]]
    html, _ = convert(pages)
    assert elements(html, "h2") == [brl(",,RESOLU;N #BJBF-#JE ,REG>D+ ,COLLABORA;N & ,TRA9+ 9 ! ,$UCA;N & "
                                        ",REHABILITA;N ( ,BL ,9DIVIDUALS")]
    assert elements(html, "p", "quote-block") == []


def test_one_line_heading_after_the_page_number_line():
    # June: "First-Time Attendees" and "What Comes Next".
    pages = [TITLE_PAGE, ARTICLE, [
        with_page_number("", "#C"),
        "    ,F/-,TIME ,ATT5DEES",
        "  ,! F/ P>AGRAPH ( ? SEC;N RUNS OV] TWO",
        "L9ES4",
    ]]
    html, _ = convert(pages)
    assert elements(html, "h2") == [brl(",F/-,TIME ,ATT5DEES")]
    assert elements(html, "p", "closing") == []


def test_closing_after_the_page_number_line_stays_a_closing():
    pages = [TITLE_PAGE, ARTICLE + ["", "    ,DE> ,FRI5DS3", "  ,! LETT] BODY4"], [
        with_page_number("", "#C"),
        "    ,S9C]ELY1",
        "    ,M>K",
        "",
        "  ,! >TICLE GOES ON4",
    ]]
    html, _ = convert(pages)
    assert elements(html, "p", "closing") == [brl(",S9C]ELY1"), brl(",M>K")]
    assert elements(html, "h2") == []


def test_one_line_5_3_paragraph_and_one_whose_first_line_is_short_in_a_quoted_transcript():
    # June Part 2: a quoted video transcript of 5-3 paragraphs between blank lines.
    wrapping = ",GD EV+1 ,I AM ! PRESID5T ( ! ,NA;N"
    assert len(wrapping) == 35
    body = ARTICLE + [
        "  ,H\"S A TRANSCRIPT ( ! VIDEO3",
        "",
        "    " + wrapping,
        "  ,F$]A;N ( ! ,BL4",
        "    ,BUT WAIT6 ,WE H AL1DY BE5 WAIT+4",
        "    ,! RULE SAYS3",
        "  ,! DEADL9E IS MOV$ BACK BY A YE>4",
        "  ,WE >E N 9CL9$ TO WAIT4",
        "    " + wrapping,
        "  ,F$]A;N4",
        "",
        "  ,BACK TO ! >TICLE1 :I* GOES ON",
        "OV] TWO L9ES4",
    ]
    html, _ = convert([TITLE_PAGE, body])
    assert elements(html, "p", "closing") == []
    quotes = elements(html, "p", "quote")
    assert quotes == [
        brl(wrapping + " ,F$]A;N ( ! ,BL4"),
        brl(",BUT WAIT6 ,WE H AL1DY BE5 WAIT+4"),
        brl(",! RULE SAYS3 ,! DEADL9E IS MOV$ BACK BY A YE>4 ,WE >E N 9CL9$ TO WAIT4"),
        brl(wrapping + " ,F$]A;N4"),
    ]
    assert len(blockquotes(html)) == 1
    assert elements(blockquotes(html)[0], "p", "quote") == quotes
    assert elements(html, "p")[-1] == brl(",BACK TO ! >TICLE1 :I* GOES ON OV] TWO L9ES4")


def test_centered_title_whose_first_line_is_in_cell_5_is_one_quoted_title():
    # June Part 2: a press release title over four centered lines, the first of them in cell 5
    # and the second, longer, one further left.
    first, second = ",NA;NAL ,F$]A;N ( ! ,BL ,3D5MS ,J", ",9T]IM F9AL ,RULE ,SIGNAL+ ,DELAY ("
    assert (len(first), len(second)) == (33, 35)
    dateline = ",,BALTIMORE1 ,,MD ,APRIL #AH1 #BJBF"
    assert len(dateline) == 35
    body = ARTICLE + [
        "  ,! RULE WAS ANNOUNC$ ON ,FRIDAY4",
        "",
        "    " + first,
        "   " + second,
        centered(",,ADA ,TITLE ,,II"),
        centered(",DIGITAL ,A3ESSIBIL;Y ,5=CE;T"),
        "    " + dateline,
        "  ,NA;NAL ,F$]A;N ( ! ,BL 3D5MS ! RULE4",
        "",
        "  ,! >TICLE GOES ON4",
    ]
    html, _ = convert([TITLE_PAGE, body])
    assert elements(html, "h2") == []
    title = brl(f"{first} {second} ,,ADA ,TITLE ,,II ,DIGITAL ,A3ESSIBIL;Y ,5=CE;T")
    assert elements(html, "h1", "article-title")[-1] == title
    quoted = blockquotes(html)
    assert len(quoted) == 1 and quoted[0].startswith('<h1 class="article-title"')
    assert elements(quoted[0], "p", "quote") == [brl(dateline + " ,NA;NAL ,F$]A;N ( ! ,BL 3D5MS ! RULE4")]


LETTER = [
    ",APRIL #BH1 #BJBF",
    "",
    ",HARMEET ,DHILLON",
    ",ASSI/ANT ,ATTORNEY ,G5]AL ,CIVIL ,RI<TS",
    "  ,DIVISION",
    ",WA%+TON1 ,,DC #BJEDJ",
    "",
    ",,,RE3 ,DIGITAL ,A3ESSIBIL;Y",
    "",
    "  ,DE> ,ASSI/ANT ,ATTORNEY ,G5]AL ,DHILLON3",
    "  ,! ,NA;NAL ,F$]A;N ( ! ,BL IS ! LARGE/",
    "ORGANIZA;N ( BL ,AM]ICANS4",
    "    ,S9C]ELY1",
    "    ,M>K ,RI3OBONO",
]


def test_letter_with_a_re_line_and_a_3_1_salutation():
    # June Part 2: two letters, each with a "RE:" line and a 3-1 "Dear ...:" paragraph.
    body = ARTICLE + [""] + LETTER + [""] + LETTER + [centered('"333333333333')]
    html, _ = convert([TITLE_PAGE, body])
    letters = re.findall(r'<div class="letter">\s*(.*?)\s*</div>\s*(?=<div class="letter">|<p class="separator">)',
                         html, re.S)
    assert len(letters) == 2
    assert "roster" not in html
    for letter in letters:
        assert letter.startswith(f'<p class="left-justified">{brl(",APRIL #BH1 #BJBF")}</p>')
        assert letter.endswith(f'<p class="closing">{brl(",M>K ,RI3OBONO")}</p>')
        address = re.search('<div class="address">(.*?)</div>', letter, re.S).group(1)
        # Each address line on its own, a long one with its run-over.
        assert elements(address, "p") == [brl(",HARMEET ,DHILLON"),
                                          brl(",ASSI/ANT ,ATTORNEY ,G5]AL ,CIVIL ,RI<TS ,DIVISION"),
                                          brl(",WA%+TON1 ,,DC #BJEDJ")]


def test_stylesheet_rules():
    css = re.sub(r"\s+", " ", CSS.read_text(encoding="utf-8"))
    # No blank line before a separator line after any block, including the last child of a set.
    assert ":has(+ p.separator), :has(+ p.separator) > :last-child { margin-bottom: 0; }" in css
    assert "ul:has(+ p.separator)" not in css
    # Closing lines of a quoted letter are 7-7.
    assert "blockquote p.closing { margin-left: 6ch; }" in css
    # Inside address lines are 1-3.
    assert ".address > p { margin: 0; padding-left: 2ch; text-indent: -2ch; }" in css
