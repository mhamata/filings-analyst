"""Ingestion accounting and ticker identity behavior without external services."""
from __future__ import annotations

from types import SimpleNamespace

from fa import facts, ingest


class _Cursor:
    def __init__(self, *, rowcount: int = 0, row=None):
        self.rowcount = rowcount
        self.row = row
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def executemany(self, statement, rows):
        self.executed.append((statement, list(rows)))

    def execute(self, statement, params):
        self.executed.append((statement, params))

    def fetchone(self):
        return self.row


class _CursorConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.commits = 0

    def cursor(self):
        return self._cursor

    def commit(self):
        self.commits += 1


def test_load_companyfacts_reports_only_rows_the_database_inserted():
    cursor = _Cursor(rowcount=1)
    connection = _CursorConnection(cursor)
    client = SimpleNamespace(companyfacts=lambda _cik: {
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {"val": 10, "end": "2026-03-31", "accn": "one"},
                            {"val": 10, "end": "2026-03-31", "accn": "one"},
                        ]
                    }
                }
            }
        }
    })

    inserted = facts.load_companyfacts(connection, client, 42)

    assert inserted == 1
    assert len(cursor.executed[0][1]) == 2
    assert connection.commits == 1


class _RegisterConnection:
    def __init__(self, rowcounts):
        self.rowcounts = iter(rowcounts)
        self.commits = 0
        self.calls = []

    def execute(self, statement, params):
        self.calls.append((" ".join(statement.split()), params))
        if statement.lstrip().startswith("update filings"):
            return SimpleNamespace(rowcount=1)
        return SimpleNamespace(rowcount=next(self.rowcounts))

    def commit(self):
        self.commits += 1


def test_register_filings_counts_inserts_not_filings_seen():
    filings = [
        {
            "accession": "one", "form": "10-Q", "filing_date": "2026-01-01",
            "report_date": "2025-12-31", "items": "", "primary_doc": "one.htm",
        },
        {
            "accession": "two", "form": "10-Q", "filing_date": "2026-04-01",
            "report_date": "2026-03-31", "items": "", "primary_doc": "two.htm",
        },
    ]
    client = SimpleNamespace(iter_filings=lambda *_args, **_kwargs: iter(filings))
    connection = _RegisterConnection([1, 0])

    registered = ingest.register_filings(connection, client, 42, "2025-01-01")

    assert registered == 1
    assert connection.commits == 1


def test_register_filings_backfills_only_an_exact_sec_acceptance_time():
    acceptance = "2026-04-01T20:03:02+00:00"
    filings = [
        {
            "accession": "existing", "form": "10-Q", "filing_date": "2026-04-01",
            "report_date": "2026-03-31", "items": "", "primary_doc": "q.htm",
            "acceptance_datetime": acceptance,
        }
    ]
    client = SimpleNamespace(iter_filings=lambda *_args, **_kwargs: iter(filings))
    connection = _RegisterConnection([0])

    registered = ingest.register_filings(connection, client, 42, "2025-01-01")

    assert registered == 0
    assert connection.calls[1][1] == (acceptance, "existing")
    assert "acceptance_datetime is null" in connection.calls[1][0]


class _RecordingConnection:
    def __init__(self):
        self.calls = []

    def execute(self, statement, params):
        self.calls.append((" ".join(statement.split()), params))
        return SimpleNamespace(rowcount=1)


def test_upsert_company_refreshes_fiscal_year_end_and_registers_alias():
    connection = _RecordingConnection()

    ingest.upsert_company(connection, 42, " brk.b ", "Berkshire", "1231")

    company_sql, company_params = connection.calls[0]
    alias_sql, alias_params = connection.calls[1]
    assert "fiscal_year_end = excluded.fiscal_year_end" in company_sql
    assert "ticker = excluded.ticker" not in company_sql
    assert company_params == (42, "BRK.B", "Berkshire", "1231")
    assert "insert into company_tickers" in alias_sql
    assert alias_params == ("BRK.B", 42, "BRK.B", 42)


def test_lookup_company_resolves_a_normalized_alias():
    cursor = _Cursor(row=(42, "Alphabet Inc.", "GOOG"))
    connection = _CursorConnection(cursor)

    company = facts.lookup_company(connection, " googl ")

    assert company == (42, "Alphabet Inc.", "GOOG")
    _statement, params = cursor.executed[0]
    assert params == ("GOOGL", "GOOGL", "GOOGL")
