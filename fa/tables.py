"""Tables in filing text, read deterministically and turned into checked facts.

Segment notes and non-GAAP reconciliations live in tables the XBRL company
facts feed does not carry. In the chunk store they are pipe-delimited text:
a units line ("(in millions)"), header rows naming the columns (segments,
or periods), and data rows with a label and one figure per column, with
parentheses for negatives and a dash for nothing. This module parses that
text without a model, so every extracted figure is verbatim by construction
and carries the block, row, and column it came from; each becomes a fact
the report can cite and the verifier can bind, and totals and shares are
computed from them like any other derived fact.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Mapping

from fa import fiscal, fiscal_identity

_SCALE_RE = re.compile(r"\(\s*(?:\$|us\$|usd|dollars|amounts|figures)?\s*in\s+(millions|thousands|billions)\b[^)]*\)|"
                       r"\bin\s+(millions|thousands|billions)\s+of\s+(?:usd|u\.s\.|dollars)", re.IGNORECASE)
_FLAT_PERIOD = r"Q[1-4][- ]?20\d{2}|[1-4]Q[- ]?20\d{2}|FY[- ]?\d{2,4}|20\d{2}|YoY|QoQ|TTM"
_FLAT_HEADER_RE = re.compile(r"((?:(?:" + _FLAT_PERIOD + r")\s+){2,}(?:" + _FLAT_PERIOD + r"))")
_FLAT_TOKEN = r"(?:\(?-?\$?[\d,]+(?:\.\d+)?\)?%?(?:\s*bp)?|[—–-](?=\s))"


def _scale_in(text: str) -> tuple[str, float] | None:
    found = _SCALE_RE.search(text or "")
    if not found:
        return None
    word = (found.group(1) or found.group(2)).lower()
    return word, SCALES[word]
_NUMBER_RE = re.compile(r"^\(?\s*\$?\s*-?[\d,]+(?:\.\d+)?\s*\)?\s*%?$")
_YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")
_PERIOD_PHRASE_RE = re.compile(
    r"(?P<span>three|six|nine|twelve)\s+months\s+ended\s+(?P<month>[A-Z][a-z]+)\s+(?P<day>\d{1,2}),?\s*(?P<year>20\d{2})?",
    re.IGNORECASE)
_YEAR_ENDED_RE = re.compile(r"(?:fiscal\s+)?years?\s+ended\s+(?P<month>[A-Z][a-z]+)\s+(?P<day>\d{1,2}),?\s*(?P<year>20\d{2})?", re.IGNORECASE)
_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                        "september", "october", "november", "december"], 1)}
SCALES = {"thousands": 1e3, "millions": 1e6, "billions": 1e9}
SEGMENT_RE = re.compile(
    r"\bsegments?\b|\bby\s+segment\b|\bgeograph\w*|\bby\s+region\b|\bregions?\b|\bproduct\s+lines?\b|\bby\s+product\b|"
    r"\bbusiness\s+units?\b|\breportable\b|\bamericas\b|\bgreater\s+china\b|\bintelligent\s+cloud\b|\baws\b|"
    r"\bservices\s+(?:vs|versus|and)\s+products\b|\bproducts\s+(?:vs|versus|and)\s+services\b|\bbreakdown\s+by\b",
    re.IGNORECASE)
NON_GAAP_RE = re.compile(
    r"\bnon[- ]gaap\b|\badjusted\s+(?:ebitda|eps|earnings|net\s+income|operating\s+income|margin)\b|"
    r"\breconciliation\b|\breconcile\s+(?:gaap|adjusted)\b|\bgaap\s+to\s+non\b", re.IGNORECASE)


@dataclass
class Table:
    block_n: int
    scale_word: str
    scale: float
    columns: list[str]
    column_periods: list[str | None]
    rows: list[dict]                   # {"label": str, "cells": [str|None], "values": [float|None], "block_n": int}
    context: str = ""
    key: str = ""                      # unique within one extraction; facts carry it
    accession: str = ""
    continuation: bool = False         # rows that continue the previous block's table (its header was cut off)
    block: dict = field(default_factory=dict)
    column_ends: list[str | None] = field(default_factory=list)
    fiscal_identities: Mapping[str, dict] | None = None

    def to_dict(self) -> dict:
        return {"block": self.block_n, "key": self.key, "scale": self.scale_word, "columns": self.columns,
                "column_periods": self.column_periods,
                "rows": [{"label": r["label"], "cells": r["cells"], "values": r["values"]} for r in self.rows]}


REVENUE_MIX_RE = re.compile(
    r"\bmakes?\s+(?:its\s+)?money\b|\bmake\s+money\b|\bearns?\s+(?:its\s+)?(?:revenue|money)\b|"
    r"\bgenerates?\s+(?:its\s+)?(?:revenue|money)\b|\bsources?\s+of\s+(?:revenue|income)\b|"
    r"\brevenue\s+(?:mix|sources?|streams?|lines?|categories|composition|breakdown)\b|"
    r"\brevenues?\s+by\s+(?:source|category|type|line|business|product|stream)\b|"
    r"\bdisaggregat\w*\s+(?:of\s+)?revenue|"
    r"\b(?:percentage|percent|share|%)\s+of\s+(?:its\s+|total\s+|net\s+)*revenues?\b.*\b(?:business|group|line|unit|segment|source|category|each)\b|"
    r"\bbusiness\s+(?:groups?|lines?|units?)\b.*\brevenue|\brevenue\b.*\bbusiness\s+(?:groups?|lines?|units?)\b",
    re.IGNORECASE)

TABLE_KINDS = {
    "segments": ("What the segments show", "Segments", "How is the business split across segments?"),
    "non_gaap": ("What the reconciliation shows", "Non-GAAP reconciliation", "How do the adjusted figures reconcile to GAAP?"),
    "revenue_mix": ("Where the revenue comes from", "Revenue mix",
                    "How does the company make money, and which line matters most?"),
}


def table_kind(question: str) -> str | None:
    text = question or ""
    if NON_GAAP_RE.search(text):
        return "non_gaap"
    if SEGMENT_RE.search(text):
        return "segments"
    if REVENUE_MIX_RE.search(text):
        return "revenue_mix"
    return None


def parse_number(cell: str) -> float | None:
    text = (cell or "").strip()
    if not text or text in ("—", "-", "–", "N/A", "n/a", "*"):
        return None
    if not _NUMBER_RE.match(text):
        return None
    negative = text.startswith("(") or text.endswith(")") or "-" in text.replace("(", "").replace(")", "")[:1]
    digits = re.sub(r"[^\d.]", "", text)
    if not digits or digits == ".":
        return None
    value = float(digits)
    return -value if negative else value


def _split(line: str) -> list[str]:
    return [cell.strip() for cell in line.split("|")]


def _is_header(cells: list[str]) -> bool:
    numeric = sum(1 for c in cells[1:] if parse_number(c) is not None and not _YEAR_RE.match(c.strip()))
    return numeric == 0 and len(cells) >= 2


def _legacy_period_label_for(header: str, hint: str, year_end_month: int | None) -> str | None:
    """Retain the historical year-ending convention for synthetic fixtures only."""
    header = header or ""
    year_match = _YEAR_RE.match(header.strip())
    # The column's own words first ("Three Months Ended March 31, 2026"),
    # then the lines above the table.
    phrase = _PERIOD_PHRASE_RE.search(header) or _PERIOD_PHRASE_RE.search(hint or "")
    annual = _YEAR_ENDED_RE.search(header) or _YEAR_ENDED_RE.search(hint or "")
    year = int(year_match.group(0)) if year_match else None
    if year is None and annual and annual.group("year") and _YEAR_ENDED_RE.search(header):
        year = int(annual.group("year"))      # "Year Ended December 31, 2025" names its own year
    if year is None and phrase is None:
        # A segment column under a row of one repeated year: the hint's year.
        hinted = re.findall(r"\b(20\d{2})\b", hint or "")
        if hinted and len(set(hinted)) == 1:
            year = int(hinted[0])
    if phrase and (year or phrase.group("year")):
        y = year or int(phrase.group("year"))
        month = _MONTHS.get(phrase.group("month").lower())
        if month and year_end_month:
            from datetime import date
            import calendar
            end = date(y, month, min(int(phrase.group("day")), calendar.monthrange(y, month)[1]))
            fy, quarter = fiscal.fiscal_label(end, year_end_month)
            span = phrase.group("span").lower()
            if span == "three":
                return f"Q{quarter} {fy}"
            return f"{span} months to Q{quarter} {fy}"
    if year and (annual or not phrase):
        return f"FY{year}"
    return None


def _printed_period(token: str) -> str | None:
    """An explicit source Q/FY name does not need a calendar inference."""
    match = re.fullmatch(r"(?:Q([1-4])|([1-4])Q)[- ]?(?:FY\s*)?(20\d{2})", token.strip(), re.I)
    if match:
        return f"Q{match[1] or match[2]} {match[3]}"
    match = re.fullmatch(r"(?:FY|fiscal(?:\s+year)?)[- ]?([\d]{2}|[\d]{4})", token.strip(), re.I)
    if match:
        year = int(match[1])
        return f"FY{year if year > 99 else 2000 + year}"
    return None


def _identity_end(label: str, identities: Mapping[str, dict]) -> str | None:
    from fa.analytics import parse_label
    parsed = parse_label(label)
    if parsed is None:
        return None
    year, quarter = parsed
    matches = [end for end, identity in identities.items()
               if identity.get("fiscal_year") == year
               and (identity.get("fiscal_quarter") == quarter if quarter else identity.get("period_kind") == "annual")]
    return matches[0] if len(matches) == 1 else None


def _column_basis(header: str, hint: str) -> str:
    pattern = r"\b(?:three|six|nine|twelve)\s+months\s+ended\b|\byears?\s+ended\b|\bas (?:of|at)\b"
    return header if re.search(pattern, header, re.I) else hint or ""


def _dated_column_label(header: str, hint: str, end: str, identities: Mapping[str, dict]) -> str:
    # Explicit instant wording belongs to this column, even beside an annual
    # heading. Apply the same basis handling to printed ISO and long dates.
    basis = _column_basis(header, hint)
    if re.search(r"\bas (?:of|at)\b", basis, re.I):
        return f"As of {end}"
    span_match = re.search(r"\b(three|six|nine|twelve)\s+months\s+ended\b", basis, re.I)
    span = span_match[1].lower() if span_match else None
    if span == "three":
        return fiscal_identity.label("quarter", end, identities)
    if span == "twelve":
        return fiscal_identity.label("annual", end, identities)
    if span:
        quarter = fiscal_identity.label("quarter", end, identities)
        return (f"{span} months to {quarter}" if quarter.startswith("Q") and not quarter.startswith("Quarter")
                else f"{span} months ended {end}")
    if re.search(r"\byears? ended\b", basis, re.I):
        return fiscal_identity.label("annual", end, identities)
    return f"As of {end}"


def _column_period(header: str, hint: str, year_end_month: int | None,
                   fiscal_identities: Mapping[str, dict] | None) -> tuple[str | None, str | None]:
    if fiscal_identities is None:
        return _legacy_period_label_for(header, hint, year_end_month), None
    printed = _printed_period(header)
    if printed:
        # A printed fiscal name can locate the endpoint of a cumulative or
        # instant column; it does not erase that column's explicit duration.
        basis = _column_basis(header, hint)
        span = re.search(r"\b(three|six|nine|twelve)\s+months\s+ended\b", basis, re.I)
        period = printed
        if re.search(r"\bas (?:of|at)\b", basis, re.I):
            period = f"As of {printed}"
        elif span and not ((span[1].lower() == "three" and printed.startswith("Q"))
                          or (span[1].lower() == "twelve" and printed.startswith("FY"))):
            period = f"{span[1].lower()} months to {printed}"
        elif not span and re.search(r"\byears? ended\b", basis, re.I) and printed.startswith("Q"):
            period = f"twelve months to {printed}"
        return period, _identity_end(printed, fiscal_identities)
    # A dated column is independent of the containing filing's own report end.
    # Never attach the current quarter's identity to a comparative table cell.
    phrase = _PERIOD_PHRASE_RE.search(header) or _PERIOD_PHRASE_RE.search(hint or "")
    annual = _YEAR_ENDED_RE.search(header) or _YEAR_ENDED_RE.search(hint or "")
    source_date = re.compile(r"\b(" + "|".join(_MONTHS) + r")\s+(\d{1,2}),?\s+(20\d{2})\b", re.I)
    dates = source_date.findall(header)
    if not dates:
        dates = source_date.findall(hint or "")
    year_header = _YEAR_RE.fullmatch(header.strip())
    partial = phrase or annual
    if year_header and partial and not partial["year"]:
        dates = [(partial["month"], partial["day"], header.strip())]
    elif year_header:
        # A bare comparative year cannot inherit the full date of another
        # column from surrounding text without a shared printed month/day.
        return header.strip(), None
    if len({tuple(value.lower() for value in candidate) for candidate in dates}) == 1:
        month, day, year = dates[0]
        try:
            end = date(int(year), _MONTHS[month.lower()], int(day)).isoformat()
        except (KeyError, ValueError):
            return header or None, None
        return _dated_column_label(header, hint, end, fiscal_identities), end
    # Explicit ISO dates remain dates; bare years never acquire an invented FY.
    try:
        end = date.fromisoformat(header.strip()).isoformat()
        if end == header.strip():
            return _dated_column_label(header, hint, end, fiscal_identities), end
    except ValueError:
        pass
    if year_header:
        return header.strip(), None
    if _YEAR_RE.fullmatch((hint or "").strip()):
        return hint.strip(), None
    return None, None


def _period_label_for(header: str, hint: str, year_end_month: int | None,
                      fiscal_identities: Mapping[str, dict] | None = None) -> str | None:
    return _column_period(header, hint, year_end_month, fiscal_identities)[0]


def _label_is_words(label: str) -> bool:
    """A row label is words: it has a lowercase letter and, footnote marks
    aside, no figure ("Interest expense 33 29 28" is a row read at the wrong
    width; "TTM (GAAP)" is a fragment)."""
    bare = re.sub(r"\(\d\)", "", label)
    if not re.search(r"[a-z]", bare):
        return False
    return not re.search(r"\d[\d,]*(?:\.\d+)?%?(?:\s|$)|\d\d", bare)


def _unspace(text: str) -> str:
    """"F I N A N C I A L S U M M A R Y" from a PDF becomes a title again."""
    return re.sub(r"\b(?:[A-Za-z]\s){2,}[A-Za-z]\b", lambda m: m.group(0).replace(" ", ""), text)


def _period_from_flat(token: str, year_end_month: int | None,
                      fiscal_identities: Mapping[str, dict] | None = None) -> str | None:
    match = (re.fullmatch(r"Q([1-4])[- ]?(20\d{2})", token.strip(), re.IGNORECASE)
             or re.fullmatch(r"([1-4])Q[- ]?(20\d{2})", token.strip(), re.IGNORECASE))
    if match:
        return f"Q{match.group(1)} {match.group(2)}"
    match = re.fullmatch(r"FY[- ]?(\d{2,4})", token.strip(), re.IGNORECASE)
    if match:
        year = int(match.group(1))
        return f"FY{year if year > 99 else 2000 + year}"
    if re.fullmatch(r"20\d{2}", token.strip()):
        return f"FY{token.strip()}" if fiscal_identities is None else token.strip()
    return None


def parse_flat_tables(text: str, block_n: int, year_end_month: int | None = None,
                      carry: Table | None = None, *,
                      fiscal_identities: Mapping[str, dict] | None = None) -> list[Table]:
    """Tables flattened to one line by a PDF conversion: a run of period
    labels is the header, and each row is a label followed by exactly as
    many tokens as there are columns. A passage with rows but no header
    continues the previous passage's table when that table is given."""
    flat = _unspace(" ".join((text or "").split()))
    header = _FLAT_HEADER_RE.search(flat)
    continuation = False
    if header:
        columns = header.group(1).split()
        body = flat[header.end():]
        context = _unspace(flat[:header.start()])[-120:].strip()
        scale_word, scale = _scale_in(flat[:header.start()]) or _scale_in(flat) or ("units", 1.0)
        if fiscal_identities is None:
            periods = [_period_from_flat(c, year_end_month) for c in columns]
            ends = [None] * len(periods)
        else:
            labelled = [_column_period(c, context, year_end_month, fiscal_identities) for c in columns]
            periods, ends = [pair[0] for pair in labelled], [pair[1] for pair in labelled]
    elif carry is not None and carry.columns:
        columns, body, context = list(carry.columns), flat, carry.context
        scale_word, scale = carry.scale_word, carry.scale
        periods = list(carry.column_periods)
        ends = list(carry.column_ends)
        continuation = True
    else:
        return []
    width = len(columns)
    row_re = re.compile(r"(?P<label>[A-Za-z][A-Za-z0-9 ,()&'/.%:-]*?)\s+(?P<nums>(?:" + _FLAT_TOKEN + r"\s+){"
                        + str(width - 1) + r"}" + _FLAT_TOKEN + r")(?=\s+[A-Za-z(]|\s*$)")
    rows: list[dict] = []
    for match in row_re.finditer(body):
        label = match.group("label").strip(" .:")
        tokens = match.group("nums").split()
        cells: list[str] = []
        for token in tokens:          # "-41 bp" split in two; re-join a trailing bp
            if token == "bp" and cells:
                cells[-1] += " bp"
            else:
                cells.append(token)
        if len(cells) != width or len(label) < 3 or label.lower().startswith(("q1", "q2", "q3", "q4")):
            continue
        if not _label_is_words(label):
            continue                  # a label that swallowed figures belongs to a table of another width
        values = [parse_number(c) if not c.endswith("bp") else None for c in cells]
        if all(v is None for v in values):
            continue
        rows.append({"label": label, "cells": cells, "values": values, "block_n": block_n})
    if continuation and rows and flat[:1].islower():
        rows = rows[1:]               # the first row's label was cut by the passage boundary
    if len(rows) < (1 if continuation else 2):
        return []
    return [Table(block_n, scale_word, scale, columns, periods, rows, context, continuation=continuation,
                  column_ends=ends, fiscal_identities=fiscal_identities)]


def parse_tables(text: str, block_n: int, year_end_month: int | None = None,
                 carry: Table | None = None, *,
                 fiscal_identities: Mapping[str, dict] | None = None) -> list[Table]:
    if "|" not in (text or ""):
        return parse_flat_tables(text, block_n, year_end_month, carry, fiscal_identities=fiscal_identities)
    lines = [line.rstrip() for line in (text or "").split("\n")]
    tables: list[Table] = []
    i = 0
    scale_word, scale = "units", 1.0
    hint = ""
    while i < len(lines):
        line = lines[i]
        found = _scale_in(line)
        if found:
            scale_word, scale = found
        if (_PERIOD_PHRASE_RE.search(line) or _YEAR_ENDED_RE.search(line)
                or re.search(r"\b(?:three|six|nine|twelve)\s+months\s+ended\b|\byears?\s+ended\b", line, re.I)):
            hint = line.strip()
        if "|" not in line:
            i += 1
            continue
        # a run of pipe lines (blank lines inside a table are tolerated once)
        run: list[str] = []
        j = i
        blanks = 0
        while j < len(lines):
            current = lines[j]
            if "|" in current:
                found_inside = _scale_in(current)
                if found_inside:
                    scale_word, scale = found_inside     # "(in millions) | 2023 | 2024 | 2025"
                run.append(current); blanks = 0
            elif not current.strip():
                blanks += 1
                if blanks > 2:
                    break
            elif run and len(current.strip()) <= 80 and not current.strip().endswith("."):
                # a group label such as "Intelligent Cloud" or "Net interest
                # revenues:" between row blocks
                run.append(f"## {current.strip().rstrip(':')}"); blanks = 0
            else:
                break
            j += 1
        i = j
        header_rows: list[list[str]] = []
        rows: list[dict] = []
        group = ""

        def finish_table() -> None:
            if not rows:
                return
            width = max(len(r["values"]) for r in rows)
            base = tables[-1] if tables and any(tables[-1].column_periods) else carry
            if not header_rows and base is not None and width == len(base.columns):
                # Rows with no header of their own after a table of the same
                # width continue that table, in this passage or the one before.
                body = list(rows)
                if body and body[0]["label"][:1].islower() and base is carry:
                    body = body[1:]              # a label cut by the passage boundary
                if not body:
                    return
                if base is carry:
                    tables.append(Table(block_n, base.scale_word if scale_word == "units" else scale_word,
                                        base.scale if scale_word == "units" else scale, list(base.columns),
                                        list(base.column_periods), body, base.context, continuation=True,
                                        column_ends=list(base.column_ends), fiscal_identities=fiscal_identities))
                else:
                    base.rows.extend(body)
                return
            columns, year_hint = _columns_from(header_rows, width)
            table_hint = hint if not year_hint else f"{hint} {year_hint}".strip()
            identities = [_column_period(col, table_hint, year_end_month, fiscal_identities) for col in columns]
            tables.append(Table(block_n, scale_word, scale, columns, [value[0] for value in identities], list(rows), table_hint,
                                column_ends=[value[1] for value in identities], fiscal_identities=fiscal_identities))

        for raw in run:
            if raw.startswith("## "):
                group = raw[3:]
                continue
            cells = _split(raw)
            if cells and cells[0].strip() and all(not c.strip() for c in cells[1:]) and (header_rows or rows or carry is not None):
                # "Net interest revenues: | | |" is a group label between row
                # blocks, not a header: the rows below it belong to it.
                group = cells[0].strip().rstrip(":")
                continue
            if _is_header(cells):
                if rows:
                    # A segment note repeats its header for each year's block:
                    # a header after data rows starts the next table.
                    finish_table()
                    header_rows, rows, group = [], [], ""
                header_rows.append(cells)
                continue
            values = [parse_number(c) for c in cells[1:]]
            if not cells[0] or all(v is None for v in values):
                continue
            label = f"{group}: {cells[0]}" if group else cells[0]
            rows.append({"label": label, "cells": cells[1:], "values": values, "block_n": block_n})
            if cells[0].strip().lower().startswith("total"):
                group = ""            # "Total transaction-based revenues" closes its group
        finish_table()
    return tables


def _columns_from(header_rows: list[list[str]], width: int) -> tuple[list[str], str]:
    """Column names from the header rows above the data. A row of years
    under a row of period phrases (\"Three Months Ended March 31,\") is
    merged phrase by phrase; a row of one repeated year names the period of
    every column and is returned as the hint; a row of names (segments) is
    the columns."""
    year_hint = ""
    names: list[str] = []
    phrases: list[str] = []
    years: list[str] = []
    for cells in header_rows:
        body = cells[1:] if len(cells) - 1 >= width else cells
        body = [c for c in body if c is not None]
        if len([c for c in body if c.strip()]) > width:
            # "2025 | 2025 | 2025 | Change | Change | Change | 2024 ..." is a
            # header whose cells were expanded across their column spans
            collapsed = [c for k, c in enumerate(body) if k == 0 or c.strip() != body[k - 1].strip()]
            if len([c for c in collapsed if c.strip()]) == width:
                body = collapsed
        if body and all(_YEAR_RE.match(c.strip() or "") for c in body if c.strip()):
            distinct = list(dict.fromkeys(c.strip() for c in body if c.strip()))
            if len(distinct) == 1 and width > 1:
                year_hint = distinct[0]
            else:
                years = [c.strip() for c in body if c.strip()]
        elif any(_PERIOD_PHRASE_RE.search(c) or _YEAR_ENDED_RE.search(c) for c in body):
            phrases = list(dict.fromkeys(c.strip() for c in body if (_PERIOD_PHRASE_RE.search(c) or _YEAR_ENDED_RE.search(c))))
        elif len([c for c in body if c.strip()]) >= min(width, 2):
            names = [c.strip() for c in body][:width]
    columns: list[str]
    if years and len(years) >= width:
        years = years[:width]
        if phrases:
            per_phrase = max(1, width // len(phrases))
            columns = [f"{phrases[min(k // per_phrase, len(phrases) - 1)]} {years[k]}" for k in range(width)]
        else:
            columns = years
    elif names and len(names) >= width:
        columns = names[:width]
    elif len(phrases) >= width:
        # Complete dated headers need no separate row of years to preserve them.
        columns = phrases[:width]
    elif names:
        columns = names + [f"column {k + 1}" for k in range(len(names), width)]
    else:
        columns = [f"column {k + 1}" for k in range(width)]
    return columns, year_hint


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")[:60]


def facts_from(table: Table, block: dict, company: dict, start: int) -> list[dict]:
    """One statement-shaped fact per numeric cell, verbatim text kept."""
    out: list[dict] = []
    counter = start
    seen_cells: set[tuple[str, str]] = set()
    for row in table.rows:
        for index, (column, period, cell, value) in enumerate(zip(table.columns, table.column_periods, row["cells"], row["values"])):
            if value is None:
                continue
            if period is None and column.strip().lower() in ("yoy", "qoq", "ttm", "change", "% change"):
                continue     # a change column is not a period; the growth facts cover it
            if (row["label"], column) in seen_cells:
                continue     # the same row twice: the prompt's marker and the fact must agree
            seen_cells.add((row["label"], column))
            is_percent = "%" in (cell or "")
            unit = "ratio" if is_percent else "USD"
            scaled = value / 100 if is_percent else value * table.scale
            label = row["label"]
            period_label = period or column
            out.append({
                "evidence_id": f"F{counter}", "metric": _slug(f"{label} {column}"), "label": label,
                "value": scaled, "unit": unit, "period_label": period_label, "column": column,
                "aliases": [label, label.casefold(), f"{label} in {column}", column, f"{column} {label}".casefold(),
                            label.split(":")[-1].strip().casefold()],
                "source_quote": cell, "block_n": row.get("block_n") or block.get("n"), "table_key": table.key,
                "accession": block.get("accession"),
                "form": block.get("form"), "cik": block.get("cik") or company.get("cik"),
                "ticker": company.get("ticker"), "company": company.get("company"),
                "end": ((table.column_ends[index] or "") if index < len(table.column_ends) and table.fiscal_identities is not None
                        else "" if table.fiscal_identities is not None else block.get("period_end") or ""),
                "start": "", "filed": block.get("filing_date") or "",
                "frame": None, "extracted": True, "derived": False, "tier": 1,
                "primary_doc": None, "url": block.get("url") or block.get("source_url"),
                "statement": "table", "scale": table.scale_word,
            })
            if table.fiscal_identities is not None:
                out[-1]["fiscal_identities"] = table.fiscal_identities
            if (_printed_period(column) and _column_period(column, table.context, None,
                    table.fiscal_identities)[0] == period_label):
                out[-1]["period_basis"] = "printed_header"
            counter += 1
    return out


# ------------------------------------------------------------ findings --

def _money(value: float) -> str:
    """"negative $221.0 billion": the sign as a word the verifier reads."""
    from fa.findings import money
    return f"negative {money(abs(value))}" if value < 0 else money(value)


def derived_from(table: Table, facts: list[dict], start: int) -> list[dict]:
    """Shares of the total column or row, and growth between two period
    columns, as recomputable derived facts over the extracted cells."""
    from fa.analytics import OPS  # noqa: F401  (the ops used here exist there)
    out: list[dict] = []
    counter = start
    by_cell = {(f["label"], f["column"]): f for f in facts if f.get("table_key", "") == table.key}
    total_column = next((c for c in table.columns if c.strip().casefold() == "total"), None)
    total_row = next((r["label"] for r in table.rows if r["label"].split(":")[-1].strip().casefold() in _TOTAL_LABELS), None)
    for row in table.rows:
        # share of the total row (a table whose rows are the segments)
        if total_row and row["label"] != total_row:
            for column, period in zip(table.columns, table.column_periods):
                part, total = by_cell.get((row["label"], column)), by_cell.get((total_row, column))
                if not period or not part or not total or part["unit"] != "USD" or total["unit"] != "USD" or not total["value"]:
                    continue
                out.append({"evidence_id": f"D{counter}", "key": f"{_slug(row['label'])}_share_of_total_{_slug(column)}",
                            "label": f"{row['label']} share of {total_row.lower()}, {period}", "kind": "share",
                            "value": part["value"] / total["value"], "unit": "ratio",
                            "formula": f"{row['label']} {period} ÷ {total_row} {period}", "op": "ratio",
                            "inputs": [part["evidence_id"], total["evidence_id"]],
                            "period_key": period, "end": part.get("end") or "", "start": None,
                            "period_label": period, "line": None, "note": None,
                            "aliases": [f"{row['label']} share", f"share of {total_row.lower()}", row["label"], "share of the total",
                                        "of total", "of the total", f"{row['label']}'s share", "of net sales", "of revenue"],
                            "params": {}, "derived": True, "display": "percent"})
                counter += 1
        # share of the total column (segment tables)
        if total_column and (row["label"], total_column) in by_cell:
            total = by_cell[(row["label"], total_column)]
            if total["value"]:
                for column in table.columns:
                    if column == total_column or (row["label"], column) not in by_cell:
                        continue
                    part = by_cell[(row["label"], column)]
                    out.append({"evidence_id": f"D{counter}", "key": f"{_slug(row['label'])}_share_{_slug(column)}",
                                "label": f"{column} share of {row['label'].lower()}", "kind": "share",
                                "value": part["value"] / total["value"], "unit": "ratio",
                                "formula": f"{row['label']} for {column} ÷ {row['label']} total", "op": "ratio",
                                "inputs": [part["evidence_id"], total["evidence_id"]],
                                "period_key": part["period_label"], "end": part.get("end") or "", "start": None,
                                "period_label": part["period_label"], "line": None, "note": None,
                                "aliases": [f"{column} share", f"share of {row['label'].lower()}", column, "share of the total",
                                            "of total", "of the total", f"{column}'s share"],
                                "params": {}, "derived": True, "display": "percent"})
                    counter += 1
        # growth of the latest period against a year earlier, else the
        # period before it, whatever order the columns come in
        periods = _comparable_columns(table) if table.fiscal_identities is not None else [
            (c, p) for c, p in zip(table.columns, table.column_periods) if p]
        if len(periods) >= 2 and not total_column:
            from fa.analytics import parse_label, year_ago_label
            ordered = periods if table.fiscal_identities is not None else sorted(
                periods, key=lambda cp: (parse_label(cp[1]) or (0, 0))[0] * 10 + ((parse_label(cp[1]) or (0, None))[1] or 0))
            later_col, later_p = ordered[-1]
            base = year_ago_label(later_p)
            earlier_col, earlier_p = next(((c, p) for c, p in ordered if p == base), ordered[-2])
            later, earlier = by_cell.get((row["label"], later_col)), by_cell.get((row["label"], earlier_col))
            if later and earlier and earlier["value"]:
                out.append({"evidence_id": f"D{counter}", "key": f"{_slug(row['label'])}_growth",
                            "label": f"{row['label']} growth, {earlier_p} to {later_p}", "kind": "growth",
                            "value": (later["value"] - earlier["value"]) / abs(earlier["value"]), "unit": "ratio",
                            "formula": f"({row['label']} {later_p} − {row['label']} {earlier_p}) ÷ |{row['label']} {earlier_p}|",
                            "op": "growth", "inputs": [later["evidence_id"], earlier["evidence_id"]],
                            "period_key": later_p, "end": later.get("end") or "", "start": None,
                            "period_label": later_p, "line": None, "note": None,
                            "aliases": [row["label"], row["label"].casefold(), row["label"].split(":")[-1].strip().casefold(),
                                        "grew", "rose", "fell", "growth"],
                            "params": {}, "derived": True, "display": "percent"})
                counter += 1
    gap = _adjusted_gap(table, by_cell, counter)
    if gap:
        out.append(gap)
    _inherit_table_periods(out, facts)
    return out


def _printed_duration_basis(label: str) -> str | None:
    if _printed_period(label):
        return "quarter" if label.startswith("Q") else "annual"
    match = re.fullmatch(r"(three|six|nine|twelve) months to (.+)", label)
    if match and _printed_period(match[2]):
        return match[1] + " months"
    if label.startswith("As of ") and _printed_period(label[6:]):
        return "instant"
    return None


def _inherit_table_periods(calculations: list[dict], sources: list[dict]) -> None:
    """Carry source period proof through supported exact table calculations."""
    known = {source["evidence_id"]: source for source in sources}
    for calculation in calculations:
        inputs = [known[identifier] for identifier in calculation["inputs"] if identifier in known]
        if not inputs or len(inputs) != len(calculation["inputs"]):
            continue
        # Live derived values must retain date-to-fiscal guards even when
        # their labels came from dates rather than explicit printed Q/FY text.
        if all("fiscal_identities" in source for source in inputs):
            maps = [source["fiscal_identities"] for source in inputs]
            calculation["fiscal_identities"] = maps[0] if all(value == maps[0] for value in maps) else {}
        period = calculation["period_label"]
        basis = _printed_duration_basis(period)
        if (basis and period in {source["period_label"] for source in inputs}
                and all(source.get("period_basis") == "printed_header"
                        and _printed_duration_basis(source["period_label"]) == basis for source in inputs)):
            calculation.update(period_basis="printed_header", extracted=True)


_TOTAL_LABELS = ("total", "total net sales", "total revenue", "total revenues", "total net revenue", "total net revenues")
_ADJUSTED_RE = re.compile(r"\badjusted\b|\bnon-gaap\b", re.IGNORECASE)
_GAAP_INCOME_RE = re.compile(r"\bnet (?:income|loss|earnings)\b", re.IGNORECASE)
_PER_SHARE_RE = re.compile(r"\bmargin\b|\bper share\b|\beps\b|\bdiluted\b|\bbasic\b|\bshares?\b", re.IGNORECASE)
_ADJUSTED_PREFERENCE = (re.compile(r"\bebitda\b", re.IGNORECASE), re.compile(r"operating income|income from operations", re.IGNORECASE))
MAX_TABLE_FINDINGS = 5
_KEY_ROW_RE = re.compile(r"net sales|revenue|operating income|income from operations|operating profit", re.IGNORECASE)


def _comparable_columns(table: Table) -> list[tuple[str, str]]:
    """Order one printed duration basis without treating unknown labels as FYs.

    A table can place quarter and nine-month values beside the same end date.
    The old fiscal-label sorter cannot order date fallbacks and may reverse a
    newest-first table or compare those different durations. Retain one basis,
    preferring the first printed group, and require unique ordered identities.
    """
    from fa.analytics import parse_label
    groups: dict[tuple[str, str], list[tuple[tuple, str, str]]] = {}
    for index, (column, label) in enumerate(zip(table.columns, table.column_periods)):
        if not label:
            continue
        parsed = parse_label(label)
        basis = ("quarter" if parsed and parsed[1] else "annual") if parsed else (
            "quarter" if label.startswith("Quarter ended ") else "annual" if label.startswith("Year ended ") else
            label.split(" months ", 1)[0] + " months" if " months " in label else "instant")
        end = table.column_ends[index] if index < len(table.column_ends) else None
        if end:
            ordering, key = "date", (date.fromisoformat(end).toordinal(),)
        elif parsed:
            ordering, key = "fiscal", (parsed[0], parsed[1] or 4)
        elif _YEAR_RE.fullmatch(label):
            ordering, key, basis = "printed year", (int(label),), "printed year"
        else:
            continue
        groups.setdefault((basis, ordering), []).append((key, column, label))
    if not groups:
        return []
    values = next(iter(groups.values()))
    if len({key for key, _, _ in values}) != len(values):
        return []
    return [(column, label) for _, column, label in sorted(values)]


def _latest_column(table: Table) -> tuple[str, str]:
    """The column of the latest period, else the first column."""
    from fa.analytics import parse_label
    periods = [(c, p) for c, p in zip(table.columns, table.column_periods) if p]
    if not periods:
        return table.columns[0], table.columns[0]
    if table.fiscal_identities is not None:
        ordered = _comparable_columns(table)
        return ordered[-1] if ordered else periods[0]
    return max(periods, key=lambda cp: (parse_label(cp[1]) or (0, 0))[0] * 10 + ((parse_label(cp[1]) or (0, None))[1] or 0))


def _adjusted_row(table: Table, by_cell: dict, column: str) -> dict | None:
    """The adjusted measure the table reconciles: adjusted EBITDA first,
    then adjusted operating income, then any other non-GAAP money line."""
    candidates = [row for row in table.rows
                  if (cell := by_cell.get((row["label"], column))) and cell["unit"] == "USD"
                  and _ADJUSTED_RE.search(row["label"]) and not _PER_SHARE_RE.search(row["label"])]
    for preference in _ADJUSTED_PREFERENCE:
        for row in candidates:
            if preference.search(row["label"]):
                return row
    return candidates[0] if candidates else None


def _gaap_income_row(table: Table, by_cell: dict, column: str) -> dict | None:
    for row in table.rows:
        cell = by_cell.get((row["label"], column))
        if (cell and cell["unit"] == "USD" and _GAAP_INCOME_RE.search(row["label"])
                and not _ADJUSTED_RE.search(row["label"]) and not _PER_SHARE_RE.search(row["label"])):
            return row
    return None


def _adjusted_gap(table: Table, by_cell: dict, counter: int) -> dict | None:
    """Adjusted EBITDA less GAAP net income for the latest period: the sum
    of the add-backs a non-GAAP reconciliation itemizes."""
    column, period = _latest_column(table)
    adjusted, gaap = _adjusted_row(table, by_cell, column), _gaap_income_row(table, by_cell, column)
    if not adjusted or not gaap:
        return None
    a, g = by_cell[(adjusted["label"], column)], by_cell[(gaap["label"], column)]
    return {"evidence_id": f"D{counter}", "key": f"{_slug(adjusted['label'])}_gap_to_{_slug(gaap['label'])}",
            "label": f"{adjusted['label']} less {gaap['label']}, {period}", "kind": "gap",
            "value": a["value"] - g["value"], "unit": "USD",
            "formula": f"{adjusted['label']} {period} − {gaap['label']} {period}", "op": "signed_diff",
            "inputs": [a["evidence_id"], g["evidence_id"]],
            "period_key": period, "end": a.get("end") or "", "start": None, "period_label": period,
            "line": None, "note": None,
            "aliases": ["gap", "the gap", "difference", "the difference", "add-backs", "adjustments",
                        f"{adjusted['label']} less {gaap['label']}".casefold()],
            "params": {"sign": 1}, "derived": True, "display": "money"}


def _bare(label: str) -> str:
    """The row's own words without the group it sits under."""
    return label.split(": ")[-1].strip()


def _value_text(fact: dict) -> str:
    from fa.findings import pct
    return pct(fact["value"]) if fact.get("unit") == "ratio" else _money(fact["value"])


def _growth_clause(growth: dict | None) -> tuple[str, list[str]]:
    from fa.findings import pct
    if not growth:
        return "", []
    earlier = growth["label"].split(", ")[-1].split(" to ")[0]
    word = "up" if growth["value"] >= 0 else "down"
    return f", {word} {pct(abs(growth['value']))} from {earlier} [{growth['evidence_id']}]", [growth["evidence_id"]]


def _finding(key: str, title: str, sentences: list[str], evidence: list[str], period_label: str) -> dict:
    return {"key": key, "family": "table", "title": title, "claim": " ".join(sentences), "evidence": evidence,
            "salience": 1.0, "magnitude": 1.0,
            "topics": ("segment", "reconciliation", "adjusted", "non-gaap", "net sales", "operating income"),
            "ask": "the filing's own description of what drives the differences between these rows",
            "period_label": period_label, "history": [],
            "reading": ("Figures read from the filing's own table, verbatim; totals, shares, and growth are "
                        "computed from those cells. Rows the table does not carry cannot be inferred.")}


def table_findings(table: Table, facts: list[dict], derived: list[dict], kind: str = "") -> list[dict]:
    """The table's story in at most three findings of two-figure sentences:
    the largest lines in the latest period and how they moved, the fastest
    and slowest movers, the total, or the segments' shares when the segments
    are the columns; for a non-GAAP table, the adjusted figure against its
    GAAP counterpart and the gap between them."""
    from fa.findings import pct
    by_cell = {(f["label"], f["column"]): f for f in facts if f.get("table_key", "") == table.key}
    total_column = next((c for c in table.columns if c.strip().casefold() == "total"), None)
    total_row = next((r["label"] for r in table.rows if r["label"].split(":")[-1].strip().casefold() in _TOTAL_LABELS), None)
    latest_col, latest_period = _latest_column(table)
    out: list[dict] = []
    if total_column:
        shares = [d for d in derived if d["kind"] == "share"]
        preferred = sorted(table.rows, key=lambda r: (0 if _KEY_ROW_RE.search(r["label"]) else 1,
                                                       0 if (by_cell.get((r["label"], total_column)) or {}).get("value", 0) > 0 else 1))
        for row in preferred:
            if len(out) >= 2:
                break
            total = by_cell.get((row["label"], total_column))
            row_shares = sorted([d for d in shares if d["label"].endswith(row["label"].lower())],
                                key=lambda d: d["value"], reverse=True)
            if not total or total["unit"] != "USD" or not row_shares:
                continue
            sentences = [f"{row['label']} across the segments came to {_money(total['value'])} in "
                         f"{total['period_label']} [{total['evidence_id']}]."]
            evidence = [total["evidence_id"]]
            lead_cell = by_cell.get((row["label"], row_shares[0]["label"].split(" share of ")[0]))
            if lead_cell:
                sentences.append(f"The largest piece was {lead_cell['column']}, {_money(lead_cell['value'])} "
                                 f"[{lead_cell['evidence_id']}] or {pct(row_shares[0]['value'])} of the total [{row_shares[0]['evidence_id']}].")
                evidence += [lead_cell["evidence_id"], row_shares[0]["evidence_id"]]
            if len(row_shares) > 1:
                second = row_shares[1]
                sentences.append(f"{second['label'].split(' share of ')[0]} followed at {pct(second['value'])} of the total [{second['evidence_id']}].")
                evidence.append(second["evidence_id"])
            out.append(_finding(f"table_{table.block_n}_{_slug(row['label'])}", f"{row['label']} by segment",
                                sentences, evidence, total["period_label"]))
        return out
    growth = {d["label"].split(" growth, ")[0]: d for d in derived if d["kind"] == "growth"}
    shares = {_bare(d["label"].split(" share of ")[0]): d for d in derived
              if d["kind"] == "share" and d["period_label"] == latest_period}
    money_rows = [r for r in table.rows if r["label"] != total_row
                  and (r["label"], latest_col) in by_cell and by_cell[(r["label"], latest_col)]["unit"] == "USD"]
    ranked = sorted(money_rows, key=lambda r: by_cell[(r["label"], latest_col)]["value"], reverse=True)

    def describe(row: dict) -> tuple[str, list[str]]:
        cell = by_cell[(row["label"], latest_col)]
        clause, ids = _growth_clause(growth.get(row["label"]))
        return f"{_bare(row['label'])} was {_value_text(cell)} in {cell['period_label']} [{cell['evidence_id']}]{clause}.", [cell["evidence_id"]] + ids

    reconciles = kind == "non_gaap" or bool(_adjusted_row(table, by_cell, latest_col))
    if reconciles:
        adjusted, gaap = _adjusted_row(table, by_cell, latest_col), _gaap_income_row(table, by_cell, latest_col)
        if adjusted and gaap:
            a, g = by_cell[(adjusted["label"], latest_col)], by_cell[(gaap["label"], latest_col)]
            sentences = [f"{adjusted['label']} was {_money(a['value'])} in {a['period_label']} [{a['evidence_id']}], "
                         f"against {gaap['label']} of {_money(g['value'])} [{g['evidence_id']}]."]
            evidence = [a["evidence_id"], g["evidence_id"]]
            gap = next((d for d in derived if d["kind"] == "gap" and d["inputs"] == [a["evidence_id"], g["evidence_id"]]), None)
            if gap:
                sentences.append(f"The gap between the two, {_money(gap['value'])} in {gap['period_label']} [{gap['evidence_id']}], "
                                 f"is the sum of the items the reconciliation adds back or removes.")
                evidence.append(gap["evidence_id"])
            clause, ids = _growth_clause(growth.get(adjusted["label"]))
            if clause:
                sentences.append(f"{adjusted['label']} moved{clause}.")
                evidence += ids
            out.append(_finding(f"table_{table.block_n}_adjusted", "Adjusted against GAAP", sentences, evidence, a["period_label"]))
            labels = [r["label"] for r in table.rows]
            first, last = sorted((labels.index(gaap["label"]), labels.index(adjusted["label"])))
            items = [r for r in table.rows[first + 1:last]
                     if r["label"] in {m["label"] for m in money_rows} and not _ADJUSTED_RE.search(r["label"])]
            items.sort(key=lambda r: abs(by_cell[(r["label"], latest_col)]["value"]), reverse=True)
            if items:
                cells = [by_cell[(r["label"], latest_col)] for r in items[:2]]
                text = f"The largest reconciling items in {cells[0]['period_label']} were {items[0]['label']} at {_money(cells[0]['value'])} [{cells[0]['evidence_id']}]"
                if len(cells) > 1:
                    text += f" and {items[1]['label']} at {_money(cells[1]['value'])} [{cells[1]['evidence_id']}]"
                out.append(_finding(f"table_{table.block_n}_items", "The reconciling items", [text + "."],
                                    [c["evidence_id"] for c in cells], cells[0]["period_label"]))
            return out[:3]
    if ranked:
        top = ranked[:2]
        sentences, evidence = [], []
        for row in top:
            sentence, ids = describe(row)
            sentences.append(sentence); evidence += ids
        share = shares.get(_bare(top[0]["label"]))
        if share:
            denominator = share["label"].split(" share of ")[-1].split(",")[0]
            sentences.append(f"That made {_bare(top[0]['label'])} {pct(share['value'])} of {denominator} in {latest_period} [{share['evidence_id']}].")
            evidence.append(share["evidence_id"])
        out.append(_finding(f"table_{table.block_n}_largest", "The largest lines", sentences, evidence, latest_period))
        movers = [r for r in money_rows if r["label"] in growth and r not in top]
        if len(movers) >= 1:
            fastest = max(movers, key=lambda r: growth[r["label"]]["value"])
            slowest = min(movers, key=lambda r: growth[r["label"]]["value"])
            sentences, evidence = [], []
            clause, ids = _growth_clause(growth[fastest["label"]])
            sentences.append(f"Among the other lines, {_bare(fastest['label'])} moved most{clause}."); evidence += ids
            if slowest is not fastest:
                clause, ids = _growth_clause(growth[slowest["label"]])
                sentences.append(f"{_bare(slowest['label'])} moved least{clause}."); evidence += ids
            out.append(_finding(f"table_{table.block_n}_movers", "The movers", sentences, evidence, latest_period))
    if total_row and (total_row, latest_col) in by_cell:
        cell = by_cell[(total_row, latest_col)]
        clause, ids = _growth_clause(growth.get(total_row))
        out.append(_finding(f"table_{table.block_n}_total", "The total",
                            [f"{total_row} came to {_money(cell['value'])} in {cell['period_label']} [{cell['evidence_id']}]{clause}."],
                            [cell["evidence_id"]] + ids, cell["period_label"]))
    return out[:3]


_FILING_TOTAL_RE = re.compile(r"^total (?:net )?(?:revenues?|sales)$", re.IGNORECASE)


def _shares_of_filing_total(kept: list[tuple[Table, list[dict], list[dict]]], facts_all: list[dict],
                            start: int) -> list[dict]:
    """A revenue note lists each revenue line's total in its own block and
    the filing-wide total once: each line's share of that total, per period,
    is a recomputable ratio whose inputs may sit in different tables."""
    totals: dict[str, dict] = {}
    for fact in facts_all:
        if _FILING_TOTAL_RE.match(_bare(fact["label"])) and fact["unit"] == "USD" and fact["value"]:
            totals.setdefault(fact["period_label"], fact)
    if not totals:
        return []
    out: list[dict] = []
    counter = start
    seen: set[tuple[str, str]] = set()
    for table, facts, derived in kept:
        for fact in facts:
            label = _bare(fact["label"])
            if (fact["unit"] != "USD" or not label.lower().startswith("total ") or _FILING_TOTAL_RE.match(label)
                    or fact["period_label"] not in totals or (label, fact["period_label"]) in seen):
                continue
            total = totals[fact["period_label"]]
            if total["evidence_id"] == fact["evidence_id"]:
                continue
            seen.add((label, fact["period_label"]))
            out.append({"evidence_id": f"D{counter}", "key": f"{_slug(label)}_share_of_{_slug(total['label'])}_{_slug(fact['period_label'])}",
                        "label": f"{label} share of {total['label'].lower()}, {fact['period_label']}", "kind": "share",
                        "value": fact["value"] / total["value"], "unit": "ratio",
                        "formula": f"{label} {fact['period_label']} ÷ {total['label']} {fact['period_label']}", "op": "ratio",
                        "inputs": [fact["evidence_id"], total["evidence_id"]],
                        "period_key": fact["period_label"], "end": fact.get("end") or "", "start": None,
                        "period_label": fact["period_label"], "line": None, "note": None,
                        "aliases": [f"{label} share", f"share of {total['label'].lower()}", label, "share of the total",
                                    "of total", "of the total", f"{label}'s share", "of net revenues", "of revenue", "of total revenue"],
                        "params": {}, "derived": True, "display": "percent"})
            counter += 1
    return out


def _distinct_findings(findings: list[dict]) -> list[dict]:
    """Two tables that carry the same figure tell it once: a finding whose
    first figure an earlier finding already carried is dropped."""
    seen: set[str] = set()
    kept: list[dict] = []
    for finding in findings:
        first = re.search(r"(?:negative )?\$[\d.,]+ (?:billion|million|thousand)|\$[\d.,]+|\d+(?:\.\d+)?%", finding["claim"])
        token = first.group(0) if first else finding["key"]
        if token in seen:
            continue
        seen.add(token)
        kept.append(finding)
    return kept


def extract(blocks: list[dict], company: dict, year_end_month: int | None, kind: str, *,
            fiscal_identities: Mapping[str, dict] | None = None) -> dict | None:
    """Every table in the retrieved passages as facts, derived facts, and
    findings, or None when the passages carry no usable table. Passages are
    read in filing order so a table cut by a passage boundary is rejoined,
    and a table whose passage lost its "(in millions)" line takes the scale
    its filing's other tables state."""
    ordered = sorted(blocks, key=lambda b: (str(b.get("accession") or ""), float(b.get("ordinal") or b.get("n") or 0)))
    parsed: list[Table] = []
    carry: Table | None = None
    for block in ordered:
        for table in parse_tables(str(block.get("text") or ""), int(block.get("n") or 0), year_end_month, carry,
                                  fiscal_identities=block.get("fiscal_identities", fiscal_identities)):
            table.accession = str(block.get("accession") or "")
            if table.continuation:
                if parsed and parsed[-1].accession == table.accession and parsed[-1].columns == table.columns:
                    seen = {(r["label"], tuple(r["cells"])) for r in parsed[-1].rows}
                    parsed[-1].rows.extend(r for r in table.rows if (r["label"], tuple(r["cells"])) not in seen)
                continue
            table.block = block
            parsed.append(table)
            carry = table
    stated = {t.accession: (t.scale_word, t.scale) for t in parsed if t.scale_word != "units"}
    for table in parsed:
        if table.scale_word == "units" and table.accession in stated:
            values = [abs(v) for r in table.rows for v in r["values"] if v is not None]
            if values and max(values) >= 1000:
                table.scale_word, table.scale = stated[table.accession]
    facts_all: list[dict] = []
    derived_all: list[dict] = []
    findings_all: list[dict] = []
    tables_out: list[dict] = []
    kept: list[tuple[Table, list[dict], list[dict]]] = []
    fact_start = derived_start = 1
    for index, table in enumerate(parsed):
        if len(table.rows) < 2 or not any(table.column_periods):
            continue                      # a fragment with no period is not a table to read
        table.key = f"t{index}"
        facts = facts_from(table, table.block, company, fact_start)
        if len(facts) < 3:
            continue
        fact_start += len(facts)
        derived = derived_from(table, facts, derived_start)
        derived_start += len(derived)
        facts_all.extend(facts)
        derived_all.extend(derived)
        kept.append((table, facts, derived))
        tables_out.append(table.to_dict())
        if len(tables_out) >= 3:
            break
    across = _shares_of_filing_total(kept, facts_all, derived_start)
    _inherit_table_periods(across, facts_all)
    derived_all.extend(across)
    for table, facts, derived in kept:
        findings_all.extend(table_findings(table, facts, derived + across, kind))
    findings_all = _distinct_findings(findings_all)[:MAX_TABLE_FINDINGS]
    if not facts_all:
        return None
    heading, title, question = TABLE_KINDS.get(kind, TABLE_KINDS["segments"])
    sections = [{"heading": heading, "findings": [f["key"] for f in findings_all]}]
    return {"facts": facts_all, "derived": derived_all, "findings": findings_all, "tables": tables_out,
            "sections": sections, "headings": ["Headline", heading, "What the filing says", "Data notes"],
            "frame": {"key": "extracted_table", "title": title, "question": question,
                      "words": [250, 450], "flags": False,
                      "passage_notes": {"What the filing says": "From the CONTEXT passages only: how the filing describes "
                                        "the rows in the table; cite [n]."}},
            "note": ("Figures in this answer are read from the filing's own tables, verbatim; shares and growth are "
                     "computed from those cells.")}
