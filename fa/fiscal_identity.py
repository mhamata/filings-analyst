"""Issuer fiscal names proven by a filing's own reporting period.

Companyfacts ``fy``/``fp`` describe the filing, including its comparative facts.
They identify a fact's period only when that fact ends on the same accession's
report date. No year-end-month inference or historical extrapolation belongs
here; ``fa.fiscal`` retains that separate calendar geometry for fixture use.

A filing's own ``fy``/``fp`` can still be wrong (STX's 10-K for the year ended
2025-06-27 says fiscal 2027). Such a name is caught only against the issuer's
other proven names: it is withheld when it disagrees with the sequence that a
strict majority of them share (``out_of_sequence``). The test uses the names
and exact ends alone; it never supplies a replacement name.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from typing import Iterable, Mapping

MAX_IDENTITY_ROWS = 2_000
BASIS = "sec_own_period_focus"
_FORMS = {"10-K": "annual", "10-K/A": "annual",
          "10-Q": "quarter", "10-Q/A": "quarter"}
# A quarter of the mean 365.25-day year is 1461/16 days. Elapsed days are
# rounded to whole quarters with integer arithmetic (half up), so Python and
# the Rust port agree exactly. 52/53-week and 12/16-week calendars stay within
# about 25 days of a multiple of this, far from the 45.7-day rounding edge.
_QUARTER_DAYS_NUMERATOR, _QUARTER_DAYS_DENOMINATOR = 1461, 16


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


_QUARTERS = {"FY": 4, "Q1": 1, "Q2": 2, "Q3": 3}


def _own_period_kind(row: Mapping) -> str | None:
    """The filing's periodic kind when the row is a fact on its own filing's
    report end (same accession, same issuer, a 10-K/10-Q form); else None.

    A None row is a comparative fact or an unmatched source identity and adds
    nothing to any endpoint."""
    end, report = _date(row.get("end_date")), _date(row.get("report_date"))
    cik = _cik(row.get("cik"))
    accession = row.get("accession")
    if (end is None or end != report or cik is None
            or cik != _cik(row.get("filing_cik"))
            or not isinstance(accession, str) or not accession.strip()
            or accession != row.get("filing_accession")):
        return None
    return _FORMS.get(row.get("filing_form"))


def _focus_violation(row: Mapping, kind: str) -> str | None:
    """Why a bound row's fiscal focus is invalid for its filing, or None.

    The checks run in a fixed order and the first failing one names the rule;
    any failure poisons the endpoint."""
    year, focus = row.get("fy"), row.get("fp")
    if _FORMS.get(row.get("form")) != kind:
        return "fact_form_differs_from_filing_form"
    if type(year) is not int or not 1900 <= year <= 2200:
        return "fiscal_year_invalid"
    if _QUARTERS.get(focus) is None:
        return "fiscal_period_invalid"
    if (kind == "annual") != (focus == "FY"):
        return "fiscal_period_contradicts_form"
    return None


class _Scan:
    """Every bound endpoint's candidate names, accessions and invalid rows."""

    def __init__(self, rows: Iterable[Mapping]):
        self.candidates: dict[str, set[tuple]] = defaultdict(set)
        self.accessions: dict[str, set[str]] = defaultdict(set)
        self.invalid: dict[str, list[dict]] = {}
        self.row_cap_exceeded = False
        self.rows_read = 0
        self.unbound_rows = 0
        for index, row in enumerate(rows):
            if index >= MAX_IDENTITY_ROWS:
                self.row_cap_exceeded = True
                return
            self.rows_read += 1
            kind = _own_period_kind(row)
            if kind is None:
                self.unbound_rows += 1
                continue
            key = _date(row.get("end_date")).isoformat()
            violation = _focus_violation(row, kind)
            if violation is not None:
                self.invalid.setdefault(key, []).append({
                    "accession": row.get("accession"), "rule": violation,
                    "form": row.get("form"), "filing_form": row.get("filing_form"),
                    "fy": row.get("fy"), "fp": row.get("fp")})
                continue
            self.candidates[key].add((_cik(row.get("cik")), row.get("fy"),
                                      _QUARTERS[row.get("fp")], kind))
            self.accessions[key].add(row.get("accession"))

    def decide(self) -> tuple[dict[str, dict], dict[str, dict]]:
        """(proven identities by end, withheld ends with their rule)."""
        identities: dict[str, dict] = {}
        withheld: dict[str, dict] = {}
        for end, choices in self.candidates.items():
            if end in self.invalid:
                continue
            if len(choices) != 1:
                withheld[end] = {"rule": "ambiguous", "candidates": [
                    {"fiscal_year": year, "fiscal_quarter": quarter, "period_kind": kind}
                    for _, year, quarter, kind in sorted(choices, key=lambda c: (c[1], c[2], c[3], c[0]))],
                    "accessions": sorted(self.accessions[end])}
                continue
            _, year, quarter, kind = next(iter(choices))
            identities[end] = {"fiscal_year": year, "fiscal_quarter": quarter,
                               "period_kind": kind, "accessions": sorted(self.accessions[end]),
                               "basis": BASIS}
        for end, rows in self.invalid.items():
            withheld[end] = {"rule": "invalid",
                             "rows": sorted(rows, key=lambda row: (str(row["accession"]), row["rule"])),
                             "accessions": sorted(self.accessions.get(end, ()))}

        # A calendar transition can repeat a fiscal name at different exact ends.
        # Withhold both names so consumers keyed by labels cannot merge those cells.
        names: dict[tuple, list[str]] = defaultdict(list)
        for end, identity in identities.items():
            names[(identity["fiscal_year"], identity["fiscal_quarter"],
                   identity["period_kind"])].append(end)
        for (year, quarter, kind), ends in names.items():
            if len(ends) > 1:
                for end in ends:
                    identity = identities.pop(end)
                    withheld[end] = {"rule": "repeated_name",
                                     "name": {"fiscal_year": year, "fiscal_quarter": quarter,
                                              "period_kind": kind},
                                     "ends": sorted(ends), "accessions": identity["accessions"]}

        # A name that contradicts the issuer's own naming sequence is withheld.
        # Only names that survived the rules above count as evidence: a
        # withheld name is unproven and cannot vouch for or against another.
        issuers = {end: next(iter(self.candidates[end]))[0] for end in identities}
        for end, detail in _sequence_conflicts(identities, issuers).items():
            identity = identities.pop(end)
            withheld[end] = {"rule": "out_of_sequence",
                             "name": {"fiscal_year": identity["fiscal_year"],
                                      "fiscal_quarter": identity["fiscal_quarter"],
                                      "period_kind": identity["period_kind"]},
                             **detail, "accessions": identity["accessions"]}
        return dict(sorted(identities.items())), dict(sorted(withheld.items()))


def _quarters_between(earlier: str, later: str) -> int:
    """Whole quarters from one exact end to a later one (days / 91.3125,
    rounded half up)."""
    days = (date.fromisoformat(later) - date.fromisoformat(earlier)).days
    return ((2 * _QUARTER_DAYS_DENOMINATOR * days + _QUARTER_DAYS_NUMERATOR)
            // (2 * _QUARTER_DAYS_NUMERATOR))


def _sequence_conflicts(identities: Mapping[str, dict], issuers: Mapping[str, int]) -> dict[str, dict]:
    """Proven names that contradict their issuer's naming sequence, with why.

    Per issuer, each name's position in fiscal quarters (year × 4 + quarter,
    a fiscal year counting as its fourth quarter) minus the whole quarters
    elapsed since the issuer's earliest proven end is its sequence offset.
    Names that follow one consistent calendar share one offset. When a strict
    majority of the issuer's proven names share an offset, every name with a
    different offset is withheld: two or more independent filings that agree
    with each other prove it wrong. Without a strict majority nothing proves
    which names are wrong, so every name of that issuer is withheld.

    A genuine fiscal-calendar change also moves the offset. The names alone
    cannot tell it from an error, so the minority side (or, without a
    majority, every name) is withheld as well; it is never renamed.
    """
    by_issuer: dict[int, list[str]] = defaultdict(list)
    for end in sorted(identities):
        by_issuer[issuers[end]].append(end)
    conflicts: dict[str, dict] = {}
    for ends in by_issuer.values():
        positions = {end: _quarters_between(ends[0], end) for end in ends}
        offsets = {end: (identities[end]["fiscal_year"] * 4 + identities[end]["fiscal_quarter"] - 1)
                   - positions[end] for end in ends}
        counts = Counter(offsets.values())
        majority = next((offset for offset, count in counts.items() if 2 * count > len(ends)), None)
        for end in ends:
            if majority is not None and offsets[end] == majority:
                continue
            detail: dict = {"proven_ends": len(ends),
                            "agreeing_ends": counts[majority] if majority is not None else max(counts.values()),
                            "majority": majority is not None, "sequence_name": None}
            if majority is not None:
                # Diagnostic only: where the majority's sequence places this
                # end. It is never used as a label.
                ordinal = majority + positions[end]
                detail["sequence_name"] = {"fiscal_year": ordinal // 4, "fiscal_quarter": ordinal % 4 + 1}
            conflicts[end] = detail
    return conflicts


def resolve_identities(rows: Iterable[Mapping]) -> dict[str, dict]:
    """Resolve distinct own-period metadata, withholding ambiguous endpoints.

    Expected fields are ``cik``, ``filing_cik``, ``accession``,
    ``filing_accession``, ``end_date``, ``report_date``, ``form``,
    ``filing_form``, ``fy`` and ``fp``. Invalid focus metadata on an otherwise
    bound periodic filing poisons that endpoint, including disagreements in
    amendments. Comparative facts and unmatched source identities add nothing.
    A name repeated at two ends, or one that contradicts the naming sequence a
    strict majority of the issuer's other proven names share, is withheld.
    The row cap fails closed, rather than silently dropping later conflicts.
    """
    scan = _Scan(rows)
    if scan.row_cap_exceeded:
        return {}
    return scan.decide()[0]


def explain_identities(rows: Iterable[Mapping]) -> dict:
    """Why each bound endpoint is named or withheld (diagnostic only).

    Runs the same scan and decision as ``resolve_identities`` and returns, per
    exact end that at least one own-period row binds, either ``proven`` with
    the identity ``resolve_identities`` returns, or ``withheld`` with its rule:
    ``invalid`` (a bound row's form or fiscal focus fails a check, named per
    row), ``ambiguous`` (bound rows disagree on the name), ``repeated_name``
    (another end carries the same name), ``out_of_sequence`` (the name
    contradicts the sequence a strict majority of the issuer's other proven
    names share, or no majority exists; ``proven_ends``, ``agreeing_ends``,
    ``majority`` and the diagnostic ``sequence_name`` the majority implies,
    which is never a label) or ``row_cap`` (more than MAX_IDENTITY_ROWS rows,
    so every name is withheld). The rules apply in that order and an end
    reports the first that withholds it. An end that no row binds is absent:
    no own-period filing proves anything about it.
    """
    scan = _Scan(rows)
    identities, withheld = scan.decide()
    ends: dict[str, dict] = {}
    for end, identity in identities.items():
        ends[end] = {"status": "proven", "identity": identity}
    for end, reason in withheld.items():
        ends[end] = {"status": "withheld", **reason}
    if scan.row_cap_exceeded:
        ends = {end: {"status": "withheld", "rule": "row_cap",
                      "rule_if_uncapped": entry.get("rule", "proven")}
                for end, entry in ends.items()}
    return {"row_cap_exceeded": scan.row_cap_exceeded, "rows_read": scan.rows_read,
            "unbound_rows": scan.unbound_rows, "ends": dict(sorted(ends.items()))}


def load_identity_rows(conn, cik: int, *, end_before: date | None = None) -> list[dict]:
    """The bounded distinct own-period metadata rows ``load_identities`` reads."""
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
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def load_identities(conn, cik: int, *, end_before: date | None = None) -> dict[str, dict]:
    """Read only distinct bound metadata, once per issuer, with a fixed cap.

    The join includes accession AND issuer; filing-agent accession prefixes are
    not issuer identifiers. No metric/value or full companyfacts rows are read.
    A cap overflow withholds the entire map to preserve conflict detection.
    """
    return resolve_identities(load_identity_rows(conn, cik, end_before=end_before))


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
