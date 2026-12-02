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
import html
import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

import louis
import lxml.html
from louis.bundled import table_path

from brf2ebrl.common.detectors import xhtml_fixup_detector
from brf2ebrl.common.emphasis_detectors import fix_em_strong_xml
from brf2ebrl.parser import Parser, ParserContext, NotifyLevel
from brf2ebrl_nfb.print_source import normalise, slug

_TABLES = [table_path("unicode.dis"), table_path("en-ueb-g2.ctb")]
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
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.I)
_DATE_RE = re.compile(r"^(?:January|February|March|April|May|June|July|August|September|October|November|"
                      r"December)\s+\d{1,2},\s*\d{4}\.?$")
_SALUTATION_RE = re.compile(r"^(?:Dear\b.{1,80}[:,]|To Whom It May Concern[:,]?)$", re.I)
_CLOSING_RE = re.compile(r"^(?:Sincerely(?: yours)?|Respectfully(?: yours| submitted)?|(?:Best |Warm |Kind )?[Rr]egards|"
                         r"Yours (?:truly|sincerely)|Very truly yours|Cordially|With (?:warm |best )?regards)[,.]?$")
_CC_RE = re.compile(r"^(?:cc|bcc)\s*:", re.I)
_DIRECTION_RE = re.compile(r"^[\[(][^\[\]()]{1,200}[\])]$")
_SUB_ITEM_RE = re.compile(r"^(?:[A-Za-z]|\d{1,2}|[ivx]{1,4})[.)]\s")
_NOT_SPEAKERS = {"from the editor", "editors note", "note", "editor", "update", "source", "re", "subject"}
_APOSTROPHE_RE = re.compile(r"(?<![^\s(\[])[‘’](?=\d)")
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
    items: list["ListItem"] = field(default_factory=list)
    children: list["Block"] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(line_text(line) for line in self.lines).strip()


@dataclass
class ListItem:
    lines: list[Line]
    sublists: list[Block]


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
        items.append(ListItem(_split_lines(runs), sublists))
    return items


def _nearest_list_item(element):
    parent = element.getparent()
    while parent is not None and _tag(parent) != "li":
        parent = parent.getparent()
    return parent


def _list_block(element) -> Block:
    try:
        start = int(element.get("start", "1"))
    except ValueError:
        start = 1
    return Block("list", ordered=_tag(element) == "ol", start=start, items=_list_items(element))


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
        if tag is None or tag in _SKIP_TAGS:
            pass
        elif tag in _CONTAINER_TAGS:
            flush()
            read_blocks(child, out, (child.get("align") or align).lower())
        elif tag in _PARAGRAPH_TAGS:
            flush()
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
        self.untranslated: list[str] = []

    def __call__(self, line: Sequence[Run], emphasis: bool = True, drop_emphasis_until: int = 0) -> str:
        """The braille of a line as an HTML fragment.

        Emphasis is kept only when emphasis is true, and then not in the first drop_emphasis_until
        characters (for example a speaker label, which the braille does not make bold)."""
        chars: list[str] = []
        typeform: list[int] = []
        hrefs: list[str | None] = []
        for run in line:
            run_emphasis = run.emphasis if emphasis else 0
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
        text = "".join(chars)
        if not text:
            return ""
        # A quotation mark before digits is an apostrophe ("in ’98").
        text = _APOSTROPHE_RE.sub("'", text)
        for i in range(min(drop_emphasis_until, len(typeform))):
            typeform[i] = 0
        _extend_over_punctuation(text, typeform)
        # Abbreviations read letter by letter ("US", "SHL", "EDFs") are not contracted.
        for start, end in _abbreviations(text):
            for i in range(start, end):
                typeform[i] |= louis.no_contract
        links = self._links(text, hrefs)
        # Addresses are contracted like other text, as the newsletter's transcribers do.
        braille, _, out_pos, _ = louis.translate(_TABLES, text, typeform=list(typeform) if any(typeform) else None,
                                                  mode=louis.ucBrl)
        if "\\" in braille or any("" <= c <= "" for c in braille):
            self.untranslated.append(text)

        def at(i: int) -> int:
            return out_pos[i] if i < len(out_pos) else len(braille)

        spans: list[tuple[int, int, str, str, int]] = []
        for start, end, href in links:
            spans.append((at(start), at(end), f'<a href="{html.escape(href, quote=True)}">', "</a>", 0))
        for flag, name in ((_ITALIC, "em"), (_BOLD, "strong")):
            for start, end in _runs_with(typeform, flag, text):
                spans.append((at(start), at(end), f"<{name}>", f"</{name}>", 1))
        return _apply_spans(braille, spans)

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


_ABBREVIATION_RE = re.compile(r"(?<![^\W\d_])[A-Z]{2,6}s?(?![^\W\d_])")
_WORD_PUNCTUATION_RE = re.compile(r"^[(\[\"“‘]+|[)\]\"”’.,;:!?]+$")
_CAPS_WORD_RE = re.compile(r"^[^a-z]*[A-Z][^a-z]*[A-Z][^a-z]*$")


def _abbreviations(text: str) -> list[tuple[int, int]]:
    """Short words in capitals that are not part of a passage in capitals."""
    words = [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]
    found = []
    for m in _ABBREVIATION_RE.finditer(text):
        index = next(i for i, (s, e) in enumerate(words) if s <= m.start() < e)
        neighbours = [text[s:e] for s, e in words[max(index - 1, 0):index] + words[index + 1:index + 2]]
        # liblouis leaves the whole symbols-sequence uncontracted, so the abbreviation must be the whole
        # word: not joined to others ("CTRL+SHIFT") and not possessive (its apostrophe would become a quote).
        whole_word = _WORD_PUNCTUATION_RE.sub("", text[words[index][0]:words[index][1]]) == m.group(0)
        if whole_word and not any(_CAPS_WORD_RE.match(word) for word in neighbours) and _spelled_out(m.group(0)):
            found.append((m.start(), m.end()))
    return found


_CAPITALIZED_WORDS = {"AND", "FOR", "THE", "OF", "WITH", "YOU", "BUT", "NOT", "CAN", "ALL", "OUR", "WAS", "HIS",
                      "HER", "ARE", "ONE", "NOW", "YES", "WHO", "HOW", "WHY", "OUT", "OFF", "NEW", "DAY", "WAY"}


def _spelled_out(word: str) -> bool:
    """Whether a word in capitals is read letter by letter: short, or not pronounceable ("SHL", "LACCD").

    Words such as "STEM" or "SHIFT" are read as words and keep their contractions."""
    core = re.sub("s$", "", word)
    if core in _CAPITALIZED_WORDS:
        return False
    return len(core) <= 3 or not re.search("[AEIOUY]", core) or bool(re.search("[^AEIOUY]{3}$", core))


def _extend_over_punctuation(text: str, typeform: list[int]):
    """Emphasis takes in the punctuation straight after it ("<em>Monitor</em>." or ".”"), as in
    the BRF, so liblouis needs no terminator inside the symbols-sequence."""
    for flag in (_ITALIC, _BOLD):
        for i in range(1, len(text)):
            if typeform[i - 1] & flag and not typeform[i] & flag and text[i] in _TRAILING_PUNCTUATION:
                typeform[i] |= flag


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
            for line in block.lines:
                text = line_text(line)
                if not text or re.fullmatch(r"[_\-=*\s]+", text):
                    continue
                if len(text) > _TITLEPAGE_LINE_MAX:
                    inner.append(_element("p", self.translate(line)))
                    continue
                raw = "".join(run.text for run in line).strip()
                if block.kind == "h" and block.level == 1:
                    raw = raw.upper()  # The masthead title, which the braille capitalizes.
                for part in _TITLEPAGE_GAP_RE.split(raw):
                    if part.strip():
                        inner.append(_element("p", self.translate(_line_with_text(line, part), emphasis=False),
                                              "titlepage"))
        return _element("div", "".join(inner), "fm-group") if inner else ""

    # Contents --------------------------------------------------------------

    def contents(self, title: Block, blocks: Sequence[Block], articles: Sequence[tuple[Block, str]]) -> str:
        before, entries, after = [], [], []
        next_article = 0
        for block in blocks:
            found = self._find_article(block, articles, next_article) if block.kind == "p" else None
            if found is None:
                (after if entries else before).append(block)
                continue
            next_article = found + 1
            text = self.translate(_join_lines(block.lines), emphasis=False)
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
        return _element("h1", self.translate(_join_lines(block.lines), emphasis=False), "article-title",
                        self.article_id(block))

    def byline(self, block: Block) -> str:
        return _element("p", self.translate(_join_lines(block.lines), emphasis=False), "byline")

    def body(self, blocks: Sequence[Block], in_quote: bool = False) -> str:
        """The blocks of an article: its headings, and the sections between them."""
        out, section = [], []
        for block in blocks:
            if block.kind == "h":
                out.append(self.section(section, in_quote))
                section = []
                level = 2 if block.level <= 3 else 3
                out.append(_element(f"h{level}", self.translate(_join_lines(block.lines), emphasis=False)))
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
            elif para.kind == "block":
                target.append(self.other_block(para.block))
            elif letter is not None:
                letter_closed = self._letter_part(para, letter, letter_closed)
            elif para.kind == "note":
                target.append(_element("p", self.translate(para.lines[0]), "left-justified"))
            elif para.kind == "centered":
                target.append(_element("p", self.translate(para.lines[0], emphasis=False), "centered"))
            elif para.kind == "date":
                target.append(_element("p", self.translate(para.lines[0]), "left-justified"))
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

    def other_block(self, block: Block) -> str:
        if block.kind == "list":
            return self.list_block(block)
        if block.kind == "quote":
            return _element("blockquote", self.body(block.children, in_quote=True))
        return ""

    def list_block(self, block: Block, nested: bool = False) -> str:
        items = []
        for n, item in enumerate(block.items, start=block.start):
            if not item.lines and not item.sublists:
                continue
            lines = list(item.lines)
            first = lines.pop(0) if lines else []
            prefix = "" if nested else f"{n}. " if block.ordered else "" if line_text(first).startswith(
                ("•", "●", "▪", "-")) else _BULLET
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


def _line_with_text(line: Line, text: str) -> Line:
    """A line of the given text with the emphasis and link of the line's first run."""
    first = next((run for run in line if run.text.strip()), Run(""))
    return [Run(text, first.emphasis, first.href)]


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


def _paras(block: Block) -> list[_Para]:
    """Split a print block into the newsletter's paragraphs and say what each one is."""
    if block.kind != "p":
        return [_Para("block", [], block)]
    if block.align == "center":
        return [_Para("centered", [line], block) for line in block.lines]
    texts = [line_text(line) for line in block.lines]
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


def convert_print_html(text: str, parser_context: ParserContext = ParserContext()) -> str:
    """The NFB eBraille body markup for the print HTML of an issue."""
    root = lxml.html.document_fromstring(text)
    body = root.body if root.find("body") is not None or root.tag == "body" else root
    blocks = read_blocks(body, [])
    translate = Translator(parser_context)
    writer = IssueWriter(translate)

    # The title page and masthead end at the first rule, or else at the first article.
    first_hr = next((i for i, b in enumerate(blocks) if b.kind == "hr"), None)
    first_heading = next((i for i, b in enumerate(blocks) if _is_article_title(b) and b.level == 2
                          or _is_contents(b)), len(blocks))
    front_end = first_hr if first_hr is not None and first_hr < first_heading else first_heading
    out = [writer.front_matter_group([block]) for block in blocks[:front_end]]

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
            out.append(writer.contents(block, blocks[i + 1:j], articles))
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
            if i < len(blocks) and blocks[i].kind == "p" and re.match(r"by\s", blocks[i].text, re.I) \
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
    return "".join(out)


def create_print_html_parser(html_path: str) -> list[Parser]:
    """The passes converting a print HTML file, given as the text to parse, to an eBraille volume."""
    logging.info("Converting the print HTML %s to eBraille without BRF files.", html_path)
    return [
        Parser("Convert print HTML to contracted braille", convert_print_html),
        Parser("Make complete XML", xhtml_fixup_detector),
        Parser("Convert u+2800 to regular space as per ebraille standard", lambda x, _: x.replace("⠀", " ")),
    ]
