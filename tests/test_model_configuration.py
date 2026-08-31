"""Provider clients inherit the configured bounded retry contract."""
from __future__ import annotations

from fa import graph


def test_chat_model_uses_the_configured_timeout_and_retry_budget(monkeypatch) -> None:
    captured = {}

    def fake_model(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(graph, "ChatOpenAI", fake_model)

    graph._model()

    assert (
        captured["timeout"],
        captured["max_retries"],
    ) == (
        graph.settings.model_request_timeout_seconds,
        graph.settings.model_max_retries,
    )
