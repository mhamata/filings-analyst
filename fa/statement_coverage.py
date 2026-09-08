"""Observed statement periods versus indexed original filings, without refresh.

This is a period comparison, not a claim that every statement line is available
or that the local corpus contains the publisher's newest filing.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
import re

SCOPES = ("income", "balance", "cash_flow", "headline")
NOTE = ("This compares observed financial periods with the latest locally indexed original 10-K and 10-Q. "
        "No observed gap does not establish complete line items or current publisher coverage. "
        "Unknown dates remain unassessed; financial values and their source periods are unchanged.")
INDEXED_ORIGINALS_SQL = """
select distinct on (f.form) f.accession, f.form, f.report_date, f.filing_date
from filings f
where f.cik = %s and f.form in ('10-K', '10-Q') and f.status = 'ingested'
  and exists (
    select 1 from documents d join chunks ch on ch.document_id = d.id
    where d.accession = f.accession and d.filename = f.primary_doc
      and ch.accession = f.accession and ch.cik = f.cik
      and ch.form = f.form and btrim(ch.content) <> ''
  )
order by f.form, f.filing_date desc nulls first, f.accession desc
limit 2
"""


def exact_date(value) -> str | None:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    if not isinstance(value, str):
        return None
    try:
        result = date.fromisoformat(value).isoformat()
        return result if result == value else None
    except ValueError:
        return None


def build_statement_coverage(ticker: str, cik: int, period_ends: dict, indexed_originals: list,
                             *, checked_at: datetime | None = None) -> dict:
    """Pure comparison of each selected scope; no cross-statement promotion."""
    if not isinstance(cik, int) or isinstance(cik, bool) or cik <= 0 or not isinstance(ticker, str) or not re.fullmatch(r'[A-Z0-9][A-Z0-9.-]{0,11}', ticker):
        raise ValueError("Coverage requires its exact issuer identity.")
    if not period_ends or any(scope not in SCOPES for scope in period_ends):
        raise ValueError("Coverage requires explicit financial scopes.")
    if len(indexed_originals) > 2 or len({row['form'] for row in indexed_originals}) != len(indexed_originals):
        raise ValueError("Coverage accepts at most one indexed original per exact form.")
    originals = []
    for row in indexed_originals:
        if row['form'] not in ('10-K', '10-Q'):
            raise ValueError("Amendments do not substitute for indexed originals.")
        if not isinstance(row['accession'], str) or not re.fullmatch(r'\d{10}-\d{2}-\d{6}', row['accession']):
            raise ValueError("Coverage retains the exact indexed accession.")
        originals.append({'accession': row['accession'], 'form': row['form'],
                          'report_date': exact_date(row.get('report_date')), 'filed': exact_date(row.get('filed'))})
    if len({row['accession'] for row in originals}) != len(originals):
        raise ValueError("Indexed originals have distinct accessions.")
    periods = [{'scope': scope, 'latest_period_end': exact_date(end),
                'newer_indexed_accessions': [row['accession'] for row in originals
                    if exact_date(end) and row['report_date'] and row['report_date'] > exact_date(end)]}
               for scope, end in period_ends.items()]
    status = ('indexed_ahead' if any(row['newer_indexed_accessions'] for row in periods) else
              'no_observed_gap' if originals and all(row['report_date'] for row in originals)
                  and all(row['latest_period_end'] for row in periods) else 'unassessed')
    clock = checked_at or datetime.now(timezone.utc)
    if clock.tzinfo is None or clock.utcoffset() is None:
        raise ValueError("Coverage observation requires an aware clock.")
    return {'schema_version': 1, 'ticker': ticker, 'cik': cik,
            'checked_at': clock.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z'), 'indexed_originals': originals,
            'periods': periods, 'status': status, 'note': NOTE}


def read_statement_coverage(connection, ticker: str, cik: int, period_ends: dict) -> dict:
    """Use the caller's existing snapshot; never connect, bootstrap or refresh."""
    rows = connection.execute(INDEXED_ORIGINALS_SQL, (cik,)).fetchall()
    originals = [dict(zip(('accession', 'form', 'report_date', 'filed'), row)) for row in rows]
    return build_statement_coverage(ticker, cik, period_ends, originals)
