import pytest

from fa import pipeline


class _Connection:
    def __init__(self):
        self.executions = []
        self.committed = False
        self.closed = False

    def execute(self, query, params=None):
        self.executions.append((" ".join(query.split()), params))
        return self

    def commit(self):
        self.committed = True

    def close(self):
        self.closed = True


def test_negative_rating_persists_bounded_reason_and_comment(monkeypatch):
    connection = _Connection()
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    stored = pipeline.rate(
        42,
        -1,
        reason="missing_or_wrong_source",
        comment="The citation opens the wrong filing.",
    )

    assert stored is True
    assert connection.executions[0][1] == (
        42,
        -1,
        "missing_or_wrong_source",
        "The citation opens the wrong filing.",
    )
    assert connection.committed is True
    assert connection.closed is True


def test_positive_rating_discards_negative_feedback_detail(monkeypatch):
    connection = _Connection()
    monkeypatch.setattr(pipeline.db, "connect", lambda: connection)

    stored = pipeline.rate(42, 1, reason="incorrect", comment="stale detail")

    assert stored is True
    assert connection.executions[0][1] == (42, 1, None, None)


def test_rating_rejects_unknown_values_reasons_and_oversized_comments():
    with pytest.raises(ValueError, match="-1 or 1"):
        pipeline.rate(42, 0)

    with pytest.raises(ValueError, match="unsupported"):
        pipeline.rate(42, -1, reason="surprise")

    with pytest.raises(ValueError, match="1,000"):
        pipeline.rate(42, -1, comment="x" * 1_001)


def test_rating_reports_database_failure_without_raising(monkeypatch):
    monkeypatch.setattr(
        pipeline.db, "connect", lambda: (_ for _ in ()).throw(RuntimeError("offline"))
    )

    assert pipeline.rate(42, -1, reason="incorrect") is False
