"""An answer's cost prices cached input, output, and web searches separately."""
from fa import pipeline


def _prices(monkeypatch, **overrides):
    values = {"gen_model": "gpt-5.4", "fast_model": "gpt-5.4-mini",
              "gen_input_cost_per_million_tokens": 2.5, "gen_output_cost_per_million_tokens": 15.0,
              "gen_cached_input_cost_per_million_tokens": 0.25,
              "fast_input_cost_per_million_tokens": 0.75, "fast_output_cost_per_million_tokens": 4.5,
              "fast_cached_input_cost_per_million_tokens": 0.075, "web_search_cost_per_call_usd": 0.01}
    values.update(overrides)
    import dataclasses
    monkeypatch.setattr(pipeline, "settings", dataclasses.replace(pipeline.settings, **values))


def test_cached_input_is_billed_at_the_cached_price(monkeypatch):
    _prices(monkeypatch)
    usage = {"total_tokens": 20_000, "models": {"gpt-5.4-2026-03-05": {
        "input_tokens": 10_000, "cached_tokens": 8_000, "output_tokens": 1_000}}}
    cost, complete = pipeline._usage_cost(usage)
    assert complete
    expected = (2_000 * 2.5 + 8_000 * 0.25 + 1_000 * 15.0) / 1_000_000
    assert abs(cost - expected) < 1e-12


def test_web_search_calls_add_their_per_call_price(monkeypatch):
    _prices(monkeypatch)
    usage = {"total_tokens": 1_000, "web_search_calls": 3,
             "models": {"gpt-5.4": {"input_tokens": 1_000, "output_tokens": 0, "cached_tokens": 0}}}
    cost, complete = pipeline._usage_cost(usage)
    assert complete and abs(cost - (1_000 * 2.5 / 1_000_000 + 0.03)) < 1e-12


def test_an_unpriced_search_or_model_leaves_the_cost_unknown(monkeypatch):
    _prices(monkeypatch, web_search_cost_per_call_usd=0.0)
    usage = {"total_tokens": 1_000, "web_search_calls": 1,
             "models": {"gpt-5.4": {"input_tokens": 1_000, "output_tokens": 0}}}
    assert pipeline._usage_cost(usage) == (None, False)
    _prices(monkeypatch)
    assert pipeline._usage_cost({"total_tokens": 10, "models": {"claude-x": {"input_tokens": 10, "output_tokens": 0}}}) == (None, False)


def test_a_zero_cached_price_means_the_input_price(monkeypatch):
    _prices(monkeypatch, gen_cached_input_cost_per_million_tokens=0.0)
    assert pipeline._model_prices("gpt-5.4-2026-03-05") == (2.5, 15.0, 2.5)
    assert pipeline._model_prices("gpt-5.4-mini-2026-03-17") == (0.75, 4.5, 0.075)


def test_outside_usage_joins_the_answer(monkeypatch):
    usage = {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110, "models": {}}
    pipeline.add_model_usage(usage, "gpt-5.4", input_tokens=18_000, output_tokens=1_200, web_search_calls=3)
    assert usage["input_tokens"] == 18_100 and usage["web_search_calls"] == 3
    assert usage["models"]["gpt-5.4"]["output_tokens"] == 1_200
