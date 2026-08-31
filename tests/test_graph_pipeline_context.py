from fa import pipeline


class _Graph:
    def __init__(self):
        self.state = None

    def stream(self, state, config, stream_mode):
        self.state = state
        yield "updates", {"finish": {
            "answer": "grounded", "route": "narrative", "citations": [],
            "selected_accessions": ["exact-accession"]}}


def test_pipeline_passes_selected_ticker_as_non_secret_graph_context(monkeypatch):
    compiled = _Graph()
    monkeypatch.setattr(pipeline, "_effective_key", lambda key: "test-key")
    monkeypatch.setattr(pipeline, "_get_graph", lambda: compiled)
    monkeypatch.setattr(
        pipeline, "_reserve_question",
        lambda *args, **kwargs: pipeline._Reservation(True))
    monkeypatch.setattr(pipeline, "_record_usage", lambda *args, **kwargs: None)
    monkeypatch.setattr(pipeline, "_log_query", lambda *args: None)

    result = pipeline.answer(
        "What changed?", session_id="session", context_ticker="AAPL")

    assert (compiled.state["context_ticker"], result["selected_accessions"]) == (
        "AAPL", ["exact-accession"])
