"""Issuer fiscal names proven by a filing's own reporting period.

Companyfacts ``fy``/``fp`` describe the filing, including its comparative facts.
They identify a fact's period only when that fact ends on the same accession's
report date. No year-end-month inference or historical extrapolation belongs
here; ``fa.fiscal`` retains that separate calendar geometry for fixture use.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Iterable, Mapping

MAX_IDENTITY_ROWS = 2_000
BASIS = "sec_own_period_focus"
_FORMS = {"10-K": "annual", "10-K/A": "annual",
          "10-Q": "quarter", "10-Q/A": "quarter"}


def _date(value: object) -> date | None:
    if type(value) is date:
        return value
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            return None
        return parsed if parsed.isoformat() == value else None
    return None


def _cik(value: object) -> int | None:
    if type(value) is int and 0 < value < 10_000_000_000:
        return value
    return None


def resolve_identities(rows: Iterable[Mapping]) -> dict[str, dict]:
    """Resolve distinct own-period metadata, withholding ambiguous endpoints.

    Expected fields are ``cik``, ``filing_cik``, ``accession``,
    ``filing_accession``, ``end_date``, ``report_date``, ``form``,
    ``filing_form``, ``fy`` and ``fp``. Invalid focus metadata on an otherwise
    bound periodic filing poisons that endpoint, including disagreements in
    amendments. Comparative facts and unmatched source identities add nothing.
    The row cap fails closed, rather than silently dropping later conflicts.
    """
    candidates: dict[str, set[tuple]] = defaultdict(set)
    accessions: dict[str, set[str]] = defaultdict(set)
    invalid: set[str] = set()
    for index, row in enumerate(rows):
        if index >= MAX_IDENTITY_ROWS:
            return {}
        end, report = _date(row.get("end_date")), _date(row.get("report_date"))
        cik = _cik(row.get("cik"))
        accession = row.get("accession")
        if (end is None or end != report or cik is None
                or cik != _cik(row.get("filing_cik"))
                or not isinstance(accession, str) or not accession.strip()
                or accession != row.get("filing_accession")):
            continue
        kind = _FORMS.get(row.get("filing_form"))
        if kind is None:
            continue
        key = end.isoformat()
        year, focus = row.get("fy"), row.get("fp")
        quarter = {"FY": 4, "Q1": 1, "Q2": 2, "Q3": 3}.get(focus)
        if (_FORMS.get(row.get("form")) != kind
                or type(year) is not int or not 1900 <= year <= 2200
                or quarter is None
                or (kind == "annual") != (focus == "FY")):
            invalid.add(key)
            continue
        candidates[key].add((cik, year, quarter, kind))
        accessions[key].add(accession)

    identities: dict[str, dict] = {}
    for end, choices in candidates.items():
        if end in invalid or len(choices) != 1:
            continue
        _, year, quarter, kind = next(iter(choices))
        identities[end] = {"fiscal_year": year, "fiscal_quarter": quarter,
                           "period_kind": kind, "accessions": sorted(accessions[end]),
                           "basis": BASIS}

    # A calendar transition can repeat a fiscal name at different exact ends.
    # Withhold both names so consumers keyed by labels cannot merge those cells.
    names: dict[tuple, list[str]] = defaultdict(list)
    for end, identity in identities.items():
        names[(identity["fiscal_year"], identity["fiscal_quarter"],
               identity["period_kind"])].append(end)
    for ends in names.values():
        if len(ends) > 1:
            for end in ends:
                del identities[end]
    return dict(sorted(identities.items()))


def load_identities(conn, cik: int, *, end_before: date | None = None) -> dict[str, dict]:
    """Read only distinct bound metadata, once per issuer, with a fixed cap.

    The join includes accession AND issuer; filing-agent accession prefixes are
    not issuer identifiers. No metric/value or full companyfacts rows are read.
    A cap overflow withholds the entire map to preserve conflict detection.
    """
    params: list[object] = [cik]
    cutoff = ""
    if end_before is not None:
        cutoff = " and fi.report_date <= %s"
        params.append(end_before)
    params.append(MAX_IDENTITY_ROWS + 1)
    with conn.cursor() as cursor:
        cursor.execute(
            f"""select distinct f.cik, fi.cik as filing_cik,
                       f.accession, fi.accession as filing_accession,
                       f.end_date, fi.report_date, f.form, fi.form as filing_form,
                       f.fy, f.fp
                from facts f
                join filings fi on fi.accession = f.accession and fi.cik = f.cik
                where f.cik = %s and f.end_date = fi.report_date
                  and fi.form in ('10-K', '10-K/A', '10-Q', '10-Q/A'){cutoff}
                order by fi.report_date, f.accession, f.fy, f.fp
                limit %s""", params)
        columns = [column.name for column in cursor.description]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
    return resolve_identities(rows)


def label(kind: str, end: date | str, identities: Mapping[str, dict]) -> str:
    """An issuer's proven fiscal name, otherwise its unambiguous exact end.

    Annual identity can name a quarter already qualified by the statement
    duration/derivation rules as Q4. It never creates a quarter or annual fact.
    """
    period_end = _date(end)
    if period_end is None or kind not in {"quarter", "annual"}:
        raise ValueError("Fiscal labels require a quarter or annual exact period end")
    identity = identities.get(period_end.isoformat())
    if identity and (kind == "quarter" or identity["period_kind"] == "annual"):
        if kind == "annual":
            return f"FY{identity['fiscal_year']}"
        return f"Q{identity['fiscal_quarter']} {identity['fiscal_year']}"
    return f"{'Quarter' if kind == 'quarter' else 'Year'} ended {period_end.isoformat()}"
