"""Check an export claim by claim (D7.8).

Rules, on the rendered text:

1. Every sourced-claim line (each non-blank, non-heading line of an
   "Evidence" or "Answer" section, outside literal blocks) has at least one
   citation marker.
2. Every marker resolves to an entry under "Sources".
3. Every source entry has a document date and a captured date (YYYY-MM-DD).
4. No source is orphaned: each is cited by a claim or by another source's
   inputs.

HTML exports are reduced to the same line structure first. CSV tables are
checked row by row (:func:`lint_csv`): every figure needs an accession or a
``source_note`` saying why there is none, a filed date and a captured date.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from fa.user_work.exports import CLAIM_SECTIONS, CSV_COLUMNS, SOURCES_SECTION, SPACE_PROVENANCE_COLUMNS

MARKER = re.compile(r"(?<!\\)\[([A-Za-z0-9][A-Za-z0-9:_-]{0,79})\](?!\()")
SOURCE_ENTRY = re.compile(r"^\[([A-Za-z0-9][A-Za-z0-9:_-]{0,79})\] ")
FENCE = re.compile(r"^(`{3,})(.*)$")
DATED = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass
class SourceEntry:
    marker: str
    document_date: bool = False
    captured: bool = False
    cites: set[str] = field(default_factory=set)


@dataclass
class LintReport:
    claim_lines: int = 0
    claims_with_markers: int = 0
    markers: int = 0
    sources: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def coverage(self) -> float:
        """Share of claim lines that carry a marker (1.0 when there are none)."""
        return self.claims_with_markers / self.claim_lines if self.claim_lines else 1.0


def _sections(text: str):
    """Yield (section title, line) for lines outside literal blocks."""
    section, fence = None, ""
    for line in text.splitlines():
        if fence:
            if line.strip() == fence:
                fence = ""
            continue
        opening = FENCE.match(line)
        if opening:
            fence = opening.group(1)
            continue
        if line.startswith("## "):
            section = line[3:].strip()
        elif line.startswith("# "):
            section = None
        yield section, line


def _read_source_field(entry: SourceEntry, line: str) -> None:
    body = line[2:]
    if body.startswith("Document date:") and DATED.search(body):
        entry.document_date = True
    if body.startswith("Captured:") and DATED.search(body):
        entry.captured = True
    entry.cites |= set(MARKER.findall(body))


def lint_markdown(text: str) -> LintReport:
    report = LintReport()
    cited: set[str] = set()
    entries: dict[str, SourceEntry] = {}
    current: SourceEntry | None = None
    for section, line in _sections(text):
        if not line.strip() or line.startswith("#"):
            continue
        if section in CLAIM_SECTIONS:
            markers = MARKER.findall(line)
            report.claim_lines += 1
            report.markers += len(markers)
            if markers:
                report.claims_with_markers += 1
            else:
                report.errors.append(f"Claim without a citation marker: {line[:120]}")
            cited |= set(markers)
        elif section == SOURCES_SECTION:
            heading = SOURCE_ENTRY.match(line)
            if heading:
                if heading.group(1) in entries:
                    report.errors.append(f"Source [{heading.group(1)}] is listed twice.")
                current = entries.setdefault(heading.group(1), SourceEntry(heading.group(1)))
            elif current is not None and line.startswith("- "):
                _read_source_field(current, line)
    report.sources = len(entries)
    _check_sources(report, cited, entries)
    return report


def _check_sources(report: LintReport, cited: set[str], entries: dict[str, SourceEntry]) -> None:
    referenced = set(cited)
    for entry in entries.values():
        referenced |= entry.cites - {entry.marker}
    for marker in sorted(referenced - set(entries)):
        report.errors.append(f"Marker [{marker}] does not resolve to a source.")
    for entry in entries.values():
        if not entry.document_date:
            report.errors.append(f"Source [{entry.marker}] has no document date.")
        if not entry.captured:
            report.errors.append(f"Source [{entry.marker}] has no captured date.")
        if entry.marker not in referenced:
            report.errors.append(f"Source [{entry.marker}] is not cited by any claim.")


class _Lines(HTMLParser):
    """Turns the HTML export back into the Markdown line structure."""
    _PREFIX = {"h1": "# ", "h2": "## ", "h3": "### ", "li": "- ", "p": ""}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self._buffer: list[str] | None = None
        self._prefix = ""

    def handle_starttag(self, tag, attrs):
        if tag in self._PREFIX or tag == "pre":
            self._buffer, self._prefix = [], self._PREFIX.get(tag, "")

    def handle_endtag(self, tag):
        if self._buffer is None or not (tag in self._PREFIX or tag == "pre"):
            return
        text = "".join(self._buffer)
        if tag == "pre":
            self.lines += ["`" * 12, text, "`" * 12]
        else:
            # Literal brackets came from escaped text; keep them from posing as markers.
            self.lines.append(self._prefix + text.replace("\u0001", "\\[").replace("\u0002", "\\]"))
        self._buffer = None

    def handle_data(self, data):
        if self._buffer is not None:
            self._buffer.append(data)


def lint_html(text: str) -> LintReport:
    # Entity-escaped brackets (&#91; &#93;) are literal text, not markers.
    parser = _Lines()
    parser.feed(text.replace("&#91;", "\u0001").replace("&#93;", "\u0002"))
    return lint_markdown("\n".join(parser.lines))


def _row_errors(number: int, row: dict[str, str]) -> list[str]:
    name = f"Row {number} [{row.get('evidence_id') or 'no evidence id'}]"
    errors = []
    if not (row.get("accession") or "").strip() and not (row.get("source_note") or "").strip():
        errors.append(f"{name} has no accession and no source note explaining why.")
    if not DATED.match((row.get("filed") or "").strip()):
        errors.append(f"{name} has no filed date.")
    if not DATED.match((row.get("captured_at") or "").strip()):
        errors.append(f"{name} has no captured date.")
    return errors


def lint_csv(text: str) -> LintReport:
    """Each table row is a sourced figure: it keeps its filing (or says why not) and its dates."""
    report = LintReport()
    reader = csv.DictReader(io.StringIO(text.removeprefix("\ufeff")))
    # A team-space export appends its provenance columns after the export columns (S9 F10).
    if tuple(reader.fieldnames or ()) not in (CSV_COLUMNS, CSV_COLUMNS + SPACE_PROVENANCE_COLUMNS):
        report.errors.append("The table does not have the export columns: " + ", ".join(CSV_COLUMNS) + ".")
        return report
    for number, row in enumerate(reader, start=1):
        errors = _row_errors(number, row)
        report.claim_lines += 1
        report.claims_with_markers += not errors
        report.errors += errors
    return report
