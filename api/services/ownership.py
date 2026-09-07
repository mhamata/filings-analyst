"""Capital returns use verified statement math; ownership keeps printed source qualifiers."""
from __future__ import annotations

import json
import math
import re
import warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from bs4 import BeautifulSoup, CData, NavigableString, XMLParsedAsHTMLWarning

from api import runtime
from api.ownership_schemas import OwnershipDisclosure, OwnershipMetric, OwnershipOut
from api.services import activity, activity_sources, documents, financials
from api.services.calendar_cache import cached_calendar_read
from api.services.ownership_holders import disclosed_holders
from fa import facts, statements
from fa.edgar_client import EdgarClient

CAPITAL_KEYS = {"share_repurchases_ttm": "Share repurchases · trailing four quarters",
                "dividends_paid_ttm": "Cash dividends paid · trailing four quarters",
                "capital_returned_ttm": "Total capital returned · trailing four quarters"}
EXTRA_CONCEPTS = ["CommonStockDividendsPerShareCashPaid", "CommonStockDividendsPerShareDeclared", "CommonStockSharesOutstanding"]


def _empty_metrics() -> list[OwnershipMetric]:
    return [OwnershipMetric(id=key, label=label, unit="USD", reason="Four complete compatible fiscal quarters are unavailable.") for key, label in CAPITAL_KEYS.items()] + [
        OwnershipMetric(id="dps_ttm", label="Cash dividends per share · trailing four quarters", unit="USD/shares",
                        reason="Four directly filed cash-dividend-per-share quarters on a common comparative-filing basis are unavailable."),
        OwnershipMetric(id="shares_change_2y", label="Reported common shares · two-year change", unit="ratio",
                        reason="Comparable reported common-share balances two years apart are unavailable."),
        OwnershipMetric(id="authorization_remaining", label="Repurchase authorization remaining", unit="USD",
                        reason="No unambiguous, explicitly remaining program amount was normalized. Authorized totals and repurchase spending are not remaining authorization."),
        OwnershipMetric(id="management_ownership", label="Directors and officers · as printed", unit="text",
                        reason="The selected proxy's management-group percentage is unavailable."),
        OwnershipMetric(id="institutional_ownership", label="Aggregate institutional ownership", unit="ratio",
                        reason="The selected proxy does not establish a complete institutional percentage. Overlapping holder filings are not summed."),
    ]


def _complete_quarters(rows: list[dict]) -> bool:
    ordered = sorted(rows, key=lambda row: row["end_date"])
    return (len(ordered) == 4 and all(row["start_date"] and 60 <= (row["end_date"] - row["start_date"]).days <= 110 for row in ordered)
            # Source dates are inclusive: a shared boundary day overlaps.
            and all((right["start_date"] - left["end_date"]).days == 1 for left, right in zip(ordered, ordered[1:]))
            and 350 <= (ordered[-1]["end_date"] - ordered[0]["start_date"]).days <= 380)


def extra_capital_facts(rows: list[dict], company: dict, latest_end: date | None) -> tuple[list[OwnershipMetric], list[dict]]:
    """DPS is summed only from filed quarter amounts; share balances are never EPS proxies."""
    metrics, citations = [], []
    def cite(row: dict, label: str) -> str:
        evidence_id = f"OC{len(citations)+1}"
        source = {"value": float(row["val"]), "concept": row["concept"], "start": str(row["start_date"] or ""),
                  "end": str(row["end_date"]), "form": row["form"], "filed": str(row["filed"] or ""),
                  "accession": row["accession"], "primary_doc": row.get("primary_doc")}
        citations.append(financials._fact_citation(company, source, evidence_id, label, str(row["end_date"]), row["unit"], False))
        return evidence_id

    usable = [row for row in rows if row.get("val") is not None and not isinstance(row["val"], bool) and not row.get("derived") and math.isfinite(float(row["val"])) and float(row["val"]) >= 0
              and row.get("accession") and row.get("form") in {"10-K", "10-K/A", "10-Q", "10-Q/A"}]
    # Do not mix paid and declared DPS: they describe different events.
    paid = facts.pick_canonical([row for row in usable if row["concept"] == "CommonStockDividendsPerShareCashPaid"
                                 and row["unit"] == "USD/shares" and row["start_date"]
                                 and 60 <= (row["end_date"]-row["start_date"]).days <= 110], ["CommonStockDividendsPerShareCashPaid"])
    chosen = [row for row in paid if latest_end is None or row["end_date"] <= latest_end][:4]
    # One comparative filing avoids combining quarters reported on potentially different split bases.
    if chosen and chosen[0]["end_date"] == latest_end and _complete_quarters(chosen) and len({row["accession"] for row in chosen}) == 1:
        inputs = [cite(row, "Cash dividends per share, reported quarter") for row in sorted(chosen, key=lambda row: row["end_date"])]
        value = sum(float(row["val"]) for row in chosen)
        period = f'{min(row["start_date"] for row in chosen)} to {latest_end}'
        citations.append({"n": "ODPS", **company, "derived": True, "form": "derived", "header": "Cash dividends per share · trailing four quarters",
                          "snippet": f"Sum of four directly reported cash-dividend-per-share quarters; {period}.",
                          "value": value, "unit": "USD/shares", "formula": " + ".join(inputs), "inputs": inputs,
                          "period_end": str(latest_end), "period_label": period,
                          "evidence_span": {"kind": "derived_fact", "value": value, "unit": "USD/shares", "formula": " + ".join(inputs), "inputs": inputs}})
        metrics.append(OwnershipMetric(id="dps_ttm", label="Cash dividends per share · trailing four quarters", value=value, unit="USD/shares",
                                       period_end=latest_end, period_label=period, evidence_id="ODPS"))

    shares = facts.pick_canonical([row for row in usable if row["concept"] == "CommonStockSharesOutstanding" and row["unit"] == "shares" and row["start_date"] is None],
                                  ["CommonStockSharesOutstanding"])
    if shares and float(shares[0]["val"]) > 0:
        current = shares[0]
        target = current["end_date"] - timedelta(days=730)
        previous = [row for row in shares[1:] if abs((row["end_date"] - target).days) <= 7 and float(row["val"]) > 0]
        if previous:
            old = min(previous, key=lambda row: abs((row["end_date"] - target).days))
            inputs = [cite(current, "Reported common shares outstanding"), cite(old, "Reported common shares outstanding, comparison date")]
            value = float(current["val"]) / float(old["val"]) - 1
            period = f'{old["end_date"]} to {current["end_date"]}'
            formula = f"{inputs[0]} / {inputs[1]} - 1"
            citations.append({"n": "OSH", **company, "derived": True, "form": "derived", "header": "Reported common shares · two-year change",
                              "snippet": f"Change in the same reported common-share concept over {period}; not weighted-average diluted shares. Stock splits, issuance and repurchases can all affect this balance change; it is not a buyback-only measure.",
                              "value": value, "unit": "ratio", "formula": formula, "inputs": inputs, "period_end": str(current["end_date"]), "period_label": period,
                              "evidence_span": {"kind": "derived_fact", "value": value, "unit": "ratio", "formula": formula, "inputs": inputs}})
            metrics.append(OwnershipMetric(id="shares_change_2y", label="Reported common shares · two-year change", value=value, unit="ratio",
                                           period_label=period, period_end=current["end_date"], evidence_id="OSH",
                                           reason="Changes can include splits, issuance and repurchases; this is not a buyback-only measure."))
    return metrics, citations


def _capital(ticker: str) -> tuple[dict, list[OwnershipMetric], list[dict], list[str]]:
    output = financials.financials_view(ticker)
    company = {"ticker": ticker, "company": output.company, "cik": output.cik}
    periods = [period for statement in output.statements if statement.statement == "cash_flow" for period in statement.periods if period.kind == "quarter"]
    latest_end = max((date.fromisoformat(period.end) for period in periods), default=None)
    metrics, roots = [], []
    for key, label in CAPITAL_KEYS.items():
        matching = [value for value in output.calculations if value.key == key and date.fromisoformat(value.end) == latest_end]
        if not matching: continue
        selected = matching[0]
        metrics.append(OwnershipMetric(id=key, label=label, value=selected.value, unit=selected.unit,
                                       period_label=selected.period_label, period_end=date.fromisoformat(selected.end), evidence_id=selected.evidence_id))
        roots.append(selected.evidence_id)
    by_id = {str(citation.n): citation.model_dump(mode="json") for citation in output.citations}
    selected_ids, pending = set(), list(roots)
    while pending:
        evidence_id = pending.pop()
        if evidence_id in selected_ids or evidence_id not in by_id: continue
        selected_ids.add(evidence_id)
        pending.extend(by_id[evidence_id].get("inputs") or [])
    citations = [by_id[evidence_id] for evidence_id in sorted(selected_ids)]
    notes = []
    if output.is_synthetic:
        raise ValueError("Synthetic statement data cannot supply live ownership context.")
    if output.cik:
        try:
            with documents._connection() as connection:
                rows = statements.fetch_rows(connection, output.cik, EXTRA_CONCEPTS, since=date.today()-timedelta(days=1500))
            extra, sources = extra_capital_facts(rows, company, latest_end)
            metrics.extend(extra); citations.extend(sources)
        except Exception:
            notes.append("Additional per-share and common-share facts could not be read; available cash-return facts are retained.")
    return company, metrics, citations, notes


def _source_cells(table) -> tuple[list, list, list, list, bool]:
    """Blank cells and spans establish source column meaning and must not be collapsed."""
    rows, colspans, rowspans, headers = [], [], [], []
    limited = False
    has_rowspan = any(str(cell.get("rowspan", "1")) != "1" for cell in table.find_all(["td", "th"]))
    for row in table.find_all("tr"):
        cells = row.find_all(["td", "th"], recursive=False)
        texts = [" ".join(cell.stripped_strings) for cell in cells]
        if not any(texts) and not has_rowspan:
            continue
        if len(cells) > 60 or len(rows) >= 100:
            if has_rowspan:
                raise ValueError("Oversized source table has row-dependent cell spans.")
            # Withhold an oversized row instead of shifting surviving cells into new columns.
            limited = True
            continue
        def span(cell, attribute):
            raw = str(cell.get(attribute, "1"))
            if not raw.isdigit() or not 1 <= int(raw) <= 100:
                raise ValueError("Unsupported source-table span.")
            return int(raw)
        rows.append(texts)
        colspans.append([span(cell, "colspan") for cell in cells])
        rowspans.append([span(cell, "rowspan") for cell in cells])
        headers.append([cell.name == "th" for cell in cells])
    return rows, colspans, rowspans, headers, limited


def disclosure_candidates(payload: dict, cik: int) -> list[dict]:
    if int(payload.get("cik") or 0) != cik: raise ValueError("SEC issuer identity did not match.")
    recent = payload.get("filings", {}).get("recent") or {}
    selected = {}
    for index, form in enumerate(recent.get("form", [])[:2000]):
        kind = "ownership" if form == "DEF 14A" else "authorization" if form in {"10-Q", "10-K"} else None
        if kind is None or kind in selected: continue
        try:
            accession = recent["accessionNumber"][index]
            filename = recent["primaryDocument"][index]
            filed = date.fromisoformat(recent["filingDate"][index])
            if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.(?:htm|html)", filename): continue
            selected[kind] = {"kind": kind, "form": form, "accession": accession, "filed": filed,
                              "url": EdgarClient.document_url(cik, accession, filename)}
        except (KeyError, IndexError, TypeError, ValueError): continue
    return list(selected.values())


def _source_text_positions(soup) -> tuple[str, dict[int, tuple[int, int]]]:
    """Index physical text nodes so identical tables keep separate context."""
    parts, positions, offset = [], {}, 0
    for node in soup.descendants:
        if type(node) not in (NavigableString, CData) or not node.strip():
            continue
        text = str(node).strip()
        start = offset + (1 if parts else 0)
        positions[id(node)] = (start, start+len(text))
        parts.append(text)
        offset = start+len(text)
    return " ".join(parts), positions


def extract_disclosures(content: bytes, source: dict, fetched_at: datetime, can_read: bool) -> list[OwnershipDisclosure]:
    # SEC inline-XBRL documents are served as HTML even when an XML declaration is present.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(content, "lxml")
    currency_measures = {match.group(1) for tag in soup.find_all(lambda tag: tag.name.split(":")[-1] == "measure")
                         if (match := re.fullmatch(r"iso4217:([A-Z]{3})", tag.get_text(strip=True)))}
    currency = "USD" if currency_measures == {"USD"} else None
    for tag in soup.find_all(["script", "style", "head", "ix:header"]): tag.decompose()
    for tag in soup.find_all(style=re.compile(r"display\s*:\s*none", re.I)): tag.decompose()
    full_text, text_positions = _source_text_positions(soup)
    output = []
    for table in soup.find_all("table"):
        if table.find("table") is not None: continue
        text = " ".join(table.stripped_strings)
        normalized = " ".join(text.split()).lower()
        relevant = (re.search(r"name.{0,40}beneficial.{0,20}owner", normalized) and re.search(r"percent|percentage", normalized)
                    if source["kind"] == "ownership" else "may yet be purchased" in normalized)
        if not relevant or len(text) > 40000: continue
        rows, colspans, rowspans, headers, limited = _source_cells(table)
        if len(rows) < 2: continue
        positions = [text_positions[id(node)] for node in table.descendants if id(node) in text_positions]
        # Global text.find selected the first identical table's context for
        # every occurrence. The actual DOM node establishes these boundaries.
        start, end = (positions[0][0], positions[-1][1]) if positions else (None, None)
        context = full_text[max(0, start-1600):start] if start is not None else ""
        following = full_text[end:end+11000] if end is not None else ""
        # Keep dated holder-specific footnotes visible; a proxy's table date is not every holder's observation date.
        dates = list(re.finditer(r"(?:as of|ended)\s+([A-Z][a-z]+\s+\d{1,2},?\s+\d{4})", context, re.I))
        as_of = dates[-1].group(0) if dates else "No single observation date normalized; see source context and footnotes."
        output.append(OwnershipDisclosure(
            id=f"OT{len(output)+1}-{source['kind']}", title="Beneficial ownership as disclosed in the proxy" if source["kind"] == "ownership" else "Issuer repurchase-program table",
            form=source["form"], accession=source["accession"], filed=source["filed"], source_url=source["url"],
            source_fetched_at=fetched_at, as_of_text=as_of, currency=currency, rows=rows,
            colspans=colspans, rowspans=rowspans, header_cells=headers,
            context=context, footnotes=following, can_read=can_read,
            limited=limited,
        ))
        if len(output) >= 2: break
    return output


def _read_disclosure(source: dict, readable: set[str]) -> list[OwnershipDisclosure] | None:
    try:
        content, fetched_at = activity_sources.sec_read(source["url"], immutable=True)
        return extract_disclosures(content, source, fetched_at, source["accession"] in readable)
    except Exception:
        return None


def _disclosures(cik: int) -> tuple[list[OwnershipDisclosure], list[str]]:
    raw, _checked = activity_sources.sec_read(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", immutable=False)
    candidates = disclosure_candidates(json.loads(raw), cik)
    notes, readable = [], set()
    try:
        with documents._connection() as connection:
            rows = documents._query(connection, "select f.accession from filings f where f.cik=%s and f.accession=any(%s) and f.status='ingested' and exists(select 1 from documents d where d.accession=f.accession)",
                                    (cik, [candidate["accession"] for candidate in candidates]))
        readable = {row["accession"] for row in rows}
    except Exception:
        notes.append("Indexed-reader availability could not be checked; original SEC links remain available.")
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda source: _read_disclosure(source, readable), candidates))
    tables = [table for result in results if result for table in result]
    if any(result is None for result in results): notes.append("One selected SEC disclosure could not be read within the source limits.")
    if not any(table.form == "DEF 14A" for table in tables): notes.append("A supported ownership table was not identified in the latest proxy. No substitute ownership percentage is supplied.")
    if not any(table.form in {"10-K", "10-Q"} for table in tables): notes.append("An unambiguous repurchase-program table was not identified in the selected periodic filing.")
    return tables, notes


def management_metric(disclosures: list[OwnershipDisclosure]) -> OwnershipMetric | None:
    for table in disclosures:
        if table.form != "DEF 14A" or table.limited or any(span != 1 for spans in table.colspans + table.rowspans for span in spans): continue
        header = table.rows[0]
        # Multiple classes or voting-power columns require reading the printed table; do not collapse them into one ownership percentage.
        percentage_columns = [index for index, value in enumerate(header) if re.search(r"percent|percentage", value, re.I)]
        if len(percentage_columns) != 1 or any("voting" in value.lower() for value in header): continue
        column = percentage_columns[0]
        for row in table.rows[1:]:
            if not row or not re.search(r"(all|current).*(directors|officers).*group", row[0], re.I) or len(row) <= column: continue
            printed = row[column].strip()
            if printed == "*" and re.search(r"less than\s+1\s*%", table.footnotes, re.I): printed = "<1%"
            if re.fullmatch(r"(?:<\s*)?\d+(?:\.\d+)?\s*%", printed):
                return OwnershipMetric(id="management_ownership", label="Directors and officers · as printed", display_value=printed,
                                       unit="text", period_label=table.as_of_text, evidence_id=table.id,
                                       reason="This is the proxy's disclosed management group, not an aggregate of every insider. Holder-specific footnotes can use earlier dates.")
    return None


def remaining_authorization_metric(disclosures: list[OwnershipDisclosure]) -> OwnershipMetric | None:
    """Normalize only a printed total in an explicitly remaining-dollar column."""
    for table in disclosures:
        if table.form not in {"10-K", "10-Q"} or table.limited or not table.rows or table.currency != "USD":
            continue
        if any(span != 1 for spans in table.rowspans for span in spans):
            continue
        header = table.rows[0]
        columns = [index for index, text in enumerate(header) if re.search(r"dollar value.*may yet be purchased", text, re.I)]
        if len(columns) != 1:
            continue
        spans = table.colspans[0] if table.colspans else [1] * len(header)
        selected = columns[0]
        column_start, column_end = sum(spans[:selected]), sum(spans[:selected+1])
        # Monetary scale must be stated near this table. Share-count exceptions do not change the dollar scale.
        units = re.search(r"\((?:dollars\s+)?in\s+(millions|thousands)(?:\s*,\s*except[^)]*)?\)", table.context[-700:], re.I)
        if not units:
            continue
        date_match = re.search(r"(?:as of|ended)\s+([A-Z][a-z]+\s+\d{1,2},?\s+\d{4})", table.as_of_text, re.I)
        if not date_match:
            continue
        try:
            observed = datetime.strptime(date_match.group(1).replace(",", ""), "%B %d %Y").date()
        except ValueError:
            continue
        totals = []
        for index, row in enumerate(table.rows[1:], 1):
            if not row or row[0].strip().lower() != "total":
                continue
            row_spans = table.colspans[index] if table.colspans else [1] * len(row)
            offset, selected_cells = 0, []
            for cell, span in zip(row, row_spans):
                if offset >= column_start and offset + span <= column_end:
                    selected_cells.append(cell)
                elif cell and offset < column_end and offset + span > column_start:
                    selected_cells = []
                    break
                offset += span
            printed = " ".join(selected_cells).strip()
            if re.fullmatch(r"\$?\s*\d[\d,]*(?:\.\d+)?", printed):
                totals.append(float(printed.replace("$", "").replace(",", "").strip()))
        if len(totals) != 1 or not math.isfinite(totals[0]):
            continue
        value = totals[0] * (1_000_000 if units.group(1).lower() == "millions" else 1_000)
        if not math.isfinite(value):
            continue
        approximate = "Approximate " if "approximate" in header[selected].lower() else ""
        return OwnershipMetric(id="authorization_remaining", label=f"{approximate}repurchase authorization remaining", value=value,
                               unit="USD", period_label=table.as_of_text, period_end=observed, evidence_id=table.id,
                               reason=f"Directly printed remaining total, converted from {units.group(1).lower()} of dollars. The source table and program footnotes govern this amount; it is not a commitment to repurchase shares.")
    return None


@cached_calendar_read(lambda value: value.availability is runtime.Availability.HEALTHY, maxsize=32)
def _live(ticker: str) -> OwnershipOut:
    metrics = {metric.id: metric for metric in _empty_metrics()}
    company = {"ticker": ticker, "company": ticker, "cik": None}
    citations, notes, tables = [], [], []
    try:
        company, capital, citations, capital_notes = _capital(ticker)
        notes.extend(capital_notes)
        metrics.update({metric.id: metric for metric in capital})
    except Exception:
        notes.append("Capital-return facts could not be read from the filing database.")
        try:
            identity = activity._company(ticker)
            if identity: company.update(company=identity["name"], cik=identity["cik"])
        except runtime.DataUnavailable: pass
    if company["cik"]:
        try:
            tables, table_notes = _disclosures(company["cik"])
            notes.extend(table_notes)
        except Exception:
            notes.append("The selected ownership and repurchase disclosures could not be reached.")
    for table in tables:
        text = table.context + "\n\n" + "\n".join(" | ".join(row) for row in table.rows) + "\n\n" + table.footnotes
        citations.append({"n": table.id, **company, "header": table.title, "snippet": text, "url": table.source_url, "source_url": table.source_url,
                          "form": table.form, "accession": table.accession, "filed_date": str(table.filed), "section": table.title,
                          "evidence_span": {"kind": "filing_text", "text": text}})
    management = management_metric(tables)
    if management: metrics[management.id] = management
    remaining = remaining_authorization_metric(tables)
    if remaining: metrics[remaining.id] = remaining
    usable = bool(tables) or any(metric.value is not None for metric in metrics.values())
    holders, holder_notes = disclosed_holders(tables)
    return OwnershipOut(**company, source="SEC filed facts and proxy disclosures", is_synthetic=False,
                        availability=runtime.Availability.DEGRADED if usable and notes else runtime.Availability.HEALTHY if usable else runtime.Availability.UNAVAILABLE,
                        checked_at=datetime.now(timezone.utc), metrics=list(metrics.values()), citations=citations, disclosures=tables, notes=notes,
                        holders=holders, holder_notes=holder_notes,
                        message="Capital returns retain their fiscal periods and calculation inputs. Ownership tables retain the printed share classes, percentages, dates and qualifications; they are not a complete institutional-ownership census.")


def ownership_view(ticker: str) -> OwnershipOut:
    if runtime.runtime_status().effective_mode is runtime.AppMode.DEMO:
        # Dedicated fixture inputs replace the old empty demo placeholder.
        from api.services.ownership_demo import demo_ownership
        return demo_ownership(ticker)
    return _live(ticker)
