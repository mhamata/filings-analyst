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

_SCALE_RE = re.compile(r"\(\s*\$?\s*in\s+(millions|thousands|billions)\b[^)]*\)", re.IGNORECASE)
_FLAT_HEADER_RE = re.compile(
    r"((?:(?:Q[1-4][- ]?20\d{2}|FY[- ]?\d{2,4}|20\d{2}|YoY|QoQ|TTM)\s+){2,}(?:Q[1-4][- ]?20\d{2}|FY[- ]?\d{2,4}|20\d{2}|YoY|QoQ|TTM))")
_FLAT_TOKEN = r"\(?-?\$?[\d,]+(?:\.\d+)?\)?%?(?:\s*bp)?"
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


def _unspace(text: str) -> str:
    """"F I N A N C I A L S U M M A R Y" from a PDF becomes a title again."""
    return re.sub(r"\b(?:[A-Za-z]\s){2,}[A-Za-z]\b", lambda m: m.group(0).replace(" ", ""), text)


def _period_from_flat(token: str, year_end_month: int | None) -> str | None:
    match = re.fullmatch(r"Q([1-4])[- ]?(20\d{2})", token.strip(), re.IGNORECASE)
    if match:
        return f"Q{match.group(1)} {match.group(2)}"
    match = re.fullmatch(r"FY[- ]?(\d{2,4})", token.strip(), re.IGNORECASE)
    if match:
        year = int(match.group(1))
        return f"FY{year if year > 99 else 2000 + year}"
    if re.fullmatch(r"20\d{2}", token.strip()):
        return f"FY{token.strip()}"
    return None


def parse_flat_tables(text: str, block_n: int, year_end_month: int | None = None) -> list[Table]:
    """Tables flattened to one line by a PDF conversion: a run of period
    labels is the header, and each row is a label followed by exactly as
    many numeric tokens as there are columns."""
    flat = _unspace(" ".join((text or "").split()))
    header = _FLAT_HEADER_RE.search(flat)
    if not header:
        return []
    columns = header.group(1).split()
    width = len(columns)
    scale_word, scale = "units", 1.0
    found = _SCALE_RE.search(flat[:header.start()] or "") or _SCALE_RE.search(flat)
    if found:
        scale_word = found.group(1).lower()
        scale = SCALES[scale_word]
    body = flat[header.end():]
    row_re = re.compile(r"(?P<label>[A-Za-z][A-Za-z0-9 ,()&'/.%-]*?)\s+(?P<nums>(?:" + _FLAT_TOKEN + r"\s+){"
                        + str(width - 1) + r"}" + _FLAT_TOKEN + r")(?=\s+[A-Za-z(]|\s*$)")
    rows: list[dict] = []
    for match in row_re.finditer(body):
        label = match.group("label").strip(" .")
        tokens = match.group("nums").split()
        # tokens such as "-41 bp" split in two; re-join a trailing bp
        cells: list[str] = []
        for token in tokens:
            if token == "bp" and cells:
                cells[-1] += " bp"
            else:
                cells.append(token)
        if len(cells) != width or len(label) < 3 or label.lower().startswith(("q1", "q2", "q3", "q4")):
            continue
        values = [parse_number(c) if not c.endswith("bp") else None for c in cells]
        if all(v is None for v in values):
            continue
        rows.append({"label": label, "cells": cells, "values": values})
    if len(rows) < 2:
        return []
    periods = [_period_from_flat(c, year_end_month) for c in columns]
    context = _unspace(flat[:header.start()])[-120:].strip()
    return [Table(block_n, scale_word, scale, columns, periods, rows, context)]


def parse_tables(text: str, block_n: int, year_end_month: int | None = None) -> list[Table]:
    if "|" not in (text or ""):
        return parse_flat_tables(text, block_n, year_end_month)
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
            if period is None and column.strip().lower() in ("yoy", "qoq", "ttm", "change", "% change"):
                continue     # a change column is not a period; the growth facts cover it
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
    by_cell = {(f["label"], f["column"]): f for f in facts if f.get("block_n") == table.block_n}
    total_column = next((c for c in table.columns if c.strip().casefold() == "total"), None)
    total_row = next((r["label"] for r in table.rows if r["label"].split(":")[-1].strip().casefold() in ("total", "total net sales", "total revenue", "total revenues")), None)
    for row in table.rows:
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
        periods = [(c, p) for c, p in zip(table.columns, table.column_periods) if p]
        if len(periods) >= 2 and not total_column:
            from fa.analytics import parse_label, year_ago_label
            ordered = sorted(periods, key=lambda cp: (parse_label(cp[1]) or (0, 0))[0] * 10 + ((parse_label(cp[1]) or (0, None))[1] or 0))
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
    return out


def table_findings(table: Table, facts: list[dict], derived: list[dict]) -> list[dict]:
    """One finding per table: the largest rows by the first column, shares
    of the total, or growth between the two periods; at most two figures a
    sentence, each naming its row, column, and period."""
    from fa.findings import pct
    by_cell = {(f["label"], f["column"]): f for f in facts if f.get("block_n") == table.block_n}
    total_column = next((c for c in table.columns if c.strip().casefold() == "total"), None)
    sentences: list[str] = []
    evidence: list[str] = []
    if total_column:
        shares = [d for d in derived if d["kind"] == "share"]
        for row in table.rows[:3]:
            row_shares = [d for d in shares if d["label"].endswith(row["label"].lower())]
            row_shares.sort(key=lambda d: d["value"], reverse=True)
            total = by_cell.get((row["label"], total_column))
            if total:
                sentences.append(f"{row['label']} in total came to {_money(total['value'])} in {total['period_label']} [{total['evidence_id']}].")
                evidence.append(total["evidence_id"])
            for d in row_shares[:3]:
                cell = by_cell.get((row["label"], d["label"].split(" share of ")[0]))
                if cell:
                    sentences.append(f"{cell['column']} contributed {_money(cell['value'])} of {row['label'].lower()} in "
                                     f"{cell['period_label']} [{cell['evidence_id']}], a {pct(d['value'])} share [{d['evidence_id']}].")
                    evidence += [cell["evidence_id"], d["evidence_id"]]
    else:
        growth = {d["label"].split(" growth, ")[0]: d for d in derived if d["kind"] == "growth"}
        for row in table.rows[:6]:
            first = by_cell.get((row["label"], table.columns[0]))
            if not first:
                continue
            piece = f"{row['label']} was {_money(first['value'])} in {first['period_label']} [{first['evidence_id']}]"
            evidence.append(first["evidence_id"])
            g = growth.get(row["label"])
            if g:
                piece += f", {'up' if g['value'] >= 0 else 'down'} {pct(g['value'])} from {g['label'].split(', ')[-1].split(' to ')[0]} [{g['evidence_id']}]"
                evidence.append(g["evidence_id"])
            sentences.append(piece + ".")
    if not sentences:
        return []
    return [{"key": f"table_{table.block_n}", "family": "table",
             "title": f"What the table shows ({table.context[:60] or 'the filing table'})".strip(),
             "claim": " ".join(sentences), "evidence": evidence, "salience": 1.0, "magnitude": 1.0,
             "topics": ("segment", "reconciliation", "adjusted", "non-gaap", "net sales", "operating income"),
             "ask": "the filing's own description of what drives the differences between these rows",
             "period_label": facts[0]["period_label"] if facts else "", "history": [],
             "reading": ("Figures read from the filing's own table, verbatim; totals, shares, and growth are "
                         "computed from those cells. Rows the table does not carry cannot be inferred.")}]


def extract(blocks: list[dict], company: dict, year_end_month: int | None, kind: str) -> dict | None:
    """Every table in the retrieved passages as facts, derived facts, and
    findings, or None when the passages carry no usable table."""
    facts_all: list[dict] = []
    derived_all: list[dict] = []
    findings_all: list[dict] = []
    tables_out: list[dict] = []
    fact_start = derived_start = 1
    for block in blocks:
        for table in parse_tables(str(block.get("text") or ""), int(block.get("n") or 0), year_end_month):
            if len(table.rows) < 2:
                continue
            facts = facts_from(table, block, company, fact_start)
            if len(facts) < 3:
                continue
            fact_start += len(facts)
            derived = derived_from(table, facts, derived_start)
            derived_start += len(derived)
            found = table_findings(table, facts, derived)
            facts_all.extend(facts)
            derived_all.extend(derived)
            findings_all.extend(found)
            tables_out.append(table.to_dict())
            if len(tables_out) >= 3:
                break
        if len(tables_out) >= 3:
            break
    if not facts_all:
        return None
    heading = "What the segments show" if kind == "segments" else "What the reconciliation shows"
    sections = [{"heading": heading, "findings": [f["key"] for f in findings_all]}]
    return {"facts": facts_all, "derived": derived_all, "findings": findings_all, "tables": tables_out,
            "sections": sections, "headings": ["Headline", heading, "What the filing says", "Data notes"],
            "frame": {"key": "extracted_table", "title": "Segments" if kind == "segments" else "Non-GAAP reconciliation",
                      "question": ("How is the business split across segments?" if kind == "segments"
                                   else "How do the adjusted figures reconcile to GAAP?"),
                      "words": [250, 450], "flags": False,
                      "passage_notes": {"What the filing says": "From the CONTEXT passages only: how the filing describes "
                                        "the rows in the table; cite [n]."}},
            "note": ("Figures in this answer are read from the filing's own tables, verbatim; shares and growth are "
                     "computed from those cells.")}
