"""Repeated benchmark runs retain each trial and report variance."""
from eval.run_experiments import summarize_runs


def test_repeated_run_summary_aggregates_ratios_and_numeric_variance():
    runs = [
        {"rows": [{
            "config": "pipeline_graph", "kind": "orchestration",
            "numeric_acc": "60/68", "p50_latency_ms": 1000,
        }]},
        {"rows": [{
            "config": "pipeline_graph", "kind": "orchestration",
            "numeric_acc": "62/68", "p50_latency_ms": 1200,
        }]},
    ]

    summary = summarize_runs(runs)[0]

    assert summary["runs"] == 2
    assert summary["metrics"]["numeric_acc"]["total"] == "122/136"
    assert summary["metrics"]["numeric_acc"]["mean_rate"] == 0.8971
    assert summary["metrics"]["p50_latency_ms"]["mean"] == 1100
    assert summary["metrics"]["p50_latency_ms"]["stdev"] > 0
