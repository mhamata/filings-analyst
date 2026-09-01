"""The console's active symbol drives every pane, like a trading terminal."""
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
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.queries: list[tuple[str, tuple]] = []

    def execute(self, query, params=None):
        self.queries.append((query, params))
        return self

    def fetchall(self):
        return list(self.rows)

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


def test_console_views_are_recorded_for_the_watcher(monkeypatch):
    connection = _RecordingConnection()
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    pipeline.record_console_view("gold")

    query, params = connection.queries[0]
    assert "console.view" in query
    assert params == ("GOLD",)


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
