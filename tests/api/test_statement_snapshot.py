"""Lean consumers retain the Financials engine and evidence without its extras."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from api import runtime
from api.services import financials
from fa import analytics, statement_coverage, statements


@pytest.fixture
def coverage_clock(monkeypatch):
    # Snapshot equality controls use one observation time. A separate test
    # advances it and checks that only the newly observed coverage clock moves.
    class ObservationClock(datetime):
        current = datetime(2026, 9, 8, 12, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz=None):
            return cls.current.astimezone(tz) if tz is not None else cls.current

    monkeypatch.setattr(statement_coverage, "datetime", ObservationClock)
    return ObservationClock


@pytest.fixture
def built():
    rows = json.loads((Path(__file__).parents[1] / "fixtures" / "apple_facts.json").read_text())
    for row in rows:
        for key in ("start_date", "end_date", "filed"):
            row[key] = date.fromisoformat(row[key]) if row[key] else None
    return {kind: statements.build_from_rows(rows, kind, financials.HORIZON, cik=320193, year_end_month=9)
            for kind in statements.STATEMENTS}


@pytest.fixture
def live(monkeypatch, built, coverage_clock):
    class Connection:
        def __init__(self):
            self.queries = []
            self.closed = False

        def execute(self, sql, parameters=None):
            self.queries.append((sql, parameters))
            return self

        def fetchone(self):
            return ("0930",)

        def fetchall(self):
            # The existing statement reader now also observes indexed original
            # coverage in this same read-only snapshot. This generated row is
            # explicit source-shaped coverage, not a claim of corpus access.
            assert self.queries[-1] == (statement_coverage.INDEXED_ORIGINALS_SQL, (320193,))
            return [("0000320193-26-000073", "10-Q", date(2026, 6, 27), date(2026, 7, 31))]

        def close(self):
            self.closed = True

    connections, engine_calls = [], []

    def connect():
        connection = Connection()
        connections.append(connection)
        return connection

    def build(conn, cik, kinds, horizon, **options):
        engine_calls.append((conn, cik, kinds, horizon, options))
        return built

    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.RuntimeStatus(
        runtime.AppMode.LIVE, runtime.AppMode.LIVE, runtime.Availability.HEALTHY, "LIVE", "ready", False))
    monkeypatch.setattr(financials.db, "connect", connect)
    monkeypatch.setattr(financials.facts, "lookup_company", lambda conn, ticker: (320193, "Apple Inc.", ticker))
    monkeypatch.setattr(statements, "build_statements", build)
    monkeypatch.setattr(financials, "_disclosure_blocks", lambda *_: [])
    return connections, engine_calls


def test_snapshot_skips_disclosure_queries_extraction_and_trailing_presentation(monkeypatch, live):
    def forbidden(*args, **kwargs):
        pytest.fail("The lean snapshot performed full Financials presentation work")
    for name in ("_disclosure_blocks", "_disclosures", "_with_trailing_statements"):
        monkeypatch.setattr(financials, name, forbidden)
    data = financials.statement_snapshot("aapl")
    assert (data.ticker, data.cik, data.is_synthetic, len(data.statements),
            bool(data.calculations), bool(data.citations), data.disclosed_tables,
            data.ttm_statements, data.ttm_calculations) == (
        "AAPL", 320193, False, 3, True, True, [], [], [])


def test_snapshot_uses_one_read_only_bounded_statement_load_and_closes_it(live):
    financials.statement_snapshot("AAPL")
    connections, calls = live
    assert (len(connections), connections[0].closed, connections[0].queries, calls) == (
        1, True, [("set transaction read only", None), ("set local statement_timeout = '8s'", None),
                  ("select fiscal_year_end from companies where cik = %s", (320193,)),
                  (statement_coverage.INDEXED_ORIGINALS_SQL, (320193,))],
        [(connections[0], 320193, list(statements.STATEMENTS), financials.HORIZON, {"year_end_month": 9})])


def test_full_financials_and_lean_snapshot_share_exact_core_values_and_evidence(live):
    snapshot = financials.statement_snapshot("AAPL")
    full = financials.financials_view("AAPL")
    full_sources = {str(citation.n): citation for citation in full.citations}
    assert (snapshot.statements, snapshot.calculations,
            [full_sources[str(citation.n)] for citation in snapshot.citations]) == (
        full.statements, full.calculations, snapshot.citations)


def test_full_financials_still_requests_disclosures_and_builds_trailing_columns(monkeypatch, live):
    requests = []
    def blocks(conn, cik):
        requests.append(cik)
        return []
    monkeypatch.setattr(financials, "_disclosure_blocks", blocks)
    full = financials.financials_view("AAPL")
    assert (requests, [table.statement for table in full.ttm_statements], bool(full.ttm_calculations)) == (
        [320193], ["income", "balance", "cash_flow"], True)


def test_lean_notes_do_not_claim_disclosures_were_queried_and_unavailable(live):
    snapshot = financials.statement_snapshot("AAPL")
    full = financials.financials_view("AAPL")
    note = "Segment and operating-metric tables are unavailable in the readable filing passages for this company."
    assert (note in snapshot.notes, note in full.notes,
            any("Annual + TTM shows" in value for value in snapshot.notes)) == (False, True, False)


def test_snapshot_calculations_recompute_from_the_complete_public_source_graph(live):
    snapshot = financials.statement_snapshot("AAPL")
    sources = {str(citation.n): citation for citation in snapshot.citations}
    values = {identifier: citation.value for identifier, citation in sources.items()}
    missing = {identifier for citation in snapshot.citations for identifier in citation.inputs or [] if identifier not in sources}
    assert (len(sources) == len(snapshot.citations), missing,
            all(analytics.recompute(item.model_dump(), values) == pytest.approx(item.value)
                for item in snapshot.calculations)) == (True, set(), True)


def test_snapshot_preserves_a_derived_quarters_filed_inputs_and_exact_source_period(live):
    snapshot = financials.statement_snapshot("AAPL")
    income = next(table for table in snapshot.statements if table.statement == "income")
    revenue = next(line for line in income.lines if line.key == "revenue")
    fourth = revenue.cells["Q:2025-09-27"]
    sources = {str(citation.n): citation for citation in snapshot.citations}
    inputs = [sources[identifier] for identifier in fourth.inputs]
    assert (fourth.derived, fourth.start, fourth.end, fourth.value,
            sources[fourth.evidence_id].inputs, all(source.cik == 320193 for source in inputs)) == (
        True, "2025-06-29", "2025-09-27", inputs[0].value - sum(source.value for source in inputs[1:]), fourth.inputs, True)


def test_repeated_snapshots_do_not_mutate_or_flatten_the_shared_engine_source_tree(live, built):
    original = deepcopy(built)
    first = financials.statement_snapshot("AAPL")
    second = financials.statement_snapshot("AAPL")
    assert (built, second) == (original, first)


def test_snapshot_retains_owned_indexed_coverage_without_promoting_it_to_complete_statements(live):
    snapshot = financials.statement_snapshot("AAPL")
    coverage = snapshot.statement_coverage.model_dump(mode="json")
    assert (coverage["ticker"], coverage["cik"], coverage["status"],
            coverage["indexed_originals"], coverage["periods"]) == (
        "AAPL", 320193, "no_observed_gap",
        [{"accession": "0000320193-26-000073", "form": "10-Q", "report_date": "2026-06-27", "filed": "2026-07-31"}],
        [{"scope": scope, "latest_period_end": "2026-06-27", "newer_indexed_accessions": []}
         for scope in ("income", "balance", "cash_flow")])
    assert "does not establish complete" in coverage["note"]
    assert all(citation.evidence_span["statement_coverage"] == coverage for citation in snapshot.citations)


def test_a_fresh_coverage_clock_changes_only_the_new_observation_and_preserves_the_old_snapshot(live, coverage_clock):
    first = financials.statement_snapshot("AAPL")
    original = first.model_dump(mode="json")
    coverage_clock.current += timedelta(minutes=1)
    second = financials.statement_snapshot("AAPL").model_dump(mode="json")
    expected = deepcopy(original)
    expected["statement_coverage"]["checked_at"] = "2026-09-08T12:01:00Z"
    for citation in expected["citations"]:
        citation["evidence_span"]["statement_coverage"]["checked_at"] = "2026-09-08T12:01:00Z"
    assert (first.model_dump(mode="json"), second) == (original, expected)


@pytest.mark.parametrize("mode", [runtime.AppMode.DEMO, runtime.AppMode.AUTO])
def test_demo_or_auto_fallback_snapshot_is_synthetic_and_never_reads_live_sources(monkeypatch, mode):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.resolve_runtime_status(mode, None))
    monkeypatch.setattr(financials.db, "connect", lambda: pytest.fail("Synthetic mode queried live sources"))
    data = financials.statement_snapshot("MSFT")
    assert (data.ticker, data.cik, data.is_synthetic, data.source,
            {citation.url for citation in data.citations}, data.ttm_statements, data.disclosed_tables) == (
        "MSFT", 789019, True, "DEMO · SYNTHETIC", {None}, [], [])


def test_live_unavailable_cannot_query_or_fall_back_to_synthetic_figures(monkeypatch):
    monkeypatch.setattr(runtime, "runtime_status", lambda: runtime.resolve_runtime_status(runtime.AppMode.LIVE, None))
    monkeypatch.setattr(financials.db, "connect", lambda: pytest.fail("Unavailable mode queried live sources"))
    monkeypatch.setattr(financials, "_demo_tables", lambda *_: pytest.fail("Live mode used synthetic statements"))
    with pytest.raises(runtime.DataUnavailable, match="Live financial statements are unavailable"):
        financials.statement_snapshot("AAPL")


def test_live_read_failure_is_sanitized_and_the_connection_is_closed(monkeypatch, live):
    def failed(*args):
        raise RuntimeError("private database details")
    monkeypatch.setattr(financials.facts, "lookup_company", failed)
    with pytest.raises(runtime.DataUnavailable, match="Financial statements could not be read") as error:
        financials.statement_snapshot("AAPL")
    assert (live[0][0].closed, "private database details" in str(error.value)) == (True, False)


def test_missing_live_company_remains_a_lookup_error_and_closes_the_connection(monkeypatch, live):
    monkeypatch.setattr(financials.facts, "lookup_company", lambda *_: None)
    with pytest.raises(LookupError, match="not available in the filing database"):
        financials.statement_snapshot("ZZZZ")
    assert live[0][0].closed is True


def test_snapshot_uses_the_existing_ticker_normalization_before_resolving_sources(monkeypatch, live):
    requested = []
    def lookup(conn, ticker):
        requested.append(ticker)
        return 320193, "Apple Inc.", ticker
    monkeypatch.setattr(financials.facts, "lookup_company", lookup)
    data = financials.statement_snapshot(" aapl ")
    # Input-shape validation remains in API routes; the shared service keeps
    # the existing normalization instead of adding a second scope convention.
    assert (data.ticker, requested) == ("AAPL", ["AAPL"])
