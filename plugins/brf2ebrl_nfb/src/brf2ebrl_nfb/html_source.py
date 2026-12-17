#  Copyright (c) 2026. American Printing House for the Blind.
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
"""Convert the issue's print HTML straight to NFB eBraille, when it is chosen on its own.

No BRF is read. The print HTML gives the structure and the text; the text is translated to
contracted (grade 2) UEB with liblouis. The output uses the same markup as the BRF conversion
(article titles, bylines, separators, the contents, transcripts, letters and sets of blocks) and
the bundler gives it the same NFB stylesheet, so the articles and spacing look the same.

The print's layout maps onto the newsletter like this:
- everything before the first rule (<hr>) is the title page and masthead;
- each <h2> starts an article; <h3> and <h4> are its headings one level down;
- the <h2> "Contents" and the paragraphs under it are the contents;
- a paragraph starting with a bold "Name:" label is a speaker turn in a transcript."""
import difflib
import functools
import html
import logging
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from importlib import resources

import louis
import lxml.html
from louis.bundled import table_path

from brf2ebrl.common.detectors import xhtml_fixup_detector
from brf2ebrl.common.emphasis_detectors import fix_em_strong_xml
from brf2ebrl.parser import Parser, ParserContext, NotifyLevel
from brf2ebrl.utils.metadata import Creator, DateCopyrighted, MetadataItem, Title
from brf2ebrl_nfb.bundler import BRAILLE_LANGUAGE
from brf2ebrl_nfb.print_source import normalise, slug, decode_print_html

_DATA = resources.files("brf2ebrl_nfb").joinpath("data")
_TABLES = [table_path("unicode.dis"), table_path("en-ueb-g2.ctb"), str(_DATA.joinpath("nfb-names.ctb"))]
_ITALIC = louis.italic
_BOLD = louis.bold
# The same separator line the BRF has between articles (a centered "333333333333).
SEPARATOR = "⠐" + "⠒" * 12
_BULLET = "• "

# Elements whose content is never text.
_SKIP_TAGS = {"script", "style", "img", "noscript", "iframe", "object", "svg", "head", "title", "meta", "link",
              "input", "button", "select", "textarea", "map", "area", "audio", "video", "canvas"}
# Block wrappers whose children are read as if they were at the wrapper's level.
_CONTAINER_TAGS = {"body", "div", "center", "section", "article", "main", "header", "footer", "nav", "aside",
                   "figure", "form", "dl", "dd", "dt", "figcaption", "font"}
_PARAGRAPH_TAGS = {"p", "pre", "address"}
_HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_ITALIC_TAGS = {"em", "i", "cite", "dfn", "var"}
_BOLD_TAGS = {"strong", "b"}
# Characters with no braille: soft hyphens, zero width spaces and joiners, byte order marks.
_DROP_CHARS = dict.fromkeys(map(ord, "­​‌‍⁠﻿"))
_SPACE_RE = re.compile(r"[\s  -   　]+")
# Gaps of three or more spaces split a title page line ("Vol. 69, No. 9        October 2026").
_TITLEPAGE_GAP_RE = re.compile(r"(?:[  ]){3,}")
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"]*[^\s<>\".,;:!?)\]'’”]", re.I)
# Not "@name@domain", a social media handle.
_EMAIL_RE = re.compile(r"(?<![@\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.I)
_DATE_RE = re.compile(r"^(?:January|February|March|April|May|June|July|August|September|October|November|"
                      r"December)\s+\d{1,2},\s*\d{4}\.?$")
_SALUTATION_RE = re.compile(r"^(?:Dear\b.{1,80}[:,]|To Whom It May Concern[:,]?)$", re.I)
_CLOSING_RE = re.compile(r"^(?:Sincerely(?: yours)?|Respectfully(?: yours| submitted)?|(?:Best |Warm |Kind )?[Rr]egards|"
                         r"Yours (?:truly|sincerely)|Very truly yours|Cordially|With (?:warm |best )?regards)[,.]?$")
_CC_RE = re.compile(r"^(?:cc|bcc)\s*:", re.I)
_DIRECTION_RE = re.compile(r"^[\[(][^\[\]()]{1,200}[\])]$")
# A photo caption written into the text: "[PHOTO CAPTION: ...]" or "PHOTO/CAPTION: ...".
_CAPTION_RE = re.compile(r"^\[?\s*(?:(?:PHOTO|PICTURE|IMAGE|ILLUSTRATION|CARTOON)\s*/?\s*)?CAPTION\s*:")
# Transcriber's note indicators, which the BRF puts around a caption in place of the print's brackets.
_TN_OPEN, _TN_CLOSE = "\u2828\u2823", "\u2828\u281c"
# Headings of the masthead that are a level down from the print's: "Views and Corrections Note" is
# under "Contribute an Article or Letter", as "Submission Guidelines" is.
_SUBHEADING_LEVELS = {"views and corrections note": 3}
_COPYRIGHT_NOTICE_RE = re.compile(r"©|\bCopyright\s+(?:\(c\)\s*)?(?:19|20)\d\d\b", re.I)
_COPYRIGHT_LINE_RE = re.compile(r"^Copyright \d{4} by the National Federation of the Blind\.?$", re.I)
_VOLUME_RE = re.compile(r"^Vol\.\s*\d+\s*,\s*No\.\s*\d+", re.I)
# Masthead lines the newsletter breaks before the organization's name.
_TITLEPAGE_BREAK_RE = re.compile(r"^(.*\b(?:of|by) the)\s+((?:Blind People|National Federation)\b.*)$")
# A "Label: address" line too long for one braille line is split after the label.
_TITLEPAGE_LABEL_RE = re.compile(r"^([^:]{1,30}:)\s+(\S+)$")
_BRAILLE_LINE = 40
_CONTACT_RE = re.compile(r"^(?:Phone|Telephone|Tel|Fax|E-?mail|On the Web|Web ?site|Web)\b", re.I)
_SUB_ITEM_RE = re.compile(r"^(?:[A-Za-z]|\d{1,2}|[ivx]{1,4})[.)]\s")
_NOT_SPEAKERS = {"from the editor", "editors note", "note", "editor", "update", "source", "re", "subject"}
# An apostrophe that liblouis would take for a quotation mark: before digits ("in ’98"), or between a
# digit and a letter ("the 1960’s").
_APOSTROPHE_RE = re.compile(r"(?<![^\s(\[])[‘’](?=\d)|(?<=\d)’(?=[^\W\d_])")
_TRAILING_PUNCTUATION = set(".,;:!?'\"’”)]…")
_LINES_MAX = 60
_TITLEPAGE_LINE_MAX = 80
_FUZZY_TITLE_RATIO = 0.85


@dataclass(frozen=True)
class Run:
    """A piece of text with one kind of emphasis and one link."""
    text: str
    emphasis: int = 0
    href: str | None = None
    # Inside a link to another part of the web page, such as "Contents" at the top.
    internal: bool = False


_LINE_BREAK = Run("\n")
Line = list[Run]


@dataclass
class Block:
    """A block of the print: a paragraph, heading, list, quotation or rule."""
    kind: str  # "p", "h", "list", "quote", "hr"
    lines: list[Line] = field(default_factory=list)
    level: int = 0
    align: str = ""
    ordered: bool = False
    start: int = 1
    number_type: str = "1"
    items: list["ListItem"] = field(default_factory=list)
    children: list["Block"] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(line_text(line) for line in self.lines).strip()


@dataclass
class ListItem:
    lines: list[Line]
    sublists: list[Block]
    # The number the print gives this item, which the items after it count on from.
    value: int | None = None


def line_text(line: Iterable[Run]) -> str:
    return _SPACE_RE.sub(" ", "".join(run.text for run in line)).strip()


# ---------------------------------------------------------------------------
# Reading the print HTML into blocks
# ---------------------------------------------------------------------------

def _tag(element) -> str | None:
    return element.tag.lower() if isinstance(element.tag, str) else None


def _external_href(element) -> str | None:
    href = (element.get("href") or "").strip()
    return href if href.lower().startswith(("http://", "https://", "mailto:")) else None


def _inline_runs(element, emphasis: int, href: str | None, out: list[Run], include_self: bool = True,
                 internal: bool = False):
    """The runs of an inline element: its text, its children and (not) its tail."""
    tag = _tag(element)
    if include_self and tag is not None:
        if tag in _ITALIC_TAGS:
            emphasis |= _ITALIC
        elif tag in _BOLD_TAGS:
            emphasis |= _BOLD
        elif tag == "a":
            href = _external_href(element) or href
            internal = internal or (element.get("href") or "").strip().startswith("#")
    if element.text:
        out.append(Run(element.text, emphasis, href, internal))
    for child in element:
        child_tag = _tag(child)
        if child_tag is None or child_tag in _SKIP_TAGS:
            pass
        elif child_tag == "br":
            out.append(_LINE_BREAK)
        elif child_tag in ("ul", "ol"):
            pass  # A nested list, read by _list_items.
        elif child_tag in _PARAGRAPH_TAGS or child_tag in _CONTAINER_TAGS or child_tag in _HEADING_TAGS:
            out.append(_LINE_BREAK)
            _inline_runs(child, emphasis, href, out, internal=internal)
            out.append(_LINE_BREAK)
        else:
            _inline_runs(child, emphasis, href, out, internal=internal)
        if child.tail:
            out.append(Run(child.tail, emphasis, href, internal))


def _split_lines(runs: Iterable[Run]) -> list[Line]:
    """Split at the line breaks and drop the lines with no text or only web page navigation."""
    lines: list[Line] = [[]]
    for run in runs:
        if run is _LINE_BREAK:
            lines.append([])
        else:
            lines[-1].append(run)
    return [line for line in lines if line_text(line) and not _is_navigation(line)]


def _is_navigation(line: Line) -> bool:
    """A link to elsewhere on the page, or a "(contents)" link back to the web contents page."""
    text_runs = [run for run in line if run.text.strip()]
    if all(run.internal for run in text_runs):
        return True
    return normalise(line_text(line)) == "contents" and any(run.href or run.internal for run in text_runs)


def _list_items(element) -> list[ListItem]:
    items = []
    for li in element:
        if _tag(li) != "li":
            continue
        runs: list[Run] = []
        _inline_runs(li, 0, None, runs, include_self=False)
        # Only the lists directly in this item: the deeper ones belong to its sub-items.
        sublists = [_list_block(child) for child in li.iter("ul", "ol") if _nearest_list_item(child) is li]
        items.append(ListItem(_split_lines(runs), sublists, _int_attribute(li, "value")))
    return items


def _int_attribute(element, name: str) -> int | None:
    try:
        return int(element.get(name, ""))
    except ValueError:
        return None


def _nearest_list_item(element):
    parent = element.getparent()
    while parent is not None and _tag(parent) != "li":
        parent = parent.getparent()
    return parent


def _list_block(element) -> Block:
    start = _int_attribute(element, "start")
    return Block("list", ordered=_tag(element) == "ol", start=1 if start is None else start,
                 number_type=(element.get("type") or "1").strip(), items=_list_items(element))


_ROMAN = ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
          (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"))


def _item_number(n: int, number_type: str) -> str:
    """The number of a list item as the print shows it, for the type attribute of its <ol>."""
    if n < 1 or number_type not in ("a", "A", "i", "I"):
        return str(n)
    number = ""
    if number_type in "aA":
        while n:
            n, letter = divmod(n - 1, 26)
            number = chr(ord("a") + letter) + number
    else:
        for value, numeral in _ROMAN:
            count, n = divmod(n, value)
            number += numeral * count
    return number.upper() if number_type.isupper() else number


def _is_caption_container(element) -> bool:
    classes = (element.get("class") or "").lower().split()
    return _tag(element) == "figure" or any("caption" in c for c in classes)


def _caption_blocks(element) -> list[Block]:
    """The photo caption of a picture: the caption text by it, else the picture's alt text."""
    runs: list[Run] = []
    if _tag(element) != "img":
        _inline_runs(element, 0, None, runs, include_self=False)
    text = line_text(runs)
    if not text:
        alts = [" ".join((img.get("alt") or "").split()) for img in
                ([element] if _tag(element) == "img" else element.iter("img"))]
        return [Block("caption", lines=[[Run(alt)]]) for alt in alts if alt]
    return [Block("caption", lines=[_join_lines(_split_lines(runs))])]


def read_blocks(container, out: list[Block], align: str = "") -> list[Block]:
    """The blocks of a container, in document order, with wrappers such as <div> flattened."""
    pending: list[Run] = []

    def flush():
        if any(run.text.strip() for run in pending if run is not _LINE_BREAK):
            out.append(Block("p", lines=_split_lines(pending), align=align))
        pending.clear()

    if container.text:
        pending.append(Run(container.text))
    for child in container:
        tag = _tag(child)
        if tag == "img" or (tag in _CONTAINER_TAGS and _is_caption_container(child)):
            flush()
            out.extend(_caption_blocks(child))
        elif tag is None or tag in _SKIP_TAGS:
            pass
        elif tag in _CONTAINER_TAGS:
            flush()
            read_blocks(child, out, (child.get("align") or align).lower())
        elif tag in _PARAGRAPH_TAGS:
            flush()
            # A picture in the paragraph is described before it.
            out.extend(caption for img in child.iter("img") for caption in _caption_blocks(img))
            runs: list[Run] = []
            _inline_runs(child, 0, None, runs, include_self=False)
            lines = _split_lines(runs)
            if lines:
                out.append(Block("p", lines=lines, align=(child.get("align") or align).lower()))
        elif tag in _HEADING_TAGS:
            flush()
            runs = []
            _inline_runs(child, 0, None, runs, include_self=False)
            lines = _split_lines(runs)
            if lines:
                out.append(Block("h", lines=lines, level=int(tag[1]), align=(child.get("align") or align).lower()))
        elif tag in ("ul", "ol"):
            flush()
            out.append(_list_block(child))
        elif tag == "blockquote":
            flush()
            out.append(Block("quote", children=read_blocks(child, [])))
        elif tag == "hr":
            flush()
            out.append(Block("hr"))
        elif tag == "table":
            flush()
            for row in child.iter("tr"):
                runs = []
                for cell in row:
                    if _tag(cell) in ("td", "th"):
                        _inline_runs(cell, 0, None, runs, include_self=False)
                        runs.append(Run(" "))
                lines = _split_lines(runs)
                if lines:
                    out.append(Block("p", lines=lines, align=align))
        elif tag == "br":
            pending.append(_LINE_BREAK)
        else:
            _inline_runs(child, 0, None, pending)
        if child.tail:
            pending.append(Run(child.tail))
    flush()
    return out


# ---------------------------------------------------------------------------
# Translating text to braille with liblouis
# ---------------------------------------------------------------------------

class Translator:
    """Translates lines of runs to contracted UEB, keeping emphasis and links as markup."""

    def __init__(self, parser_context: ParserContext = ParserContext()):
        self._parser_context = parser_context
        # Words the text also has in ordinary case ("Keane"), so names and not letters to spell ("KEANE").
        self.names: set[str] = set()
        self.untranslated: list[str] = []
        # The special symbols used, in the order they first appear: print character -> (braille, description).
        self.symbols: dict[str, tuple[str, str]] = {}

    def __call__(self, line: Sequence[Run], emphasis: bool | int = True, drop_emphasis_until: int = 0,
                 markup: bool = True) -> str:
        """The braille of a line as an HTML fragment.

        Emphasis is kept when emphasis is true, or only the kinds it names when it is a typeform such as
        louis.italic, and then not in the first drop_emphasis_until characters (for example a speaker
        label, which the braille does not make bold). With markup false the braille keeps its emphasis
        indicators but the emphasis is not also marked up with <em> and <strong>."""
        mask = (_ITALIC | _BOLD) if emphasis is True else int(emphasis)
        chars: list[str] = []
        typeform: list[int] = []
        hrefs: list[str | None] = []
        for run in line:
            run_emphasis = run.emphasis & mask
            for c in run.text.translate(_DROP_CHARS):
                if _SPACE_RE.fullmatch(c):
                    if not chars or chars[-1] == " ":
                        continue
                    c = " "
                chars.append(c)
                typeform.append(run_emphasis)
                hrefs.append(run.href)
        while chars and chars[-1] == " ":
            chars.pop(), typeform.pop(), hrefs.pop()
        # liblouis writes a character it has no braille for as an escape in 8-dot cells ("'\\xfffd'"),
        # which must never reach the reader: such characters are left out, with a warning.
        keep = [i for i, c in enumerate(chars) if c.isascii() or _has_braille(c)]
        if len(keep) < len(chars):
            self.untranslated.append("".join(chars))
            chars, typeform, hrefs = [chars[i] for i in keep], [typeform[i] for i in keep], [hrefs[i] for i in keep]
        text = "".join(chars)
        if not text:
            return ""
        text = _APOSTROPHE_RE.sub("'", text)
        # "© 2026" is closed up, as the newsletter's transcribers write it.
        while m := _COPYRIGHT_SPACE_RE.search(text):
            del typeform[m.start(1):m.end(1)], hrefs[m.start(1):m.end(1)]
            text = text[:m.start(1)] + text[m.end(1):]
        for i in range(min(drop_emphasis_until, len(typeform))):
            typeform[i] = 0
        _extend_over_punctuation(text, typeform)
        # Abbreviations read letter by letter ("US", "SHL", "EDFs") are not contracted.
        for start, end in [*_abbreviations(text, self.names), *_letter_grades(text)]:
            for i in range(start, end):
                typeform[i] |= louis.no_contract
            # In an uncontracted word liblouis takes the apostrophe of "KTAR’s" for a quotation mark.
            if text[end:end + 2] == "’s":
                text = text[:end] + "'" + text[end + 1:]
        links = self._links(text, hrefs)
        # Addresses are contracted like other text, as the newsletter's transcribers do.
        self._note_symbols(text)
        braille, _, out_pos, _ = louis.translate(_TABLES, text, typeform=list(typeform) if any(typeform) else None,
                                                  mode=louis.ucBrl)
        if _EIGHT_DOT_RE.search(braille):
            self.untranslated.append(text)
        braille, out_pos = _use_deafblind_shortform(braille, out_pos)

        def at(i: int) -> int:
            return out_pos[i] if i < len(out_pos) else len(braille)

        spans: list[tuple[int, int, str, str, int]] = []
        for start, end, href in links:
            spans.append((at(start), at(end), f'<a href="{html.escape(href, quote=True)}">', "</a>", 0))
        for flag, name in ((_ITALIC, "em"), (_BOLD, "strong")) if markup else ():
            for start, end in _runs_with(typeform, flag, text):
                spans.append((at(start), at(end), f"<{name}>", f"</{name}>", 1))
        return _add_link_breaks(_apply_spans(braille, spans))

    def _note_symbols(self, text: str):
        for c in text:
            if c in _SYMBOLS:
                self.symbols.setdefault(c, _SYMBOLS[c])
            elif not c.isascii():
                for mark in unicodedata.normalize("NFD", c)[1:]:
                    if mark in _ACCENTS:
                        self.symbols.setdefault(mark, _ACCENTS[mark])

    @staticmethod
    def _links(text: str, hrefs: list[str | None]) -> list[tuple[int, int, str]]:
        """The linked ranges: the print's own links, then addresses in the text that are not linked."""
        links = []
        i = 0
        while i < len(text):
            if hrefs[i] is None:
                i += 1
                continue
            j = i
            while j < len(text) and hrefs[j] == hrefs[i]:
                j += 1
            start, end = i, j
            while start < end and text[start] == " ":
                start += 1
            while end > start and text[end - 1] == " ":
                end -= 1
            if start < end:
                links.append((start, end, hrefs[i]))
            i = j
        for m in [*_URL_RE.finditer(text), *_EMAIL_RE.finditer(text)]:
            if any(s < m.end() and m.start() < e for s, e, _ in links):
                continue
            address = m.group(0)
            href = ("mailto:" + address if "@" in address and "://" not in address
                    else address if "://" in address else "http://" + address)
            links.append((m.start(), m.end(), href))
        return sorted(links)

    def report(self):
        for text in self.untranslated:
            msg = f"Some characters could not be translated to braille in: {text}"
            logging.warning(msg)
            self._parser_context.notify_str(NotifyLevel.WARN, msg)
        self.untranslated.clear()


_SYMBOLS_TITLE = "SPECIAL SYMBOLS"
_COPYRIGHT_SPACE_RE = re.compile(r"©( +)(?=\d)")
_EIGHT_DOT_RE = re.compile("[\u2840-\u28ff]")
# Symbols listed on the special symbols page, before the contents, when the text uses them.
_DOT_LOCATOR = ("\u2828\u283f", 'Dot locator for "mention"')
_SYMBOLS = {
    "+": ("\u2810\u2816", "Plus sign"),
    "§": ("\u2818\u280e", "Section symbol"),
    "¶": ("\u2818\u280f", "Paragraph mark"),
    "†": ("\u2808\u2820\u2839", "Dagger"),
    "‡": ("\u2808\u2820\u283b", "Double dagger"),
}
_ACCENTS = {
    "\u0301": ("\u2818\u280c", "Acute accent above following letter"),
    "\u0300": ("\u2818\u2821", "Grave accent above following letter"),
    "\u0302": ("\u2818\u2829", "Circumflex above following letter"),
    "\u0303": ("\u2818\u283b", "Tilde above following letter"),
    "\u0308": ("\u2818\u2812", "Diaeresis above following letter"),
    "\u0327": ("\u2818\u282f", "Cedilla under following letter"),
}


@functools.cache
def _has_braille(c: str) -> bool:
    return not _EIGHT_DOT_RE.search(louis.translateString(_TABLES, c, mode=louis.ucBrl))


# Where a long address may wrap: after slashes, before @, and after hyphens and underscores.
_LINK_RE = re.compile(r'(<a href="(?!#)[^"]*">)(.*?)(</a>)', re.S)
_BREAK_RE = re.compile("(\u2838\u280c)+(?=.)|(?<=.)(?=\u2808\u2801)|(?:\u2828)?\u2824(?=.)")


def _add_link_breaks(fragment: str) -> str:
    def text_breaks(m: re.Match[str]) -> str:
        parts = re.split("(<[^>]+>)", m.group(2))
        parts = [part if part.startswith("<") else _BREAK_RE.sub(lambda b: b.group(0) + "<wbr/>"
                                                                 if b.group(0) else "<wbr/>", part)
                 for part in parts]
        return m.group(1) + "".join(parts) + m.group(3)

    return _LINK_RE.sub(text_breaks, fragment)


_ABBREVIATION_RE = re.compile(r"(?<![^\W\d_])[A-Z]{2,6}s?(?![^\W\d_])")
_WORD_PUNCTUATION_RE = re.compile(r"^[(\[\"“‘]+|[)\]\"”’.,;:!?]+$")
_CAPS_WORD_RE = re.compile(r"^[^a-z]*[A-Z][^a-z]*[A-Z][^a-z]*$")


# Radio and television call letters, and the words near them that show they are call letters even when
# they spell a word ("KING", "WIND").
_CALL_LETTERS_RE = re.compile(r"[KW][A-Z]{2,3}")
_BROADCASTS = {"AM", "FM", "TV", "HD"}
_BROADCAST_RE = re.compile(r"radio|television|tv|stations?|am|fm|channel|broadcast(?:s|ing|er|ers)?|call|listeners?", re.I)
_CALL_LETTERS_WITHIN = 3


def _abbreviations(text: str, names: Iterable[str] = ()) -> list[tuple[int, int]]:
    """Short words in capitals that are read letter by letter and not part of a passage in capitals."""
    words = [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]
    bare = [_WORD_PUNCTUATION_RE.sub("", text[s:e]) for s, e in words]
    found = []
    for m in _ABBREVIATION_RE.finditer(text):
        index = next(i for i, (s, e) in enumerate(words) if s <= m.start() < e)
        # liblouis leaves the whole symbols-sequence uncontracted, so the abbreviation must be the whole
        # word, not joined to others ("CTRL+SHIFT").
        if not re.fullmatch(re.escape(m.group(0)) + r"(?:['’]s|-(?:AM|FM|TV))?", bare[index]):
            continue
        neighbours = bare[max(index - 1, 0):index] + bare[index + 1:index + 2]
        in_passage = any(_CAPS_WORD_RE.match(word) and word not in _BROADCASTS for word in neighbours)
        if not in_passage and (_spelled_out(m.group(0), names) or _are_call_letters(bare, index, m.group(0))):
            end = words[index][0] + text[words[index][0]:words[index][1]].find(bare[index]) + len(bare[index])
            found.append((m.start(), end if "-" in bare[index] else m.end()))
    return found


def _are_call_letters(bare: Sequence[str], index: int, word: str) -> bool:
    near = [*bare[max(index - _CALL_LETTERS_WITHIN, 0):index], *bare[index + 1:index + 1 + _CALL_LETTERS_WITHIN],
            *bare[index].split("-")[1:]]
    return bool(_CALL_LETTERS_RE.fullmatch(word)) and any(_BROADCAST_RE.fullmatch(w) for w in near)


# Words in capitals that are said as words, but are not in the word list.
_SAID_AS_WORDS = {"QWERTY", "OSHA", "FERPA", "CENA", "OSERS"}
_WORD_LIST_MAX = 6


@functools.cache
def _word_list() -> frozenset[str]:
    """Common English words of 3 to 6 letters (see data/words-LICENSE.txt)."""
    return frozenset(_DATA.joinpath("words.txt").read_text(encoding="ascii").split())


def _spelled_out(word: str, names: Iterable[str] = ()) -> bool:
    """Whether a word in capitals is read letter by letter: it is not an English word or a name.

    Words such as "STEM" or "SHIFT" are read as words and keep their contractions."""
    core = re.sub("s$", "", word)
    if len(core) < 3:
        return True
    return not (len(core) > _WORD_LIST_MAX or core in _SAID_AS_WORDS or core.capitalize() in names
                or core.lower() in _word_list())


# "As" as letter grades: after a word such as "my" or "straight", by another grade ("Bs and As"), or
# between words without capitals ("why As are important"), where the word "as" has no capital.
_GRADES_RE = re.compile(r"\b(?:my|our|your|his|her|their|these|those|straight|all|mostly|got|gets|getting|get|earned|"
                        r"earning|earns|earn|made|making|many|few|some|no|two|three|four|five|six|seven|eight)\s+"
                        r"[\"“]?(As)\b(?!\s+(?:a|an|the|it|if|of|for|in|to|we|he|she|they|you|I)\b)"
                        r"|\b(As)(?=(?:,?\s+(?:and|or)|,|/|\s*&)\s*[B-DF]s\b)"
                        r"|\b[B-DF]s(?:,?\s+(?:and|or|to)|,|/|\s*&)\s*(As)\b"
                        r"|(?<!\S)(?:[a-z][\w'’]*|\w+['’]s)\s+(As)(?=\s+[a-z])")


def _letter_grades(text: str) -> list[tuple[int, int]]:
    """The "As" that are letter grades, which liblouis would write with the wordsign for "as"."""
    return [m.span(m.lastindex) for m in _GRADES_RE.finditer(text)]


# "DeafBlind": liblouis does not use the shortform for "blind" after a capital inside a word.
_DEAFBLIND, _BLIND_REST = "\u2819\u2802\u280b\u2820\u2803\u2807", "\u2814\u2819"


def _use_deafblind_shortform(braille: str, out_pos: list[int]) -> tuple[str, list[int]]:
    while (found := braille.find(_DEAFBLIND + _BLIND_REST)) >= 0:
        cut = found + len(_DEAFBLIND)
        braille = braille[:cut] + braille[cut + len(_BLIND_REST):]
        out_pos = [p if p <= cut else max(p - len(_BLIND_REST), cut) for p in out_pos]
    return braille, out_pos


def _extend_over_punctuation(text: str, typeform: list[int]):
    """Emphasis takes in the punctuation straight after it ("<em>Monitor</em>." or ".”"), as in
    the BRF, so liblouis needs no terminator inside the symbols-sequence. A possessive is taken in
    too ("<em>Monitor</em>’s"), so the emphasis does not end inside the word.

    Punctuation between two emphasised titles ("<em>Women in Cuba</em>; <em>Socialism</em>") is
    not taken in: it keeps them apart, where liblouis would otherwise make them one passage."""
    for flag in (_ITALIC, _BOLD):
        for i in range(1, len(text)):
            if not typeform[i - 1] & flag or typeform[i] & flag:
                continue
            if m := _POSSESSIVE_RE.match(text, i):
                for j in range(i, m.end()):
                    typeform[j] |= flag
            elif text[i] in _TRAILING_PUNCTUATION and not _next_word_has(text, typeform, i, flag):
                typeform[i] |= flag


_POSSESSIVE_RE = re.compile(r"['’]s\b")


def _next_word_has(text: str, typeform: list[int], i: int, flag: int) -> bool:
    """Whether the word after the punctuation at i, past a space, starts with the emphasis."""
    j = i
    while j < len(text) and (text[j] in _TRAILING_PUNCTUATION or text[j] == " "):
        j += 1
    return j < len(text) and " " in text[i:j] and bool(typeform[j] & flag)


def _runs_with(typeform: list[int], flag: int, text: str) -> list[tuple[int, int]]:
    """The ranges with the flag, without spaces at either end."""
    ranges = []
    i = 0
    while i < len(typeform):
        if not typeform[i] & flag:
            i += 1
            continue
        j = i
        while j < len(typeform) and typeform[j] & flag:
            j += 1
        start, end = i, j
        while start < end and text[start] == " ":
            start += 1
        while end > start and text[end - 1] == " ":
            end -= 1
        if start < end:
            ranges.append((start, end))
        i = j
    return ranges


def _apply_spans(braille: str, spans: list[tuple[int, int, str, str, int]]) -> str:
    """Insert the tags around the braille. Links are outside emphasis where both start or end together."""
    opens: dict[int, list[tuple[int, int, str]]] = {}
    closes: dict[int, list[tuple[int, int, str]]] = {}
    for start, end, open_tag, close_tag, rank in spans:
        # The braille blank before an indicator or after the emphasised word belongs outside.
        while end > start and braille[end - 1] == "⠀":
            end -= 1
        while start < end and braille[start] == "⠀":
            start += 1
        if start >= end:
            continue
        opens.setdefault(start, []).append((rank, -end, open_tag))
        closes.setdefault(end, []).append((-rank, -start, close_tag))
    out = []
    for i in range(len(braille) + 1):
        out.extend(tag for *_, tag in sorted(closes.get(i, [])))
        out.extend(tag for *_, tag in sorted(opens.get(i, [])))
        if i < len(braille):
            out.append(html.escape(braille[i], quote=False))
    return fix_em_strong_xml("".join(out))


# ---------------------------------------------------------------------------
# Writing the newsletter markup
# ---------------------------------------------------------------------------

def _element(tag: str, inner: str, cls: str = "", element_id: str = "") -> str:
    attributes = (f' class="{cls}"' if cls else "") + (f' id="{html.escape(element_id, quote=True)}"' if element_id else "")
    return f"<{tag}{attributes}>{inner}</{tag}>"


def _is_contents(block: Block) -> bool:
    return block.kind == "h" and normalise(block.text) == "contents"


def _is_article_title(block: Block) -> bool:
    return block.kind == "h" and block.level <= 2 and not _is_contents(block)


def _bold_prefix(line: Line) -> str:
    """The text at the start of the line that is bold."""
    text = []
    for run in line:
        if run.emphasis & _BOLD or not run.text.strip():
            text.append(run.text)
        else:
            break
    return "".join(text)


def _is_all_bold(block: Block) -> bool:
    letters = [(c, run.emphasis) for line in block.lines for run in line for c in run.text if c.isalnum()]
    return bool(letters) and sum(1 for _, e in letters if e & _BOLD) >= 0.9 * len(letters)


def _speaker_label(block: Block) -> str | None:
    """The bold "Name:" a speaker turn starts with, or None."""
    if block.kind != "p" or not block.lines or _is_all_bold(block):
        return None
    prefix = _SPACE_RE.sub(" ", _bold_prefix(block.lines[0])).strip()
    first = line_text(block.lines[0])
    # The colon is sometimes just after the bold text.
    if prefix and not prefix.endswith(":") and first[len(prefix):len(prefix) + 1] == ":":
        prefix += ":"
    if not prefix.endswith(":"):
        return None
    label = prefix[:-1].strip()
    words = label.split()
    if not words or len(words) > 6 or normalise(label) in _NOT_SPEAKERS:
        return None
    return label


def _label_length(line: Line, label: str) -> int:
    """How many characters of the translated line (after space collapsing) the label and colon take."""
    text = line_text(line)
    end = text.find(":", len(label) - 1)
    return end + 1 if end >= 0 else 0


def _is_person(label: str) -> bool:
    words = label.split()
    return len(words) >= 2 and all(w[0].isupper() or w.lower() in ("of", "de", "van", "von", "la") for w in words)


@dataclass
class _Para:
    """A paragraph as the newsletter sees it, after splitting the print paragraph at its line breaks."""
    kind: str
    lines: list[Line]
    block: Block
    label: str | None = None


class IssueWriter:
    def __init__(self, translate: Translator):
        self.translate = translate
        self.ids: dict[int, str] = {}
        self._used_ids: set[str] = set()

    # Front matter ----------------------------------------------------------

    def front_matter_group(self, blocks: Sequence[Block]) -> str:
        inner = []
        for block in blocks:
            if block.kind == "list":
                inner.append(self.list_block(block))
                continue
            if block.kind == "quote":
                inner.append(self.front_matter_group(block.children))
                continue
            if block.kind == "caption":
                inner.extend(self.caption(line) for line in block.lines)
                continue
            for line in block.lines:
                text = line_text(line)
                if not text or re.fullmatch(r"[_\-=*\s]+", text):
                    continue
                if len(text) > _TITLEPAGE_LINE_MAX:
                    inner.append(_element("p", self.translate(line)))
                    continue
                if block.kind == "h" and block.level == 1:
                    line = _upper(line)  # The masthead title, which the braille capitalizes.
                inner += [_element("p", self.translate(part, emphasis=False), "titlepage")
                          for part in _split_at_gaps(line)]
        return _element("div", "".join(inner), "fm-group") if inner else ""

    def title_page(self, blocks: Sequence[Block]) -> str:
        """The title page and masthead, in the groups of lines the newsletter sets off with blank lines.

        The masthead title is the document's title heading. "Published by the" goes with the
        president and address after it, and the phone, email and web lines are a group of their own."""
        groups: list[list[str]] = []
        join_next = False
        for block in blocks:
            if block.kind == "h" and block.level == 1:
                title = _upper(_join_lines(block.lines))
                groups.append([_element("h1", self.translate(title, emphasis=False), element_id="title")])
                join_next = False
                continue
            if block.kind != "p":
                groups.append([self.front_matter_group([block])])
                join_next = False
                continue
            for n, group in enumerate(self._title_page_groups(block)):
                if n == 0 and join_next and groups:
                    groups[-1].extend(group)
                else:
                    groups.append(group)
            join_next = bool(re.match(r"published by\b", block.text, re.I))
        return "".join(group[0] if group[0].startswith('<div class="fm-group">') else
                       _element("div", "".join(group), "fm-group") for group in groups if any(group))

    def _title_page_groups(self, block: Block) -> list[list[str]]:
        groups: list[list[str]] = [[]]
        previous = ""
        for line in block.lines:
            text = line_text(line)
            if not text or re.fullmatch(r"[_\-=*\s]+", text):
                continue
            if len(text) > _TITLEPAGE_LINE_MAX:
                groups[-1].append(_element("p", self.translate(line)))
                continue
            if _CONTACT_RE.match(text) and groups[-1] and not _CONTACT_RE.match(previous):
                groups.append([])
            previous = text
            for part in _split_at_gaps(line):
                groups[-1].extend(_element("p", braille, "titlepage") for braille in self._title_page_lines(part))
        return [group for group in groups if group]

    def _title_page_lines(self, line: Line) -> list[str]:
        """The braille lines of a title page line, broken where the newsletter breaks it."""
        def pieces(part: Line, m: re.Match[str] | None) -> list[Line]:
            return [_slice(part, *m.span(g)) for g in (1, 2)] if m else [part]

        out = []
        for part in pieces(line, _TITLEPAGE_BREAK_RE.match(line_text(line))):
            braille = self.translate(part, emphasis=False)
            label = _TITLEPAGE_LABEL_RE.match(line_text(part))
            if label and len(re.sub("<[^>]+>", "", braille)) > _BRAILLE_LINE:
                out += [self.translate(piece, emphasis=False) for piece in pieces(part, label)]
            else:
                out.append(braille)
        return out

    def special_symbols(self) -> str:
        """The special symbols page: the symbols the text uses, after the dot locator for "mention"."""
        symbols = self.translate.symbols
        if not symbols:
            return ""
        # Each symbol is shown after the dot locator, so it reads as itself.
        items = [_element("li", braille + "\u2800" + self.translate([Run(description)]))
                 for braille, description in [_DOT_LOCATOR, *((_DOT_LOCATOR[0] + b, d) for b, d in symbols.values())]]
        return (_element("h1", self.translate([Run(_SYMBOLS_TITLE)], emphasis=False))
                + _element("ul", "".join(items)))

    # Contents --------------------------------------------------------------

    def contents(self, title: Block, blocks: Sequence[Block], articles: Sequence[tuple[Block, str]],
                 has_copyright: bool = False) -> str:
        """The contents list. The copyright line after it is only kept when the front matter has no
        copyright notice (has_copyright), as in the issues with the older page layout."""
        before, entries, after = [], [], []
        next_article = 0
        for block in blocks:
            found = self._find_article(block, articles, next_article) if block.kind == "p" else None
            if found is None:
                if not entries and _VOLUME_RE.match(block.text):
                    continue  # The volume and date are on the title page.
                if has_copyright and _COPYRIGHT_LINE_RE.match(block.text):
                    continue
                (after if entries else before).append(block)
                continue
            next_article = found + 1
            text = self.translate(_join_lines(block.lines), emphasis=_ITALIC)
            entries.append(f'<li><a href="#{html.escape(articles[found][1], quote=True)}">{text}</a></li>')
        nav = [_element("h1", self.translate(_join_lines(title.lines), emphasis=False), "toc-title")]
        nav += [self.centered(block) for block in before]
        if entries:
            nav.append(_element("ul", "".join(entries), "toc no-pages"))
        return _element("nav", "".join(nav), "toc") + "".join(self.centered(block) for block in after)

    @staticmethod
    def _find_article(block: Block, articles: Sequence[tuple[Block, str]], start: int) -> int | None:
        key = normalise(line_text(block.lines[0])) if block.lines else ""
        whole = normalise(block.text)
        if not key:
            return None
        best, best_ratio = None, _FUZZY_TITLE_RATIO
        for i in range(start, len(articles)):
            title = normalise(articles[i][0].text)
            if title and (title == key or whole.startswith(title)):
                return i
            ratio = difflib.SequenceMatcher(None, key, title).ratio()
            if ratio > best_ratio:
                best, best_ratio = i, ratio
        return best

    def centered(self, block: Block) -> str:
        if block.kind != "p":
            return self.body([block])
        return "".join(_element("p", self.translate(line, emphasis=False), "centered") for line in block.lines)

    # Articles --------------------------------------------------------------

    def article_id(self, block: Block) -> str:
        if id(block) not in self.ids:
            base = slug(block.text) or "article"
            article_id, n = base, 2
            while article_id in self._used_ids:
                article_id, n = f"{base}-{n}", n + 1
            self._used_ids.add(article_id)
            self.ids[id(block)] = article_id
        return self.ids[id(block)]

    def article_title(self, block: Block) -> str:
        return _element("h1", self.translate(_join_lines(block.lines), emphasis=_ITALIC), "article-title",
                        self.article_id(block))

    def byline(self, block: Block) -> str:
        return _element("p", self.translate(_join_lines(block.lines), emphasis=False), "byline")

    def body(self, blocks: Sequence[Block], in_quote: bool = False) -> str:
        """The blocks of an article: its headings, and the sections between them."""
        if not in_quote:
            blocks = _wrap_quotations(blocks)
        out, section = [], []
        for block in blocks:
            if block.kind == "h":
                out.append(self.section(section, in_quote))
                section = []
                level = _SUBHEADING_LEVELS.get(normalise(block.text), 2 if block.level <= 3 else 3)
                out.append(_element(f"h{level}", self.translate(_join_lines(block.lines), emphasis=_ITALIC)))
            else:
                section.append(block)
        out.append(self.section(section, in_quote))
        return "".join(out)

    def section(self, blocks: Sequence[Block], in_quote: bool = False) -> str:
        paras = [para for block in blocks for para in _paras(block)]
        _mark_list_items(paras)
        labels = [p.label for p in paras if p.kind == "label"]
        # Bold labels in consecutive paragraphs that never repeat are a list (such as sponsor levels);
        # a speaker who is named once is a transcript when the turn is followed by ordinary paragraphs.
        adjacent_labels = any(a.kind == b.kind == "label" for a, b in zip(paras, paras[1:]))
        is_transcript = bool(labels) and (
                len(set(labels)) < len(labels)
                or any(p.kind == "direction" for p in paras)
                or sum(1 for label in set(labels) if _is_person(label)) >= 2
                or (not adjacent_labels and any(_is_person(label) for label in labels)))
        out: list[str] = []
        transcript: list[str] | None = None
        letter: list[str] | None = None
        letter_closed = False
        i = 0
        while i < len(paras):
            para = paras[i]
            target = transcript if transcript is not None else letter if letter is not None else out
            if is_transcript and para.kind == "label" and transcript is None:
                if letter is not None:
                    out.append(_element("div", "".join(letter), "letter"))
                    letter = None
                transcript = []
                target = transcript
            if letter is not None and letter_closed and para.kind not in ("lines", "short", "cc"):
                out.append(_element("div", "".join(letter), "letter"))
                letter = None
                target = transcript if transcript is not None else out
            if transcript is None and letter is None and self._starts_letter(paras, i):
                letter, letter_closed = [], False
                target = letter
            if para.kind == "conversation":
                j = i
                while j < len(paras) and paras[j].kind == "conversation":
                    j += 1
                target.append(_element("blockquote", "".join(_element("p", self.translate(line), "dialogue")
                                                             for p in paras[i:j] for line in p.lines)))
                i = j
                continue
            if para.kind in ("item", "italic") and letter is None:
                j = i
                while j < len(paras) and paras[j].kind == para.kind:
                    j += 1
                if para.kind == "item":
                    # Short lines or "Label: names" introduced by a colon, such as award winners, form a list.
                    target.append(_element("ul", "".join(_element("li", self.translate(line))
                                                         for p in paras[i:j] for line in p.lines)))
                    i = j
                    continue
                if j - i >= 2 and not in_quote:
                    # Several paragraphs wholly in italics are quoted material, such as a quoted email.
                    target.append(_element("blockquote", "".join(_element("p", self.translate(p.lines[0]), "quote")
                                                                 for p in paras[i:j])))
                    i = j
                    continue
            if para.kind == "label" and not is_transcript:
                # Bold "Label:" items that are not speakers, such as sponsor levels, form a list.
                j = i
                while j < len(paras) and paras[j].kind == "label":
                    j += 1
                if j - i >= 2:
                    target.append(_element("ul", "".join(_element("li", self.translate(p.lines[0]))
                                                         for p in paras[i:j])))
                    i = j
                    continue
                target.append(_element("p", self.translate(para.lines[0]), "quote" if in_quote else ""))
            elif para.kind == "label":
                line = para.lines[0]
                target.append(_element("p", self.translate(line, drop_emphasis_until=_label_length(line, para.label)),
                                       "dialogue"))
            elif para.kind == "direction":
                target.append(_element("p", self.translate(para.lines[0]), "direction"))
            elif para.kind == "caption":
                target.append(self.caption(para.lines[0]))
            elif para.kind == "block":
                target.append(self.other_block(para.block))
            elif letter is not None:
                letter_closed = self._letter_part(para, letter, letter_closed)
            elif para.kind == "note":
                target.append(_element("p", self.translate(para.lines[0], markup=False), "left-justified"))
            elif para.kind == "centered":
                target.append(_element("p", self.translate(para.lines[0], emphasis=False), "centered"))
            elif para.kind == "date":
                target.append(_element("p", self.translate(para.lines[0]), "left-justified"))
            elif para.kind == "verse":
                target.append(self.verse(para))
            elif para.kind in ("lines", "cc"):
                target.append(_element("div", "".join(_element("p", self.translate(line)) for line in para.lines),
                                       "roster"))
            elif para.kind == "salutation":
                target.append(_element("p", self.translate(para.lines[0]), "salutation"))
            elif para.kind == "closing":
                target.append(_element("p", self.translate(para.lines[0]), "closing"))
            else:
                cls = "dialogue-cont" if target is transcript else "quote" if in_quote else ""
                target.append(_element("p", self.translate(para.lines[0]), cls))
            i += 1
        if letter is not None:
            (transcript if transcript is not None else out).append(_element("div", "".join(letter), "letter"))
        if transcript is not None:
            out.append(_element("div", "".join(transcript), "transcript"))
        return "".join(out)

    @staticmethod
    def _starts_letter(paras: Sequence[_Para], i: int) -> bool:
        """A date line or an inside address followed shortly by "Dear ...:" starts a letter."""
        if paras[i].kind == "salutation":
            return True
        if paras[i].kind not in ("date", "lines"):
            return False
        return any(p.kind == "salutation" for p in paras[i + 1:i + 4])

    def _letter_part(self, para: _Para, letter: list[str], closed: bool) -> bool:
        """Add a paragraph to the letter; returns whether the letter has reached its closing."""
        if para.kind == "date":
            letter.append(_element("p", self.translate(para.lines[0]), "left-justified"))
        elif para.kind == "lines" and not closed:
            letter.append(_element("div", "".join(_element("p", self.translate(line)) for line in para.lines),
                                   "address"))
        elif para.kind == "verse":
            letter.append(self.verse(para))
        elif para.kind == "salutation":
            letter.append(_element("p", self.translate(para.lines[0]), "salutation"))
        elif para.kind == "cc":
            letter.append(_element("div", "".join(_element("p", self.translate(line)) for line in para.lines),
                                   "address"))
        elif para.kind == "closing" or (closed and para.kind in ("lines", "short")):
            letter.extend(_element("p", self.translate(line), "closing") for line in para.lines)
            return True
        else:
            letter.append(_element("p", self.translate(para.lines[0])))
        return closed

    def verse(self, para: _Para) -> str:
        return _element("div", "".join(_element("p", self.translate(line)) for line in para.lines), "verse")

    def caption(self, line: Line) -> str:
        """A photo caption, 7-5, in transcriber's note indicators in place of the print's brackets."""
        line = _strip_brackets(line)
        label = _CAPTION_RE.match(line_text(line))
        label_text = _SPACE_RE.sub(" ", label.group(0)).strip() if label else "PHOTO CAPTION:"
        description = _drop_prefix(line, len(label.group(0))) if label else line
        # The label is translated on its own, so its capitals do not make a capitals passage with the
        # description's first word ("PHOTO CAPTION: A hand-drawn...").
        braille = self.translate([Run(label_text)]) + "\u2800" + self.translate(description)
        return _element("p", _TN_OPEN + braille + _TN_CLOSE, "caption")

    def other_block(self, block: Block) -> str:
        if block.kind == "list":
            return self.list_block(block)
        if block.kind == "quote":
            return _element("blockquote", self.body(block.children, in_quote=True))
        return ""

    def list_block(self, block: Block, nested: bool = False) -> str:
        items = []
        n = block.start - 1
        for item in block.items:
            n = n + 1 if item.value is None else item.value
            if not item.lines and not item.sublists:
                continue
            lines = list(item.lines)
            first = lines.pop(0) if lines else []
            if block.ordered:
                number = _item_number(n, block.number_type) + "."
                # Not when the print also has the number in the text.
                prefix = "" if line_text(first).startswith(number) else number + " "
            else:
                prefix = "" if nested or line_text(first).startswith(("•", "●", "▪", "-")) else _BULLET
            inner = [self.translate([Run(prefix), *first]) if first else ""]
            sub_items = []
            for line in lines:
                if block.ordered and _SUB_ITEM_RE.match(line_text(line)):
                    sub_items.append(_element("li", self.translate(line)))
                elif sub_items:
                    sub_items[-1] = sub_items[-1][:-len("</li>")] + _element("p", self.translate(line), "note") + "</li>"
                else:
                    inner.append(_element("p", self.translate(line), "note"))
            if sub_items:
                inner.append(_element("ul", "".join(sub_items)))
            inner += [self.list_block(sub, nested=True) for sub in item.sublists]
            items.append(_element("li", "".join(inner)))
        return _element("ul", "".join(items), "steps" if block.ordered and not nested else "")


def _strip_brackets(line: Line) -> Line:
    """The line without the square brackets around all of it."""
    runs = [run for run in line if run.text]
    text = line_text(runs)
    if not text.startswith("["):
        return list(line)
    first = next(i for i, run in enumerate(runs) if run.text.strip())
    runs[first] = replace(runs[first], text=runs[first].text.lstrip()[1:])
    last = max(i for i, run in enumerate(runs) if run.text.strip())
    if runs[last].text.rstrip().endswith("]"):
        runs[last] = replace(runs[last], text=runs[last].text.rstrip()[:-1])
    return runs


def _drop_prefix(line: Line, length: int) -> Line:
    """The line without the first length characters of its text (counted as line_text counts them)."""
    out: Line = []
    for run in line:
        if length > 0:
            text = _SPACE_RE.sub(" ", run.text).lstrip() if not out and length else _SPACE_RE.sub(" ", run.text)
            if len(text) <= length:
                length -= len(text)
                continue
            run = replace(run, text=text[length:])
            length = 0
        out.append(run)
    return out


def _slice(line: Line, start: int, end: int) -> Line:
    """Part of a line, counted in the characters of its runs, with each piece's own emphasis and link."""
    out: Line = []
    position = 0
    for run in line:
        text = run.text[max(start - position, 0):max(end - position, 0)]
        position += len(run.text)
        if text:
            out.append(replace(run, text=text))
    return out


def _collapse_spaces(line: Line) -> Line:
    """The line with its spaces collapsed, so that its runs' text is exactly line_text(line)."""
    out: Line = []
    space = True
    for run in line:
        text = _SPACE_RE.sub(" ", run.text)
        if space:
            text = text.lstrip(" ")
        if text:
            space = text.endswith(" ")
            out.append(replace(run, text=text))
    while out and not (text := out[-1].text.rstrip(" ")):
        out.pop()
    if out:
        out[-1] = replace(out[-1], text=text)
    return out


def _split_at_gaps(line: Line) -> list[Line]:
    """The parts of a title page line between its wide gaps ("Vol. 69, No. 9        October 2026")."""
    parts, start = [], 0
    text = "".join(run.text for run in line)
    for gap in _TITLEPAGE_GAP_RE.finditer(text):
        parts.append(_slice(line, start, gap.start()))
        start = gap.end()
    parts.append(_slice(line, start, len(text)))
    return [part for part in map(_collapse_spaces, parts) if part]


def _upper(line: Line) -> Line:
    return [replace(run, text=run.text.upper()) for run in line]


# A paragraph ending "..., part of which said:" introduces quoted material that the print does not mark up.
_QUOTE_INTRO_RE = re.compile(r"\b(?:said|says|wrote|writes|reads|read|stated|states)\s*:$", re.I)
_QUOTE_MARKS = "\"“‘'"
_QUOTE_LIST_WITHIN = 12


def _wrap_quotations(blocks: Sequence[Block]) -> list[Block]:
    """Wrap the quoted material after an introduction such as "part of which said:" in a quote block.

    It is the paragraph after the introduction or, when a list follows before the next heading,
    everything to the end of that list (a quoted profile ending with a list of achievements).
    A paragraph that opens with a quotation mark is quoted in the text itself, so it is left alone."""
    out: list[Block] = []
    i = 0
    while i < len(blocks):
        block = blocks[i]
        out.append(block)
        i += 1
        if block.kind != "p" or not block.lines or not _QUOTE_INTRO_RE.search(line_text(block.lines[-1])):
            continue
        if i >= len(blocks) or blocks[i].kind != "p" or blocks[i].text[:1] in _QUOTE_MARKS:
            continue
        end = i + 1
        for j in range(i + 1, min(i + _QUOTE_LIST_WITHIN, len(blocks))):
            if blocks[j].kind in ("h", "hr", "quote"):
                break
            if blocks[j].kind == "list":
                end = j + 1
                break
        out.append(Block("quote", children=list(blocks[i:end])))
        i = end
    return out


def _join_lines(lines: Sequence[Line]) -> Line:
    joined: Line = []
    for line in lines:
        if joined:
            joined.append(Run(" "))
        joined.extend(line)
    return joined


# "Label: names", with a label of at most ten words (it may hold initials, as in "Melva T. Owen").
_ITEM_RE = re.compile(r"^((?:[^\s:!?]+ ){0,9}[^\s:!?]+):\s+\S")
_ITEM_MAX = 400


def _mark_list_items(paras: list[_Para]):
    """Mark the short lines and "Label: names" paragraphs that follow a paragraph ending in a colon."""
    for i in range(1, len(paras)):
        intro = paras[i - 1]
        if intro.kind == "item" or not intro.lines or not line_text(intro.lines[-1]).endswith(":"):
            continue
        j = i
        while j < len(paras):
            para = paras[j]
            texts = [line_text(line) for line in para.lines]
            if para.kind == "lines" or (para.kind in ("p", "short") and len(texts[0]) <= _ITEM_MAX
                                         and (_ITEM_RE.match(texts[0]) or para.kind == "short")):
                para.kind = "item"
                j += 1
            else:
                break
        # The same labels again are speakers, as in a sample conversation ("Person 1:", "Person 2:").
        labels = [m.group(1) for p in paras[i:j] for line in p.lines if (m := _ITEM_RE.match(line_text(line)))]
        if len(set(labels)) < len(labels):
            for para in paras[i:j]:
                para.kind = "conversation"
            continue
        # A lone short line after a colon is not a list: it may be a quoted title or a heading.
        if j - i == 1 and len(paras[i].lines) == 1 and not _ITEM_RE.match(line_text(paras[i].lines[0])):
            paras[i].kind = "short"


def _is_all_italic(block: Block) -> bool:
    letters = [run.emphasis for line in block.lines for run in line for c in run.text if c.isalnum()]
    return bool(letters) and sum(1 for e in letters if e & _ITALIC and not e & _BOLD) >= 0.9 * len(letters)


_VERSE_LINE_MAX = 80
_VERSE_WORDS_MIN = 3
# Lines that run on from the line before, as the lines of a sentence broken into verse do.
_RUN_ON_RE = re.compile(r"(?:[a-z]|(?:And|But|Or|Nor|For|That|Who|Whose|Which|Where|When|While|With|Of|In|On|To|From|"
                        r"Through|As|If|Till|Until|Like|Upon|Beneath|Within|Without)\b)")


def _is_verse(texts: Sequence[str]) -> bool:
    """Whether the lines of a print paragraph are verse: sentences broken into short lines.

    Addresses, officers and award winners are also short lines, but they are names and places: most of
    their words are capitalized, or they hold numbers or a "Label:"."""
    if len(texts) < 3 or any(len(t) > _VERSE_LINE_MAX or _ITEM_RE.match(t) or re.search(r"\d|@|://", t) for t in texts):
        return False
    if _CLOSING_RE.match(texts[0]) or _CC_RE.match(texts[0]) or _SALUTATION_RE.match(texts[0]):
        return False

    def is_sentence_like(text: str) -> bool:
        words = re.findall(r"[^\W\d_][\w'’]*", text)
        return len(words) >= _VERSE_WORDS_MIN and sum(w[0].islower() for w in words) >= len(words) / 2

    if sum(map(is_sentence_like, texts)) < 0.75 * len(texts):
        return False
    return any(re.search(r"[.,;:!?—]\W*$", t) for t in texts) or any(_RUN_ON_RE.match(t) for t in texts[1:])


def _paras(block: Block) -> list[_Para]:
    """Split a print block into the newsletter's paragraphs and say what each one is."""
    if block.kind == "caption":
        return [_Para("caption", block.lines, block)]
    if block.kind != "p":
        return [_Para("block", [], block)]
    if _CAPTION_RE.match(block.text):
        return [_Para("caption", [_join_lines(block.lines)], block)]
    if block.align == "center":
        return [_Para("centered", [line], block) for line in block.lines]
    texts = [line_text(line) for line in block.lines]
    if _is_verse(texts):
        return [_Para("verse", block.lines, block)]
    if _is_all_bold(block):
        return [_Para("note", [line], block) for line in block.lines]
    if _is_all_italic(block) and sum(len(t) for t in texts) > _LINES_MAX:
        return [_Para("italic", [line], block) for line in block.lines]
    if len(block.lines) == 1:
        text = texts[0]
        label = _speaker_label(block)
        if label:
            return [_Para("label", block.lines, block, label)]
        if _DIRECTION_RE.match(text):
            return [_Para("direction", block.lines, block)]
        if _DATE_RE.match(text):
            return [_Para("date", block.lines, block)]
        if _SALUTATION_RE.match(text):
            return [_Para("salutation", block.lines, block)]
        if _CLOSING_RE.match(text):
            return [_Para("closing", block.lines, block)]
        if _CC_RE.match(text):
            return [_Para("cc", block.lines, block)]
        if len(text) <= _LINES_MAX and not re.search(r"[.!?:]\W*$", text):
            return [_Para("short", block.lines, block)]
        return [_Para("p", block.lines, block)]
    if _CC_RE.match(texts[0]):
        return [_Para("cc", block.lines, block)]
    if all(len(t) <= _LINES_MAX for t in texts):
        return [_Para("lines", block.lines, block)]
    # Long lines: the print breaks paragraphs with <br>.
    label = _speaker_label(block)
    paras = [_Para("label", [block.lines[0]], block, label)] if label else _paras(Block("p", [block.lines[0]]))
    for line in block.lines[1:]:
        paras += _paras(Block("p", [line]))
    return paras


def _all_blocks(blocks: Iterable[Block]) -> Iterable[Block]:
    """The blocks and those inside them, with the items of lists as blocks of their own."""
    for block in blocks:
        yield block
        yield from _all_blocks(block.children)
        for item in block.items:
            yield Block("p", lines=item.lines)
            yield from _all_blocks(item.sublists)


_SYMBOLS_PLACEHOLDER = "<?special-symbols?>"
_BYLINE_RE = re.compile(r"(?:(?:presented|written|compiled|edited|remarks|interview)\s+)?by\s", re.I)


def _issue_title(root) -> str:
    title = " ".join((root.findtext(".//title") or "").split())
    return re.sub(r"^Complete\s+", "", title, flags=re.I)


_COPYRIGHT_YEAR_RE = re.compile(r"(?:Copyright|©)\s*(?:©\s*)?((?:19|20)\d\d)\b", re.I)
_YEAR_RE = re.compile(r"\b((?:19|20)\d\d)\b")
_CREATOR = "NFB"


def print_html_metadata(data: bytes) -> list[MetadataItem]:
    """The package metadata that the print HTML of an issue gives: its title, creator and copyright year."""
    root = lxml.html.document_fromstring(decode_print_html(data))
    title = _issue_title(root)
    metadata: list[MetadataItem] = [Creator(_CREATOR)]
    if title:
        metadata.append(Title(title))
    # The year of the issue itself, as an article may have a copyright notice of its own.
    if year := _YEAR_RE.search(title) or _COPYRIGHT_YEAR_RE.search(root.text_content()):
        metadata.append(DateCopyrighted(year.group(1)))
    return metadata


def convert_print_html(text: str, parser_context: ParserContext = ParserContext(),
                       document_title: list[str] | None = None) -> str:
    """The NFB eBraille body markup for the print HTML of an issue.

    The text is the file as read with surrogateescape, so its bytes are decoded here."""
    root = lxml.html.document_fromstring(decode_print_html(text.encode("utf-8", "surrogateescape")))
    if document_title is not None:
        document_title.append(_issue_title(root))
    body = root.body if root.find("body") is not None or root.tag == "body" else root
    blocks = read_blocks(body, [])
    translate = Translator(parser_context)
    translate.names = set(re.findall(r"\b[A-Z][a-z]+\b", " ".join(b.text for b in _all_blocks(blocks))))
    writer = IssueWriter(translate)

    # The title page and masthead end at the first rule, or else at the first article.
    first_hr = next((i for i, b in enumerate(blocks) if b.kind == "hr"), None)
    first_heading = next((i for i, b in enumerate(blocks) if _is_article_title(b) and b.level == 2
                          or _is_contents(b)), len(blocks))
    front_end = first_hr if first_hr is not None and first_hr < first_heading else first_heading
    out = [writer.title_page(blocks[:front_end])]
    # The special symbols page goes before the contents, or after the title page when there are none.
    has_contents = any(_is_contents(b) for b in blocks[front_end:])
    if not has_contents:
        out.append(_SYMBOLS_PLACEHOLDER)

    articles = [(b, writer.article_id(b)) for b in blocks[front_end:] if _is_article_title(b)]
    i = front_end
    after_break = True  # No separator before the first article after the front matter or the contents.
    in_article = False
    loose: list[Block] = []
    while i < len(blocks):
        block = blocks[i]
        if block.kind == "hr":
            i += 1
            continue
        if _is_contents(block):
            j = i + 1
            while j < len(blocks) and blocks[j].kind not in ("h", "hr"):
                j += 1
            if loose:
                out.append(writer.front_matter_group(loose))
                loose = []
            if _SYMBOLS_PLACEHOLDER not in out:
                out.append(_SYMBOLS_PLACEHOLDER)
            has_copyright = any(_COPYRIGHT_NOTICE_RE.search(b.text) for b in _all_blocks(blocks[:i]))
            out.append(writer.contents(block, blocks[i + 1:j], articles, has_copyright))
            after_break, in_article = True, False
            i = j
            continue
        if _is_article_title(block):
            if loose:
                out.append(writer.front_matter_group(loose))
                loose = []
            if not after_break:
                out.append(_element("p", SEPARATOR, "separator"))
            out.append(writer.article_title(block))
            after_break, in_article = False, True
            i += 1
            if i < len(blocks) and blocks[i].kind == "p" and _BYLINE_RE.match(blocks[i].text) \
                    and len(blocks[i].text) < 300:
                out.append(writer.byline(blocks[i]))
                i += 1
            j = i
            while j < len(blocks) and blocks[j].kind != "hr" and not _is_article_title(blocks[j]) \
                    and not _is_contents(blocks[j]):
                j += 1
            out.append(writer.body(blocks[i:j]))
            i = j
            continue
        # Text between the rules before the first article, such as notes on the audio edition.
        loose.append(block)
        i += 1
    if loose:
        out.append(writer.front_matter_group(loose) if not in_article else writer.body(loose))
    translate.report()
    # The symbols are known once all the text is translated.
    return "".join(out).replace(_SYMBOLS_PLACEHOLDER, writer.special_symbols())


def complete_xhtml(document: str, title: str) -> str:
    """The volume as an XHTML content document: the XHTML namespace, the braille language and a title."""
    document = document.replace(
        "<html>", f'<html xmlns="http://www.w3.org/1999/xhtml" lang="{BRAILLE_LANGUAGE}" xml:lang="{BRAILLE_LANGUAGE}">', 1)
    return document.replace("<head>", f"<head>\n    <title>{html.escape(title or 'Braille Monitor', quote=False)}</title>", 1)


def create_print_html_parser(html_path: str) -> list[Parser]:
    """The passes converting a print HTML file, given as the text to parse, to an eBraille volume."""
    logging.info("Converting the print HTML %s to eBraille without BRF files.", html_path)
    title: list[str] = []
    return [
        Parser("Convert print HTML to contracted braille",
               lambda text, context: convert_print_html(text, context, document_title=title)),
        Parser("Make complete XML", xhtml_fixup_detector),
        Parser("Convert u+2800 to regular space as per ebraille standard", lambda x, _: x.replace("\u2800", " ")),
        Parser("Add the XHTML namespace, language and title", lambda x, _: complete_xhtml(x, title[-1] if title else "")),
    ]
