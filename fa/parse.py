"""Parsing: inline-XBRL HTML to clean text to Item sections. Framework-free.

Modern 10-Ks and 10-Qs are inline XBRL: ordinary HTML with machine-readable
tags wrapped around the numbers plus hidden metadata blocks. The parser has
four jobs (PRD Section 7.4): strip what humans never see, keep tables readable
as text, normalize whitespace, and cut the document into its Items.

Item detection is a heuristic, not a library, on purpose: every filing-splitter
library breaks on some filer's formatting, and owning the heuristic means
owning the fix. The known failure it handles: the table of contents also says
"Item 1A". Explicit page references identify contents entries before duplicate
body headings compete for a section; an unusually long preamble must not make
the contents page look like the real final Item.
"""
from __future__ import annotations

import re
import warnings
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag, XMLParsedAsHTMLWarning

# iXBRL documents trip this warning; lxml handles them fine.
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

WHITESPACE_RE = re.compile(r"[ \t ]+")
BLANK_LINES_RE = re.compile(r"\n{3,}")
TOC_LINE_RE = re.compile(r"(?im)^\s*table of contents\s*$")
PAGE_NUMBER_RE = re.compile(r"(?im)^\s*\d{1,3}\s*$")

# 10-K Items (Regulation S-K) and the 10-Q Part I / Part II items we care about.
TENK_TITLES = {
    "1": "Business", "1A": "Risk Factors", "1B": "Unresolved Staff Comments",
    "1C": "Cybersecurity", "2": "Properties", "3": "Legal Proceedings",
    "4": "Mine Safety Disclosures", "5": "Market for Registrant's Common Equity",
    "6": "[Reserved]", "7": "Management's Discussion and Analysis",
    "7A": "Quantitative and Qualitative Disclosures About Market Risk",
    "8": "Financial Statements and Supplementary Data",
    "9": "Changes in and Disagreements with Accountants",
    "9A": "Controls and Procedures", "9B": "Other Information",
    "9C": "Disclosure Regarding Foreign Jurisdictions",
    "10": "Directors, Executive Officers and Corporate Governance",
    "11": "Executive Compensation", "12": "Security Ownership",
    "13": "Certain Relationships and Related Transactions",
    "14": "Principal Accountant Fees", "15": "Exhibits and Financial Statement Schedules",
    "16": "Form 10-K Summary",
}

ITEM_RE = re.compile(r"(?im)^\s*item\s+(\d{1,2}[a-c]?)\s*[.:\-–—]?\s*(.{0,120})$")
PART_RE = re.compile(r"(?im)^\s*part\s+(i{1,3}|iv)\b")

MIN_SECTION_CHARS = 200  # ambiguous short fragments need explicit body evidence
_CONTINUED_RE = re.compile(r"\s*\((?:continued|cont\.?)\)\s*$", re.IGNORECASE)
# Normalized tables retain their page-number column. Dot leaders express the
# same navigation structure in plain-text contents pages. A bare trailing
# number is deliberately insufficient: it may be part of the actual title.
_CONTENTS_PAGE_RE = re.compile(
    r"(?:\|\s*|\.{2,}\s*)(?:\d{1,4}(?:\s*[-–]\s*\d{1,4})?|"
    r"(?=[ivxlcdm])m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3}))\s*$",
    re.IGNORECASE,
)
_SIGNATURES_RE = re.compile(r"(?im)^\s*signatures\s*$")
_EXPLICIT_SHORT_BODY_RE = re.compile(r"(?:none|not applicable|\[?reserved\]?)[.]?", re.IGNORECASE)


@dataclass
class Section:
    label: str      # "1A" for a 10-K, "PII-1A" for a 10-Q, "PR-0" for a press release
    title: str
    text: str
    ordinal: int


_MAX_SPAN_REPEAT = 6
_TRAILING_CELL_MARKS = {")", "%", ")%", "%)"}
# Only column headers that name a period or a change are repeated across the
# columns they span. Repeating arbitrary spanning text (an exhibit index's
# "Description" cells) tripled whole tables.
_SPAN_HEADER_RE = re.compile(
    r"\b(?:months?|quarters?|years?|weeks?|ended|ending|as\s+of|change|"
    r"january|february|march|april|may|june|july|august|september|october|"
    r"november|december|(?:19|20)\d{2})\b|%",
    re.IGNORECASE,
)


def _table_to_text(table: Tag) -> str:
    """Render an HTML table as pipe-separated rows so numbers keep their labels.

    Filers split a value across cells ("(1,234" then ")"; "12" then "%") and
    spread a period header across the columns it covers with colspan. The
    closing mark is reattached to its number and a spanning header cell is
    repeated for each column it spans, so "Three Months Ended | Nine Months
    Ended" over four date columns stays aligned with the values beneath it.
    Currency-symbol cells and empty cells are dropped, as before.
    """
    rows = []
    for tr in table.find_all("tr"):
        cells: list[str] = []
        for position, cell in enumerate(tr.find_all(["td", "th"])):
            text = WHITESPACE_RE.sub(" ", cell.get_text(" ", strip=True))
            if text in _TRAILING_CELL_MARKS:
                if cells:
                    cells[-1] = cells[-1] + text
                continue
            if text in ("", "$"):
                continue
            repeat = 1
            if position > 0 and len(text) <= 40 and _SPAN_HEADER_RE.search(text):
                try:
                    repeat = max(1, min(_MAX_SPAN_REPEAT, int(cell.get("colspan", 1))))
                except (TypeError, ValueError):
                    repeat = 1
            cells.extend([text] * repeat)
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def html_to_text(html: str) -> str:
    """Strip the invisible, flatten the visible, keep tables as pipe rows."""
    soup = BeautifulSoup(html, "lxml")

    for tag in soup.find_all(["script", "style", "ix:header", "head"]):
        tag.decompose()
    for tag in soup.find_all(style=re.compile(r"display\s*:\s*none", re.IGNORECASE)):
        tag.decompose()

    for table in soup.find_all("table"):
        table.replace_with("\n" + _table_to_text(table) + "\n")

    # Block elements become line breaks so headings sit on their own lines,
    # which is what the Item regex anchors on.
    for tag in soup.find_all(["p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr"]):
        tag.insert_before("\n")
        tag.insert_after("\n")

    text = soup.get_text()
    text = text.replace("\xa0", " ")
    text = "\n".join(WHITESPACE_RE.sub(" ", line).strip() for line in text.splitlines())
    text = BLANK_LINES_RE.sub("\n\n", text)
    text = TOC_LINE_RE.sub("", text)
    text = PAGE_NUMBER_RE.sub("", text)  # bare page numbers
    return text.strip()


def split_items(text: str, form: str) -> list[Section]:
    """Cut a 10-K or 10-Q into Items. Falls back to one section if none found."""
    headings: list[tuple[int, str, str]] = []  # (position, label, title)
    part = ""
    position = 0
    for line in text.splitlines(keepends=True):
        part_match = PART_RE.match(line)
        if part_match:
            part = part_match.group(1).upper()
        item_match = ITEM_RE.match(line)
        if item_match and not _CONTENTS_PAGE_RE.search(item_match.group(2)):
            label = item_match.group(1).upper()
            if form.startswith("10-Q"):
                label = f"P{part or 'I'}-{label}"
            headings.append((position, label, item_match.group(2).strip(" .:-")))
        position += len(line)

    if not headings:
        return [Section("ALL", "Full document", text, 0)]

    # Running page headers repeat an Item on every page ("Item 1. Financial
    # Statements (Continued)"). Consecutive headings with the same label are
    # one continued section, not a new one; before this merge, only the single
    # longest page survived and Ford's 10-Q lost nine tenths of its text.
    runs: list[tuple[int, str, str]] = []
    for pos, label, title in headings:
        if runs and runs[-1][1] == label:
            continue
        runs.append((pos, label, _CONTINUED_RE.sub("", title).strip(" .:-")))

    # Explicit contents entries have already been excluded by their source
    # structure. Preserve the existing longest-run fallback for remaining
    # ambiguous duplicates, including filers without page-reference columns.
    spans: dict[str, tuple[int, int, str]] = {}
    for i, (pos, label, title) in enumerate(runs):
        end = runs[i + 1][0] if i + 1 < len(runs) else len(text)
        if label == "16" and form.startswith("10-K"):
            # Signatures are outside the final body Item. Keeping this boundary
            # makes an explicit "None" summary honest without assigning the
            # signature block (or an earlier contents preamble) to that Item.
            signatures = _SIGNATURES_RE.search(text, pos, end)
            if signatures:
                end = signatures.start()
        if label not in spans or (end - pos) > (spans[label][1] - spans[label][0]):
            spans[label] = (pos, end, title)

    sections: list[Section] = []
    ordered = sorted(spans.items(), key=lambda kv: kv[1][0])
    for ordinal, (label, (start, end, title)) in enumerate(ordered):
        body = text[start:end].strip()
        remainder = body.partition("\n")[2].strip()
        if len(body) < MIN_SECTION_CHARS and not _EXPLICIT_SHORT_BODY_RE.fullmatch(remainder):
            continue
        default_title = TENK_TITLES.get(label.split("-")[-1], "")
        sections.append(Section(label, title or default_title, body, ordinal))
    return sections or [Section("ALL", "Full document", text, 0)]


def split_press_release(text: str) -> list[Section]:
    """EX-99.1 has no Items. Split on short ALL-CAPS or Title Case headings."""
    parts: list[Section] = []
    buffer: list[str] = []
    title = "Press release"
    ordinal = 0

    def is_heading(line: str) -> bool:
        stripped = line.strip()
        if " | " in stripped or not (3 < len(stripped) < 90):
            return False
        return (stripped.isupper() or stripped.istitle()) and not stripped.endswith(".")

    for line in text.splitlines():
        if is_heading(line) and sum(len(b) for b in buffer) > 400:
            parts.append(Section(f"PR-{ordinal}", title, "\n".join(buffer).strip(), ordinal))
            ordinal += 1
            buffer, title = [], line.strip()
        else:
            buffer.append(line)
    if buffer:
        parts.append(Section(f"PR-{ordinal}", title, "\n".join(buffer).strip(), ordinal))
    return parts
