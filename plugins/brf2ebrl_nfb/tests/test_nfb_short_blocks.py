#  Copyright (c) 2026. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""Short blocks at cell 5 or cell 7: heading, salutation, closing, byline or quoted paragraph.

There is no November 2026 BRF in the repository, so these are modelled on the descriptions in
Short_Indented_Block_Classification.txt."""
import re

from test_nfb_blocks import TITLE_PAGE, centered, convert, brl, elements
from test_nfb_round2 import ARTICLE
from test_nfb_round3 import blockquotes

# A 5-3 quoted paragraph whose first line is full, so it wraps onto its run-over.
WRAPPING = ",GD EV+1 ,I AM ! PRESID5T ( ! ,NA;N"
QUOTE = ["    " + WRAPPING, "  ,F$]A;N ( ! ,BL4"]
BODY = ["  ,! >TICLE GOES ON ) A P>AGRAPH :I*", "RUNS OV] TWO L9ES4"]
SEPARATOR = centered('"333333333333')


def test_headings_and_a_bracketed_note_stay_inside_the_quotation():
    # The Declaration excerpts: headings inside quoted text, a blank line before the second one,
    # and "[end of excerpts]" as the quotation's last block before the article resumes.
    body = ARTICLE + [
        "  ,HERE >E ! EXC]PTS3",
        "",
        *QUOTE,
        "",
        "    ,PREAMBLE",
        *QUOTE,
        *QUOTE,
        "",
        "    ,! ,DECL>A;N ( ,9DEP5D;E",
        "    ,! ,SECOND ,P>T",
        *QUOTE,
        "",
        "    .<5D ( EXC]PTS.>",
        "",
        *BODY,
    ]
    html, _ = convert([TITLE_PAGE, body])
    quoted = blockquotes(html)
    assert len(quoted) == 1
    assert elements(quoted[0], "h2") == [brl(",PREAMBLE"), brl(",! ,DECL>A;N ( ,9DEP5D;E ,! ,SECOND ,P>T")]
    assert elements(html, "h2") == elements(quoted[0], "h2")
    assert elements(quoted[0], "p", "quote")[-1] == brl(".<5D ( EXC]PTS.>")
    assert elements(html, "p")[-1] == brl(" ".join(line.strip() for line in BODY))


def test_blank_line_and_another_quoted_paragraph_still_start_a_new_quotation():
    body = ARTICLE + ["", *QUOTE, "", *QUOTE, "", *BODY]
    html, _ = convert([TITLE_PAGE, body])
    assert len(blockquotes(html)) == 2


def test_byline_under_a_cell_7_heading_is_split_off():
    body = ARTICLE + [
        "",
        "      ,WRIT+ ,CONTE/ ,W9N]S ,ANNOUNC$",
        "      AT ! ,NA;NAL ,3V5;N",
        "      ,F #BJBF",
        "      BY ,MI*ELLE ,GUADALUPE ,FELIX",
        "      ,G>CIA",
        *BODY,
    ]
    html, _ = convert([TITLE_PAGE, body])
    assert elements(html, "h3") == [brl(",WRIT+ ,CONTE/ ,W9N]S ,ANNOUNC$ AT ! ,NA;NAL ,3V5;N ,F #BJBF")]
    assert elements(html, "p", "byline") == [brl("BY ,MI*ELLE ,GUADALUPE ,FELIX ,G>CIA")]
    assert re.search("</h3>\\s*<p class=\"byline\">", html)


def test_by_in_a_wrapped_heading_line_is_not_a_byline():
    # "by" carries on a heading whose line before it was full.
    first = ",NEW ,TOOLS ,BUILT ,FOR ,US ,AND"
    assert len(first) == 32
    body = ARTICLE + ["", "      " + first, "      BY ,JANE ,DOE", *BODY]
    html, _ = convert([TITLE_PAGE, body])
    assert elements(html, "p", "byline") == []
    assert elements(html, "h3") == [brl(first + " BY ,JANE ,DOE")]


def test_salutation_and_closing_of_a_letter_under_a_cell_7_heading():
    body = ARTICLE + [
        "",
        "      ,= ,HIRE",
        "    ,HEY ,BL ,WRIT] ,FRI5D1",
        *BODY,
        "",
        "    ,Y\\S ,TRULY1",
        "    ,ELIZABE?",
        SEPARATOR,
        centered(",! ,NEXT ,>TICLE"),
        *BODY,
    ]
    html, _ = convert([TITLE_PAGE, body])
    assert elements(html, "h3") == [brl(",= ,HIRE")]
    assert elements(html, "h2") == []
    assert elements(html, "p", "salutation") == [brl(",HEY ,BL ,WRIT] ,FRI5D1")]
    assert elements(html, "p", "closing") == [brl(",Y\\S ,TRULY1"), brl(",ELIZABE?")]


def test_short_lines_before_a_separator_are_not_a_heading():
    body = ARTICLE + ["", "    ,M>K ,RI3OBONO", "    ,PRESID5T", SEPARATOR, centered(",NEXT"), *BODY]
    html, _ = convert([TITLE_PAGE, body])
    assert elements(html, "h2") == []
    assert elements(html, "p", "closing") == [brl(",M>K ,RI3OBONO"), brl(",PRESID5T")]


def test_heading_ending_in_a_colon_is_a_heading():
    body = ARTICLE + ["", "    ,9 #BJBE \\R SUPPORT]S HELP$ ! ,,NFB3", *BODY]
    html, _ = convert([TITLE_PAGE, body])
    assert elements(html, "h2") == [brl(",9 #BJBE \\R SUPPORT]S HELP$ ! ,,NFB3")]


def test_cell_7_heading_at_the_top_of_a_page_before_a_3_1_paragraph():
    html, _ = convert([TITLE_PAGE, ARTICLE, ["      ,WILL OR ,TRU/", *BODY]])
    assert elements(html, "h3") == [brl(",WILL OR ,TRU/")]


def test_closing_lines_decided_by_shape_alone_are_reported():
    body = ARTICLE + ["    ,M>K ,RI3OBONO", *BODY]
    html, notifications = convert([TITLE_PAGE, body])
    assert elements(html, "p", "closing") == [brl(",M>K ,RI3OBONO")]
    warnings = [n for n in notifications if "Low-confidence block" in n]
    # The title page has four lines; the second page starts at BRF line 5.
    line = 5 + len(ARTICLE)
    assert warnings == [f'Low-confidence block at cell 5 taken as closing lines, not a heading (no blank line '
                        f'before it): ",M>K ,RI3OBONO" at BRF line {line}.']


def test_closing_after_a_comma_is_not_reported():
    body = ARTICLE + ["    ,S9C]ELY1", "    ,M>K", *BODY]
    html, notifications = convert([TITLE_PAGE, body])
    assert elements(html, "p", "closing") == [brl(",S9C]ELY1"), brl(",M>K")]
    assert not [n for n in notifications if "Low-confidence block" in n]
