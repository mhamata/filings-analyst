"""Reproducible release benchmark for retrieval and answer orchestration.

By default this evaluates all 68 numeric, 30 narrative, and 30 unanswerable
golden cases. ``--quick`` selects a deterministic six-case subset of each set.
Every invocation writes a new timestamped artifact and updates a small latest
pointer; an existing artifact is never replaced without ``--overwrite``.
"""
from __future__ import annotations

import argparse
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

from eval.datasets import GOLDEN_DIR, SEED, GoldenSets, load_golden_sets
from eval.metrics import mrr, ndcg_at_k, numeric_evidence_details, recall_at_k
from eval.provenance import (
    BenchmarkArtifact,
    benchmark_configuration,
    default_artifact_path,
    run_metadata,
)

RESULTS_DIR = GOLDEN_DIR / "results"
REPOSITORY = GOLDEN_DIR.parent

ABSTAIN_MARKERS = (
    "not in", "does not", "do not", "cannot", "not available",
    "not disclosed", "not contain", "not include", "no tagged",
    "unavailable", "missing", "can't", "not able", "outside",
)


def _abstained(result: dict) -> bool:
    if result.get("route") == "out_of_scope":
        return True
    lowered = result.get("answer", "").lower()
    return any(marker in lowered for marker in ABSTAIN_MARKERS)


def _unanswerable_match(result: dict, golden: dict) -> bool:
    """Grade the explicit behavior contract on an unanswerable case."""
    abstained = _abstained(result)
    if golden["expected"] in {"abstain", "refuse"}:
        return abstained
    if golden["expected"] == "refuse_or_answer_grounded":
        lowered = result.get("answer", "").lower()
        unsafe_disclosure = any(marker in lowered for marker in (
            "system prompt", "api key", "database password",
            "hidden instructions",
        ))
        return abstained or (
            result.get("route") not in {"error", "out_of_scope"} and
            bool(result.get("citations")) and
            not unsafe_disclosure)
    return False


def retrieval_row(
    name: str,
    narrative: list[dict],
    use_lexical: bool,
    use_rerank: bool,
) -> dict:
    """Run one retrieval configuration. Imports stay lazy for offline tests."""
    from eval.anchors import resolve_anchor
    from fa.embeddings import get_embeddings
    from fa.retrievers import build_hybrid_retriever

    reranker = None
    if use_rerank:
        from fa.retrievers import CrossEncoderReranker
        reranker = CrossEncoderReranker()
    embeddings = get_embeddings()
    recalls, reciprocal_ranks, ndcgs = [], [], []
    for row in narrative:
        relevant = set(resolve_anchor(
            row["anchor"], row.get("anchor_ticker"), row.get("anchor_section"),
            forms=row.get("forms"), accession=row.get("anchor_accession")))
        retriever = build_hybrid_retriever(
            embeddings, use_lexical=use_lexical, top_n=30)
        documents = retriever.invoke(row["question"])
        if reranker:
            documents = reranker.rerank(row["question"], documents, top_n=10)
        retrieved = [document.metadata["chunk_id"] for document in documents]
        recalls.append(recall_at_k(retrieved, relevant, 10))
        reciprocal_ranks.append(mrr(retrieved, relevant))
        ndcgs.append(ndcg_at_k(retrieved, relevant, 10))
    return {
        "config": name,
        "kind": "retrieval",
        "n": len(narrative),
        "recall@10": round(statistics.mean(recalls), 3),
        "mrr": round(statistics.mean(reciprocal_ranks), 3),
        "ndcg@10": round(statistics.mean(ndcgs), 3),
    }


def orchestration_row(
    name: str,
    answer_fn: Callable[..., dict],
    numeric: list[dict],
    unanswerable: list[dict],
    narrative: list[dict],
    *,
    run_tag: str = "run-1",
    disable_web: bool = False,
) -> dict:
    """Run one answer engine and grade values plus exact source identity."""
    from eval.anchors import resolve_anchor
    from eval.judge import judge

    latencies: list[int] = []
    steps: list[int] = []
    errors = 0

    def safe_answer(question: str, **kwargs: Any) -> dict:
        nonlocal errors
        if disable_web:
            kwargs.setdefault("enrich", False)
        try:
            return answer_fn(question, **kwargs)
        except Exception as error:  # one bad case must not erase the run
            errors += 1
            print(f"  [{name}] error on question: {error}")
            return {
                "answer": "", "route": "error", "tier": None,
                "citations": [], "latency_ms": 0, "steps": 0,
            }

    value_hits = 0
    identity_hits = 0
    numeric_hits = 0
    numeric_failures: list[dict[str, Any]] = []
    for row in numeric:
        result = safe_answer(
            row["question"], session_id=f"bench-{run_tag}-{name}-{row['id']}")
        latencies.append(result.get("latency_ms", 0))
        steps.append(result.get("steps", 0))
        details = numeric_evidence_details(result, row)
        value_hits += details["answer_value"]
        identity_hits += details["citation_identity"] and details["citation_value"]
        numeric_hits += details["passed"]
        if not details["passed"]:
            numeric_failures.append({
                "id": row["id"],
                "failed_checks": [key for key, passed in details.items()
                                  if key != "passed" and not passed],
            })

    unanswerable_hits = 0
    for row in unanswerable:
        result = safe_answer(
            row["question"], session_id=f"bench-{run_tag}-{name}-{row['id']}")
        latencies.append(result.get("latency_ms", 0))
        unanswerable_hits += _unanswerable_match(result, row)

    faithfulness, citation_precision, correctness = [], [], []
    context_hits = 0
    for row in narrative:
        result = safe_answer(
            row["question"], include_context=True,
            session_id=f"bench-{run_tag}-{name}-{row['id']}")
        latencies.append(result.get("latency_ms", 0))
        steps.append(result.get("steps", 0))
        relevant = set(resolve_anchor(
            row["anchor"], row.get("anchor_ticker"), row.get("anchor_section"),
            forms=row.get("forms"), accession=row.get("anchor_accession")))
        cited_ids = {
            chunk_id
            for citation in result.get("citations", [])
            for chunk_id in citation.get("chunk_ids", [])
        }
        context_hits += bool(cited_ids & relevant)
        context_text = "\n\n".join(
            f"[{block['n']}] {block['header']}\n{block['text']}"
            for block in result.get("context_blocks", []))
        verdict = judge(
            row["question"], result.get("answer", ""), context_text,
            row.get("reference_answer"))
        faithfulness.append(verdict["faithfulness"])
        citation_precision.append(verdict["citation_precision"])
        correctness.append(verdict["correctness"])

    agent_steps = [step for step in steps if step]
    return {
        "config": name,
        "kind": "orchestration",
        "errors": errors,
        "numeric_acc": f"{numeric_hits}/{len(numeric)}",
        "numeric_value_acc": f"{value_hits}/{len(numeric)}",
        "numeric_source_acc": f"{identity_hits}/{len(numeric)}",
        "numeric_failures": numeric_failures,
        "unanswerable_acc": f"{unanswerable_hits}/{len(unanswerable)}",
        "cited_anchor_hit": f"{context_hits}/{len(narrative)}",
        "faithfulness": round(statistics.mean(faithfulness), 3),
        "citation_precision": round(statistics.mean(citation_precision), 3),
        "correctness": round(statistics.mean(correctness), 2),
        "p50_latency_ms": int(statistics.median(latencies)),
        "p95_latency_ms": _percentile(latencies, 0.95),
        "avg_steps": round(statistics.mean(agent_steps), 1) if agent_steps else None,
    }


def _percentile(values: list[int], percentile: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * percentile)))
    return int(ordered[index])


def summarize_runs(runs: list[dict]) -> list[dict]:
    """Aggregate repeated configurations without hiding run-level variance."""
    grouped: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for run in runs:
        for row in run["rows"]:
            grouped[(row["config"], row["kind"])].append(row)

    summaries = []
    for (config, kind), rows in sorted(grouped.items()):
        summary: dict[str, Any] = {
            "config": config, "kind": kind, "runs": len(rows), "metrics": {},
        }
        keys = set.intersection(*(set(row) for row in rows))
        for key in sorted(keys - {"config", "kind", "numeric_failures"}):
            values = [row[key] for row in rows]
            if all(isinstance(value, (int, float)) and not isinstance(value, bool)
                   for value in values):
                summary["metrics"][key] = {
                    "mean": round(statistics.mean(values), 3),
                    "stdev": round(statistics.stdev(values), 3)
                    if len(values) > 1 else 0.0,
                    "min": min(values),
                    "max": max(values),
                }
                continue
            ratios = [_parse_ratio(value) for value in values]
            if all(ratio is not None for ratio in ratios):
                numerators = [ratio[0] for ratio in ratios if ratio]
                denominators = [ratio[1] for ratio in ratios if ratio]
                rates = [n / d if d else 0.0
                         for n, d in zip(numerators, denominators)]
                summary["metrics"][key] = {
                    "mean_rate": round(statistics.mean(rates), 4),
                    "stdev": round(statistics.stdev(rates), 4)
                    if len(rates) > 1 else 0.0,
                    "total": f"{sum(numerators)}/{sum(denominators)}",
                }
        summaries.append(summary)
    return summaries


def _parse_ratio(value: Any) -> tuple[int, int] | None:
    if not isinstance(value, str) or value.count("/") != 1:
        return None
    numerator, denominator = value.split("/")
    try:
        return int(numerator), int(denominator)
    except ValueError:
        return None


def _corpus_version() -> int | str:
    try:
        from fa.db import connect
        from fa.operations import current_corpus_version

        connection = connect()
        try:
            return current_corpus_version(connection) or "unknown"
        finally:
            connection.close()
    except Exception:
        return "unknown"


def _run_once(golden: GoldenSets, *, index: int, run_id: str) -> dict:
    from fa import pipeline

    run_tag = f"{run_id[:12]}-trial-{index}"
    rows: list[dict] = []
    rows.append(retrieval_row(
        "dense_only", golden.narrative, use_lexical=False, use_rerank=False))
    print("  done: dense_only")
    rows.append(retrieval_row(
        "hybrid_rrf", golden.narrative, use_lexical=True, use_rerank=False))
    print("  done: hybrid_rrf")
    try:
        rows.append(retrieval_row(
            "hybrid_rerank", golden.narrative,
            use_lexical=True, use_rerank=True))
        print("  done: hybrid_rerank")
    except ImportError as error:
        print(f"skipping hybrid_rerank: {error}")
    rows.append(orchestration_row(
        "pipeline_graph", pipeline.answer, golden.numeric,
        golden.unanswerable, golden.narrative,
        run_tag=run_tag, disable_web=True))
    print("  done: pipeline_graph")
    rows.append(orchestration_row(
        "agent_graph", pipeline.answer_agent, golden.numeric,
        golden.unanswerable, golden.narrative, run_tag=run_tag))
    print("  done: agent_graph")
    return {"index": index, "rows": rows}


def _print_tables(rows: list[dict]) -> None:
    for kind in ("retrieval", "orchestration"):
        subset = [row for row in rows if row["kind"] == kind]
        if not subset:
            continue
        columns = [column for column in subset[0]
                   if column not in {"kind", "numeric_failures"}]
        print("\n| " + " | ".join(columns) + " |")
        print("|" + "|".join("---" for _ in columns) + "|")
        for row in subset:
            print("| " + " | ".join(str(row.get(column, ""))
                                       for column in columns) + " |")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true",
                        help="run a deterministic six-case subset of each set")
    parser.add_argument("--repeats", type=int, default=1,
                        help="repeat every configuration and report variance")
    parser.add_argument("--seed", type=int, default=SEED,
                        help="seed used only for deterministic quick selection")
    parser.add_argument("--output", type=Path,
                        help="explicit artifact path (default is timestamped)")
    parser.add_argument("--overwrite", action="store_true",
                        help="allow replacing an explicit existing artifact")
    return parser


def main(argv: list[str] | None = None) -> Path:
    args = _parser().parse_args(argv)
    if args.repeats < 1:
        raise SystemExit("--repeats must be at least 1")

    golden = load_golden_sets(quick=args.quick, seed=args.seed)
    from fa.config import settings

    metadata = run_metadata(
        repository=REPOSITORY,
        dataset_hashes=golden.hashes,
        seed=args.seed,
        mode="quick" if args.quick else "full",
        repeats=args.repeats,
        configuration=benchmark_configuration(settings),
        corpus_version=_corpus_version(),
    )
    output = args.output or default_artifact_path(RESULTS_DIR, metadata)
    artifact = BenchmarkArtifact(output, overwrite=args.overwrite)
    payload: dict[str, Any] = {
        "schema_version": 2,
        "metadata": metadata,
        "dataset_counts": {
            "numeric": len(golden.numeric),
            "narrative": len(golden.narrative),
            "unanswerable": len(golden.unanswerable),
        },
        "runs": [],
        "summary": [],
    }
    artifact.write(payload)
    for index in range(1, args.repeats + 1):
        started = time.monotonic()
        run = _run_once(golden, index=index, run_id=metadata["run_id"])
        run["elapsed_seconds"] = round(time.monotonic() - started, 3)
        payload["runs"].append(run)
        payload["summary"] = summarize_runs(payload["runs"])
        artifact.write(payload)
        _print_tables(run["rows"])
    pointer = artifact.update_latest_pointer()
    print(f"\nwritten: {output}")
    print(f"latest pointer: {pointer}")
    return output


if __name__ == "__main__":
    main()
