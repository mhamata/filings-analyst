"""The console's active symbol drives every pane, like a trading terminal."""
from datetime import date

from fa import pipeline, watcher
from ui import data


def test_example_questions_follow_the_active_symbol(monkeypatch):
    monkeypatch.setattr(data, "company_name", lambda ticker: "Gold.com, Inc.")

    questions = data.example_questions("GOLD")

    assert all("NVIDIA" not in question for question in questions)
    assert any("Gold.com's revenue" in question for question in questions)
    assert any("risk factors Gold.com lists" in question for question in questions)
    assert "Should I buy GOLD before earnings?" in questions


class _RecordingConnection:
    def __init__(self, rows=(), one=None):
        self.rows = list(rows)
        self.one = one
        self.queries: list[tuple[str, tuple]] = []

    def execute(self, query, params=None):
        self.queries.append((query, params))
        return self

    def fetchall(self):
        return list(self.rows)

    def fetchone(self):
        return self.one

    def commit(self):
        return None

    def close(self):
        return None


def test_recent_filings_scope_to_the_console_symbol(monkeypatch):
    connection = _RecordingConnection()
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    pipeline.recent_filings(ticker="gold")

    query, params = connection.queries[0]
    assert "ct.ticker = %s" in query
    assert params[0] == "GOLD"


def test_fact_movements_brief_states_direction_and_periods():
    from fa import graph

    payload = {"per_company": [{"ticker": "F", "results": [
        {"metric": "revenue", "value": 43253000000, "unit": "USD",
         "end": "2026-03-31"},
        {"metric": "revenue", "value": 47200000000, "unit": "USD",
         "end": "2025-12-31"},
    ]}]}

    brief = graph._fact_movements(payload)

    assert "F revenue" in brief
    assert "down 8.4% vs prior period ending 2025-12-31" in brief
    assert graph._fact_movements(None) == ""


def test_website_domain_is_extracted_as_a_bare_host():
    from fa import ingest

    assert ingest.website_domain({"website": "https://www.gold.com/"}) == "gold.com"
    assert ingest.website_domain({"investorWebsite": "ir.gold.com"}) == "ir.gold.com"
    assert ingest.website_domain({}) is None


def test_background_ratings_are_recorded(monkeypatch):
    connection = _RecordingConnection()
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    pipeline.record_background_rating(41, -1)

    query, params = connection.queries[0]
    assert "web_background.rating" in query
    assert params[0] == "41"


def test_console_views_are_recorded_for_the_watcher(monkeypatch):
    connection = _RecordingConnection()
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    pipeline.record_console_view("gold")

    query, params = connection.queries[0]
    assert "console.view" in query
    assert params == ("GOLD",)


def test_ingested_coverage_reports_the_real_span(monkeypatch):
    """A company public for two years says two years, never the window."""
    connection = _RecordingConnection(
        one=(22, date(2023, 9, 15), date(2026, 8, 3)))
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    coverage = pipeline.ingested_coverage("gold")

    assert coverage["filings"] == 22
    assert coverage["years"] == 2.9
    assert coverage["oldest"] == date(2023, 9, 15)


def test_ingested_coverage_is_none_before_ingestion(monkeypatch):
    connection = _RecordingConnection(one=(0, None, None))
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    assert pipeline.ingested_coverage("NEWCO") is None


def test_metric_series_requests_three_years_of_quarters(monkeypatch):
    captured = {}

    def fake_series(conn, cik, column, n):
        captured["n"] = n
        return []

    monkeypatch.setattr(pipeline.db, "connect", lambda: _RecordingConnection())
    monkeypatch.setattr(
        pipeline.facts, "lookup_company", lambda conn, ticker: (1, "X", "X"))
    monkeypatch.setattr(pipeline, "_series", fake_series)

    pipeline.metric_series("X", "revenue")

    assert captured["n"] == 12


class _WatcherConnection:
    def __init__(self, companies, viewed):
        self.companies = companies
        self.viewed = viewed

    def execute(self, query, params=None):
        rows = (self.viewed if "console.view" in query else self.companies)

        class _Result(list):
            def fetchall(self):
                return list(self)

        return _Result(rows)

    def close(self):
        return None


def test_watcher_refreshes_only_recently_viewed_symbols():
    connection = _WatcherConnection(
        companies=[(1, "AAPL"), (2, "GOLD"), (3, "TSLA")],
        viewed=[("GOLD",)],
    )

    assert watcher._watched_companies(connection, 7) == [(2, "GOLD")]


def test_watcher_falls_back_to_everything_without_view_telemetry():
    connection = _WatcherConnection(
        companies=[(1, "AAPL"), (2, "GOLD")],
        viewed=[],
    )

    assert watcher._watched_companies(connection, 7) == [(1, "AAPL"), (2, "GOLD")]
