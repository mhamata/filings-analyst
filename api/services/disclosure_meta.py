"""Meta's explicitly printed, single-period operating measures in indexed prose.

This bounded issuer adapter does not manufacture tables, infer period dates or
calculate growth from the already reported YoY rates. Multiple-period detail,
definitions and comparative columns remain outside its normalization contract.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import hashlib
import math
import re

from api.disclosures_schemas import DisclosureNarrativeMetric
from api.grid_schemas import GridEvidenceBundle
from api.schemas import Citation
from api.services import documents

CIK = 1326801
MAX_VERSIONS = 12
MAX_CANDIDATES = 24
MAX_CHARS = 20_000
MAX_EVIDENCE = 8
PATTERN = r"daily active people|ad impressions|average price per ad|worldwide DAP"
LABELS = {"meta_dap": "Family daily active people (DAP)",
          "meta_ad_impressions_yoy": "Ad impressions · reported year-over-year change",
          "meta_average_price_per_ad_yoy": "Average price per ad · reported year-over-year change"}
ROOTS = {"meta_dap": re.compile(r"\b(?:Family daily active people|Worldwide DAP)\b", re.I),
         "meta_ad_impressions_yoy": re.compile(r"\bAd impressions(?: delivered)?\b", re.I),
         "meta_average_price_per_ad_yoy": re.compile(r"\baverage price per ad\b", re.I)}
NUMBER = r"\d+(?:\.\d+)?"
MONTH = "(?:" + "|".join(calendar.month_name[1:]) + ")"
QUARTER = r"(?:first|second|third|fourth) quarter of 20\d{2}"
CHANGE = rf"(?P<direction>increased|decreased)(?: by)? (?P<number>{NUMBER})% year-over-year"
PERIOD = re.compile(rf"{QUARTER}|{MONTH} 20\d{{2}}|\b20\d{{2}}\b", re.I)
QUALIFICATION = re.compile(r"\b(?:hypothetical|illustrative|not reported|provisional|preliminary|correct\w*|revis\w*|withdraw\w*|supersed\w*|exclud\w*)\b", re.I)


def read_sources(ticker: str, versions: list[dict]) -> list[dict]:
    """One unique primary per selected periodic version; all joins bind owner IDs."""
    if ticker != "META":
        return []
    accessions = [row["accession"] for row in versions if row["form"] in {"10-K", "10-Q"}][:MAX_VERSIONS]
    if not accessions:
        return []
    with documents._connection() as connection:
        return documents._query(connection, f"""
            with selected as (
                select f.* from filings f join companies co on co.cik=f.cik
                where f.cik=%s and co.cik={documents._COMPANY_CIK}
                    and f.accession=any(%s) and f.status='ingested' and f.form in ('10-K','10-Q')
            ), primary_documents as (
                select d.*, count(*) over(partition by d.accession) as primary_count
                from documents d join selected f on f.accession=d.accession where d.doc_type='primary'
            ), ranked as (
                select ch.document_id,ch.ordinal,
                    row_number() over(partition by ch.document_id order by ch.ordinal,ch.id) as candidate_rank,
                    count(*) over(partition by ch.document_id) as candidate_count
                from chunks ch join primary_documents d on d.id=ch.document_id and d.primary_count=1
                    join selected f on f.accession=d.accession
                where ch.cik=f.cik and ch.accession=f.accession and ch.form=f.form
                    and ch.report_date=f.report_date and ch.filing_date=f.filing_date
                    and ch.section_label in ('PI-2','7') and ch.content ~* %s
            ), candidates as (select * from ranked where candidate_rank<=%s)
            select distinct ch.id as chunk_id,ch.ordinal,ch.document_id,left(ch.content,%s) as content,
                length(ch.content) as content_length,ch.cik,ch.accession,ch.form,ch.filing_date,ch.report_date,
                ch.section_label,d.filename,d.doc_type,d.url,d.accession as document_accession,
                f.cik as filing_cik,f.accession as filing_accession,f.form as filing_form,
                f.report_date as filing_report_date,f.filing_date as source_filing_date,candidates.candidate_count
            from candidates join chunks ch on ch.document_id=candidates.document_id
                and ch.ordinal between candidates.ordinal-1 and candidates.ordinal+1
            join primary_documents d on d.id=ch.document_id and d.primary_count=1
            join selected f on f.accession=d.accession
            where ch.cik=f.cik and ch.accession=f.accession and ch.form=f.form
                and ch.report_date=f.report_date and ch.filing_date=f.filing_date
                and ch.section_label in ('PI-2','7')
            order by ch.accession,ch.document_id,ch.ordinal,ch.id
        """, (CIK, ticker, ticker, accessions, PATTERN, MAX_CANDIDATES, MAX_CHARS))


def _valid_source(row: dict, versions: dict[str, dict]) -> bool:
    version = versions.get(row.get("accession"))
    if not version or row.get("cik") != CIK or row.get("doc_type") != "primary":
        return False
    if row.get("form") not in {"10-K", "10-Q"} or row.get("section_label") not in {"PI-2", "7"}:
        return False
    if row.get("ticker", "META") != "META" or not isinstance(row.get("chunk_id"), int) or not isinstance(row.get("document_id"), int):
        return False
    if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", row["accession"]) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.htm[l]?", row.get("filename", "")):
        return False
    expected = f"https://www.sec.gov/Archives/edgar/data/{CIK}/{row['accession'].replace('-', '')}/{row['filename']}"
    if row.get("url") != expected:
        return False
    for key in ("form", "report_date", "filing_date"):
        if str(row.get(key)) != str(version.get(key)):
            return False
    for own, bound in (("cik", "filing_cik"), ("accession", "filing_accession"), ("accession", "document_accession"),
                       ("form", "filing_form"), ("report_date", "filing_report_date"), ("filing_date", "source_filing_date")):
        if bound in row and str(row[own]) != str(row[bound]):
            return False
    try:
        return date.fromisoformat(str(row["report_date"])) <= date.fromisoformat(str(row["filing_date"]))
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class Observation:
    metric: str
    printed: str
    value: Decimal | None
    unit: str | None
    period: str
    basis: str
    quote: str
    start: int
    end: int
    source: dict
    reason: str | None = None


def _sentences(text: str):
    # Matching may collapse whitespace, but evidence offsets always slice the
    # original indexed chunk. Decimal points are not sentence boundaries.
    for paragraph in re.finditer(r"\S(?:[^\n]|\n(?!\s*\n))*", text):
        raw = paragraph[0]
        for sentence in re.finditer(r"\S.*?(?:[.!?](?=\s|$)|$)", raw, re.S):
            start = paragraph.start() + sentence.start()
            end = paragraph.start() + sentence.end()
            yield start, end, text[start:end]


def _period_matches(period: str, basis: str, row: dict) -> bool:
    end = date.fromisoformat(str(row["report_date"]))
    if basis == "monthly_average":
        return period.lower() == f"{calendar.month_name[end.month]} {end.year}".lower()
    if basis == "quarterly_yoy":
        expected = ("first", "second", "third", "fourth")[(end.month - 1) // 3]
        return row["form"] == "10-Q" and period.lower() == f"{expected} quarter of {end.year}"
    return basis == "annual_yoy" and row["form"] == "10-K" and period == str(end.year)


def _matched(metric: str, text: str):
    if metric == "meta_dap":
        pattern = rf"Family daily active people \(DAP\) was (?P<number>{NUMBER}) (?P<scale>billion|million) on average for (?P<period>{MONTH} 20\d{{2}})(?:, an (?:increase|decrease) of {NUMBER}% year-over-year)?\."
        match = re.fullmatch(pattern, text, re.I)
        if not match:
            match = re.fullmatch(rf"Worldwide DAP increased {NUMBER}% to (?P<number>{NUMBER}) (?P<scale>billion|million) on average during (?P<period>{MONTH} 20\d{{2}}) from {NUMBER} (?:billion|million) during {MONTH} 20\d{{2}}\.", text, re.I)
        if not match:
            return None
        return match["number"] + " " + match["scale"], Decimal(match["number"]) * (10**9 if match["scale"].lower() == "billion" else 10**6), "people", match["period"], "monthly_average"
    root = (r"Ad impressions delivered across our Family of Apps" if metric == "meta_ad_impressions_yoy" else r"(?:Our |our )?Average price per ad")
    for pattern, basis in [(rf"{root} in the (?P<period>{QUARTER}) {CHANGE}\.", "quarterly_yoy"),
                           (rf"{root} in (?P<period>20\d{{2}}) {CHANGE}\.", "annual_yoy"),
                           (rf"{root} {CHANGE} in (?P<period>20\d{{2}})\.", "annual_yoy")]:
        match = re.fullmatch(pattern, text, re.I)
        if match:
            number = Decimal(match["number"])
            return match["number"] + "%", number if match["direction"].lower() == "increased" else -number, "percent", match["period"], basis
    return None


def _observations(row: dict) -> list[Observation]:
    output = []
    for start, end, quote in _sentences(row["content"]):
        text = " ".join(quote.lstrip("• ").split())
        metrics = [key for key, root in ROOTS.items() if root.search(text)]
        if QUALIFICATION.search(text):
            qualified = set(metrics)
            if re.search(r"\bDAP (?:figure|metric|count|estimate)\b", text, re.I):
                qualified.add("meta_dap")
            if re.search(r"\b(?:following|these|above|foregoing|reported) (?:figures|metrics|results|observations)\b", text, re.I):
                qualified.update(LABELS)
            for metric in qualified:
                output.append(Observation(metric, text, None, None, "Period not established", "unknown", quote, start, end, row,
                    "The indexed source context qualifies or revises the printed measure; normalization is withheld."))
        if not metrics or not re.search(r"\d", text) or not re.search(r"\b(?:was|were|increased|decreased|grew|declined|will|expect(?:s|ed)?|would)\b", text, re.I):
            continue
        # Multi-period and comparative prose is retained in the Reader. This
        # initial adapter normalizes only explicitly printed single periods.
        if re.search(r"\b(?:three and six|three and nine|three and twelve|respectively|both periods|as compared with)\b", text, re.I):
            continue
        pieces = text.split(", and our ")
        combined = len(pieces) == 2 and metrics == ["meta_ad_impressions_yoy", "meta_average_price_per_ad_yoy"]
        for metric in metrics:
            selected = (pieces[0] + "." if metric == "meta_ad_impressions_yoy" else pieces[1]) if combined else text
            root = ROOTS[metric].search(selected)
            if not root or (metric != "meta_dap" and not re.search(r"\d+(?:\.\d+)?%", selected[root.end():])):
                continue  # A nearby revenue amount or a dated qualitative driver is not this metric's value.
            if metric == "meta_dap" and not re.search(r"\d", selected[root.end():]):
                continue  # A percentage of worldwide DAP in an error-margin note is not the DAP level.
            if combined and metric == "meta_average_price_per_ad_yoy" and re.fullmatch(rf"average price per ad {CHANGE}\.", selected, re.I):
                continue  # This elliptical clause prints no own period; use the independent dated bullet if present.
            parsed = _matched(metric, selected)
            if parsed:
                printed, value, unit, period, basis = parsed
                if not _period_matches(period, basis, row):
                    continue  # A printed comparative period is never relabeled as current.
                if not math.isfinite(float(value)) or value < (-100 if unit == "percent" else 0) or (unit == "people" and value != value.to_integral_value()):
                    output.append(Observation(metric, printed, None, unit, period, basis, quote, start, end, row,
                        "The printed number is outside the supported finite range or unit constraints."))
                    continue
                output.append(Observation(metric, printed, value, unit, period, basis, quote, start, end, row))
                continue
            # An unsupported current-looking claim is source text, not a
            # nearest-number guess. It also prevents agreeing nearby clauses
            # from hiding a qualified or conflicting observation.
            periods = [match[0] for match in PERIOD.finditer(text)]
            specific = [period for period in periods if "quarter" in period.lower() or re.search(MONTH, period, re.I)]
            known = next((period for period in specific if _period_matches(period,
                "quarterly_yoy" if "quarter" in period.lower() else "monthly_average", row)), None)
            if specific and known is None:
                continue
            output.append(Observation(metric, text, None, None, known or "Period not established", "unknown", quote, start, end, row,
                "The complete printed clause does not establish a supported unqualified value, unit and single-period basis."))
    return output


def build_metrics(ticker: str, company: str, versions: list[dict], rows: list[dict]) -> list[DisclosureNarrativeMetric]:
    if ticker != "META":
        return []
    selected = {row["accession"]: row for row in [version for version in versions if version["form"] in {"10-K", "10-Q"}][:MAX_VERSIONS]}
    grouped = defaultdict(list)
    for row in rows:
        if _valid_source(row, selected):
            grouped[row["accession"]].append(row)
    output = []
    for accession, blocks in grouped.items():
        if len({row["document_id"] for row in blocks}) != 1:
            continue  # No arbitrary primary-document winner within a filing version.
        unique = {row["chunk_id"]: row for row in blocks}
        if any(row["content"] != unique[row["chunk_id"]]["content"] for row in blocks):
            continue
        observations = defaultdict(list)
        bounded = (len(unique) <= MAX_CANDIDATES * 3 and all(len(row["content"]) <= MAX_CHARS
            and row.get("content_length", len(row["content"])) <= MAX_CHARS
            and row.get("candidate_count", 0) <= MAX_CANDIDATES for row in unique.values()))
        for row in sorted(unique.values(), key=lambda row: (row["ordinal"], row["chunk_id"]))[:MAX_CANDIDATES * 3]:
            if len(row["content"]) <= MAX_CHARS:
                for observation in _observations(row):
                    observations[observation.metric].append(observation)
        for metric, found in observations.items():
            # Agreeing repeated/overlapping clauses count as one observation.
            found = list({(entry.source["chunk_id"], entry.start, entry.end): entry for entry in found}.values())
            found = [entry for entry in found if entry.value is not None or not any(
                other.value is not None and entry.quote in other.quote
                and abs(entry.source["ordinal"] - other.source["ordinal"]) == 1
                and entry.source["document_id"] == other.source["document_id"]
                for other in found)]
            supported = [entry for entry in found if entry.value is not None]
            primary = supported[0] if supported else found[0]
            values = {(entry.value, entry.unit, entry.period.lower(), entry.basis) for entry in supported}
            reason = ("The indexed candidate or text bound was reached; normalization is withheld." if not bounded else
                "Conflicting or qualified passages prevent one normalized observation for this filing version." if len(values) > 1 or len(supported) != len(found) else None)
            value = primary.value if reason is None else None
            if not supported:
                reason = primary.reason
            source = primary.source
            filing = documents._identity({"ticker": ticker, "company": company,
                **{key: source[key] for key in ("cik", "accession", "form", "filing_date", "report_date")}},
                {"id": source["document_id"], "filename": source["filename"], "doc_type": source["doc_type"], "url": source["url"]}, synthetic=False)
            key = hashlib.sha256(f"{ticker}|{accession}|{filing.document_id}|{metric}".encode()).hexdigest()[:16]
            marker = "N" + key
            # Put distinct conflicting/qualified claims ahead of duplicate
            # corroboration, so a source cap cannot hide the reason withheld.
            evidence, evidence_values = [primary], {(primary.value, primary.unit, primary.period, primary.basis, primary.reason)}
            for entry in found:
                signature = (entry.value, entry.unit, entry.period, entry.basis, entry.reason)
                if signature not in evidence_values:
                    evidence.append(entry); evidence_values.add(signature)
            evidence.extend(entry for entry in found if all(entry is not item for item in evidence))
            evidence = evidence[:MAX_EVIDENCE]
            citations = []
            for index, entry in enumerate(evidence):
                citations.append(Citation(n=marker if index == 0 else f"{marker}-{index}", ticker=ticker, company=company,
                    cik=CIK, accession=accession, form=filing.form, filed_date=str(filing.filing_date),
                    document_id=filing.document_id, section=entry.source["section_label"], chunk_ids=[entry.source["chunk_id"]],
                    url=filing.source_url, source_url=filing.source_url, header=f"{company} | {filing.form} | {LABELS[metric]}",
                    metric=LABELS[metric], snippet=entry.quote, period_label=entry.period, value=float(value) if value is not None else None,
                    unit=entry.unit, derived=False,
                    evidence_span={"kind": "filing_text", "text": entry.quote, "chunk_ids": [entry.source["chunk_id"]],
                        "offset_basis": "indexed_chunk", "start": entry.start, "end": entry.end,
                        "printed": entry.printed, "period_label": entry.period, "period_basis": entry.basis}))
            notes = ["As printed in this exact primary periodic filing; versions are not stitched into a comparable series.",
                "Only single-period printed observations are normalized. Paired multi-period details and unverified definitions remain in the source."]
            if metric == "meta_dap":
                notes.append("DAP is Meta's estimated people measure, not an exact account count. The printed billion/million precision and any reported YoY context are preserved; no growth or uncertainty interval is calculated.")
            else:
                notes.append("This percentage is already a reported year-over-year change; no price level, impression count or growth-of-growth is calculated.")
            output.append(DisclosureNarrativeMetric(id=key, metric_key=metric, label=LABELS[metric], filing=filing,
                printed=primary.printed, value=float(value) if value is not None else None, unit=primary.unit,
                period_label=primary.period, period_basis=primary.basis, status="available" if value is not None else "unavailable",
                reason=reason, source_quote=primary.quote, evidence_id=marker,
                bundle=GridEvidenceBundle(id="narrative-"+key, title=f"{ticker} · {LABELS[metric]}", ticker=ticker, is_synthetic=False, citations=citations), notes=notes))
    return sorted(output, key=lambda entry: (entry.filing.filing_date, entry.filing.accession, -list(LABELS).index(entry.metric_key)), reverse=True)
