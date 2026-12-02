#  Copyright (c) 2026. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""Round 5 (November 2026) problems.

There is no November 2026 BRF in the repository, so these are modelled on the descriptions in
November_2026_Converter_Issues.txt."""
import re
from importlib import resources

from test_nfb_blocks import TITLE_PAGE, convert, brl, elements
from test_nfb_round2 import ARTICLE
from test_nfb_round3 import blockquotes
from test_nfb_short_blocks import BODY

# A 7-5 quoted paragraph whose first line is full (6 + 33 cells), so it wraps onto its run-over.
WRAPPING_7 = ",GD EV+1 ,I AM ! PRESID5T ( ! ,NA"
QUOTE_7_5 = ["      " + WRAPPING_7, "    ,F$]A;N ( ! ,BL4"]
QUOTE_7_5_TEXT = brl(WRAPPING_7 + " ,F$]A;N ( ! ,BL4")
FIRST_HEADING = ",! ,5DUR+ ,SIGNIFIC.E ( ,BRL"
# A two line cell 7 heading whose first line breaks after a comma ("Literacy,").
SECOND_HEADING = ["      ,! ,EVID;E ,BASE3 ,LIT]ACY1", "      ,EMPLOYM5T & ,HUMAN ,POT5TIAL"]
EXCERPTS = ARTICLE + [
    "  ,HERE >E ! EXC]PTS3",
    "",
    "      " + FIRST_HEADING,
    *QUOTE_7_5,
    *QUOTE_7_5,
    "",
    *SECOND_HEADING,
    *QUOTE_7_5,
    *QUOTE_7_5,
    "",
    "    .<5D ( EXC]PTS.>",
    "",
    *BODY,
]


def test_heading_breaking_after_a_comma_is_a_heading_not_closing_lines():
    html, _ = convert([TITLE_PAGE, EXCERPTS])
    assert elements(html, "h3") == [brl(FIRST_HEADING), brl(" ".join(line.strip() for line in SECOND_HEADING))]
    assert elements(html, "p", "closing") == []
    # The paragraph after the heading is whole, not one paragraph per line.
    assert elements(html, "p", "quote-indent") == [QUOTE_7_5_TEXT] * 4


def test_excerpts_are_one_quotation_starting_with_their_first_heading():
    html, _ = convert([TITLE_PAGE, EXCERPTS])
    quoted = blockquotes(html)
    assert len(quoted) == 1
    assert re.match(r"\s*<h3", quoted[0])
    assert elements(quoted[0], "h3") == elements(html, "h3")
    assert elements(quoted[0], "p", "quote")[-1] == brl(".<5D ( EXC]PTS.>")
    # The article resumes after the quotation.
    assert elements(html, "p")[-1] == brl(" ".join(line.strip() for line in BODY))


def test_heading_followed_by_body_text_stays_outside_quotations():
    body = ARTICLE + ["", "      ,WILL OR ,TRU/", *BODY, "", *QUOTE_7_5, "", *BODY]
    html, _ = convert([TITLE_PAGE, body])
    assert elements(html, "h3") == [brl(",WILL OR ,TRU/")]
    assert all("<h3" not in quoted for quoted in blockquotes(html))


def test_a_paragraph_after_closing_lines_is_not_taken_as_closing():
    # "Straight after a closing line come the rest" takes short lines only, not the first line of a
    # paragraph running over to the next line.
    body = ARTICLE + ["    ,S9C]ELY1", "    ,M>K", *QUOTE_7_5, *BODY]
    html, _ = convert([TITLE_PAGE, body])
    assert elements(html, "p", "closing") == [brl(",S9C]ELY1"), brl(",M>K")]
    assert elements(html, "p", "quote-indent") == [QUOTE_7_5_TEXT]


def test_a_salutation_has_a_blank_line_before_it():
    css = resources.files("brf2ebrl_nfb").joinpath("css", "default.css").read_text(encoding="utf-8")
    assert re.search(r"p\.salutation\s*\{\s*margin-top:\s*1rem;\s*\}", css)
