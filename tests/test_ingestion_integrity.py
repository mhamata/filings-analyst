"""Ingestion accounting and ticker identity behavior without external services."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from langchain_core.documents import Document

from fa import facts, ingest
from tests.ingestion_helpers import fake_budget
from fa.ingestion_budget import IngestionBudget, IngestionBudgetExceeded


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

    def execute(self, statement, params):
        assert "insert into corpus_versions" in statement
        self.corpus_version_params = params
        return _Cursor(row=(8,))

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
    assert connection.corpus_version_params[0] == "Tier 1 companyfacts ingestion"


class _RegisterConnection:
    def __init__(self, rowcounts):
        self.rowcounts = iter(rowcounts)
        self.commits = 0
        self.calls = []

    def execute(self, statement, params):
        self.calls.append((" ".join(statement.split()), params))
        if statement.lstrip().startswith("insert into corpus_versions"):
            return SimpleNamespace(fetchone=lambda: (9,))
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
    assert any("insert into corpus_versions" in sql for sql, _params in connection.calls)
    assert any("set corpus_version_id" in sql for sql, _params in connection.calls)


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
    assert not any("insert into corpus_versions" in sql for sql, _params in connection.calls)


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
    assert company_params == (42, "BRK.B", "Berkshire", "1231", None)
    assert "insert into company_tickers" in alias_sql
    assert alias_params == ("BRK.B", 42, "BRK.B", 42)


def test_lookup_company_resolves_a_normalized_alias():
    cursor = _Cursor(row=(42, "Alphabet Inc.", "GOOG"))
    connection = _CursorConnection(cursor)

    company = facts.lookup_company(connection, " googl ")

    assert company == (42, "Alphabet Inc.", "GOOG")
    _statement, params = cursor.executed[0]
    assert params == ("GOOGL", "GOOGL", "GOOGL")


class _FilingResult:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class _PreMutationConnection:
    def __init__(self):
        self.calls = []

    def execute(self, statement, params):
        self.calls.append((" ".join(statement.split()), params))
        if len(self.calls) > 1:
            raise AssertionError("corpus mutation happened before validation")
        return _FilingResult(
            (42, "10-Q", date(2026, 8, 1), date(2026, 6, 30),
             "quarterly.htm", "Acme Corp")
        )


class _TwoChunkSplitter:
    def split_filing(self, *_args, **_kwargs):
        return [
            Document(page_content="first", metadata={"header": "first"}),
            Document(page_content="second", metadata={"header": "second"}),
        ]


def test_budget_overflow_stops_before_embedding_or_corpus_mutation(monkeypatch):
    connection = _PreMutationConnection()
    client = SimpleNamespace(document=lambda *_args: "<p>filing</p>")
    embedder = SimpleNamespace(model="text-embedding-3-small", max_retries=0,
                               embed_documents=lambda _texts: pytest.fail("unapproved provider dispatch"))
    budget = IngestionBudget(1, "1", "1", "text-embedding-3-small")

    with pytest.raises(IngestionBudgetExceeded):
        ingest.ingest_filing(connection, client, embedder, _TwoChunkSplitter(),
                             "0000000042-26-000001", budget=budget)

    assert (len(connection.calls), budget.dispatches) == (1, 0)


def test_uncertain_provider_failure_retains_its_reserved_allowance():
    calls = []
    client = SimpleNamespace(document=lambda *_args: "<p>filing</p>")

    def failed_dispatch(_texts):
        calls.append(True)
        raise TimeoutError("uncertain completion")

    embedder = SimpleNamespace(model="text-embedding-3-small", max_retries=0,
                               embed_documents=failed_dispatch)
    # Exactly one dispatch of the two documents: each header/body pair is
    # three tokens with the same tokenizer used by production ingestion.
    texts = ["first\n\nfirst", "second\n\nsecond"]
    from fa.chunking import count_tokens
    budget = IngestionBudget(sum(map(count_tokens, texts)), "1", "1", "text-embedding-3-small")
    with pytest.raises(TimeoutError):
        ingest.ingest_filing(_PreMutationConnection(), client, embedder, _TwoChunkSplitter(), "first", budget=budget)
    with pytest.raises(IngestionBudgetExceeded):
        ingest.ingest_filing(_PreMutationConnection(), client, embedder, _TwoChunkSplitter(), "second", budget=budget)

    assert calls == [True]


def test_ingest_rejects_a_short_embedding_response_before_corpus_mutation(
    monkeypatch,
):
    connection = _PreMutationConnection()
    client = SimpleNamespace(document=lambda *_args: b"<p>filing</p>")
    embedder = SimpleNamespace(
        model="text-embedding-3-small", max_retries=0,
        embed_documents=lambda _texts: [[0.0] * ingest.settings.embed_dim]
    )
    monkeypatch.setattr(ingest, "html_to_text", lambda _html: "filing text")
    monkeypatch.setattr(ingest, "split_items", lambda *_args: ["section"])

    with pytest.raises(
        ingest.IngestionIntegrityError,
        match="different number of vectors than chunks",
    ):
        ingest.ingest_filing(
            connection,
            client,
            embedder,
            _TwoChunkSplitter(),
            "0000000042-26-000001",
            budget=fake_budget(),
        )

    assert len(connection.calls) == 1


@pytest.mark.parametrize(
    ("vector", "message"),
    [
        ([0.0] * 4, "dimension 4"),
        ([0.0] * 1535 + [float("nan")], "non-finite"),
    ],
)
def test_embedding_batch_rejects_invalid_vector_shape_or_values(vector, message):
    documents = [Document(page_content="filing", metadata={})]

    with pytest.raises(ingest.IngestionIntegrityError, match=message):
        ingest._validate_embedding_batch(documents, [vector])


def test_embedding_batch_rejects_an_empty_parsed_filing():
    with pytest.raises(
        ingest.IngestionIntegrityError, match="no indexable chunks"
    ):
        ingest._validate_embedding_batch([], [])
