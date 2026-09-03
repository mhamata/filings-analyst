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

from fa import fiscal

_SCALE_RE = re.compile(r"\(\s*in\s+(millions|thousands|billions)\b[^)]*\)", re.IGNORECASE)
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
    rows: list[dict]                   # {"label": str, "cells": [str|None], "values": [float|None]}
    context: str = ""

    def to_dict(self) -> dict:
        return {"block": self.block_n, "scale": self.scale_word, "columns": self.columns,
                "column_periods": self.column_periods,
                "rows": [{"label": r["label"], "cells": r["cells"], "values": r["values"]} for r in self.rows]}


def table_kind(question: str) -> str | None:
    text = question or ""
    if NON_GAAP_RE.search(text):
        return "non_gaap"
    if SEGMENT_RE.search(text):
        return "segments"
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


def _period_label_for(header: str, hint: str, year_end_month: int | None) -> str | None:
    """A column's period as the filer labels it: "2025" under "years ended
    September 27" is FY2025; "2026" under "Three Months Ended March 31" is
    the quarter that ended then."""
    header = header or ""
    year_match = _YEAR_RE.match(header.strip())
    # The column's own words first ("Three Months Ended March 31, 2026"),
    # then the lines above the table.
    phrase = _PERIOD_PHRASE_RE.search(header) or _PERIOD_PHRASE_RE.search(hint or "")
    annual = _YEAR_ENDED_RE.search(header) or _YEAR_ENDED_RE.search(hint or "")
    year = int(year_match.group(0)) if year_match else None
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


def parse_tables(text: str, block_n: int, year_end_month: int | None = None) -> list[Table]:
    lines = [line.rstrip() for line in (text or "").split("\n")]
    tables: list[Table] = []
    i = 0
    scale_word, scale = "units", 1.0
    hint = ""
    while i < len(lines):
        line = lines[i]
        found = _SCALE_RE.search(line)
        if found:
            scale_word = found.group(1).lower()
            scale = SCALES[scale_word]
        if _PERIOD_PHRASE_RE.search(line) or _YEAR_ENDED_RE.search(line):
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
                run.append(current); blanks = 0
            elif not current.strip():
                blanks += 1
                if blanks > 2:
                    break
            elif run and len(current.strip()) <= 80 and not current.strip().endswith((".", ":")):
                # a group label such as "Intelligent Cloud" between row blocks
                run.append(f"## {current.strip()}"); blanks = 0
            else:
                break
            j += 1
        i = j
        header_rows: list[list[str]] = []
        rows: list[dict] = []
        group = ""
        for raw in run:
            if raw.startswith("## "):
                group = raw[3:]
                continue
            cells = _split(raw)
            if not rows and _is_header(cells):
                header_rows.append(cells)
                continue
            values = [parse_number(c) for c in cells[1:]]
            if not cells[0] or all(v is None for v in values):
                continue
            label = f"{group}: {cells[0]}" if group else cells[0]
            rows.append({"label": label, "cells": cells[1:], "values": values})
        if not rows:
            continue
        width = max(len(r["values"]) for r in rows)
        columns, year_hint = _columns_from(header_rows, width)
        table_hint = hint if not year_hint else f"{hint} {year_hint}".strip()
        periods = [_period_label_for(col, table_hint, year_end_month) for col in columns]
        tables.append(Table(block_n, scale_word, scale, columns, periods, rows, table_hint))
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
    for row in table.rows:
        for column, period, cell, value in zip(table.columns, table.column_periods, row["cells"], row["values"]):
            if value is None:
                continue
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
                "source_quote": cell, "block_n": block.get("n"), "accession": block.get("accession"),
                "form": block.get("form"), "cik": block.get("cik") or company.get("cik"),
                "ticker": company.get("ticker"), "company": company.get("company"),
                "end": block.get("period_end") or "", "start": "", "filed": block.get("filing_date") or "",
                "frame": None, "extracted": True, "derived": False, "tier": 1,
                "primary_doc": None, "url": block.get("url") or block.get("source_url"),
                "statement": "table", "scale": table.scale_word,
            })
            counter += 1
    return out
