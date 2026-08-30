"""The experiment harness: configs in, one benchmark table out (PRD 13.7).

Two families of rows:
- Retrieval configs (cheap, no generation): dense only, hybrid RRF, hybrid
  plus cross-encoder rerank. Scored on the narrative golden set by resolving
  each question's anchor to chunk ids and checking the retrieved ranking.
- Orchestration configs (full answers): the fixed pipeline graph vs the agent.
  Scored on numeric accuracy (exact-match golden), abstention accuracy
  (unanswerable set), narrative faithfulness and citation precision (LLM
  judge), and latency.

Run:  python -m eval.run_experiments [--quick]
Writes eval/results/benchmark.json and prints a markdown table.
"""
from __future__ import annotations

import json
import random
import statistics
import sys
import time
from pathlib import Path

from eval.anchors import resolve_anchor
from eval.judge import judge
from eval.metrics import mrr, ndcg_at_k, numeric_match, recall_at_k
from fa import pipeline
from fa.embeddings import get_embeddings
from fa.retrievers import build_hybrid_retriever

RESULTS_DIR = Path(__file__).resolve().parent / "results"
GOLDEN_DIR = Path(__file__).resolve().parent

ABSTAIN_MARKERS = ("not in", "does not", "do not", "cannot", "not available",
                   "not disclosed", "not contain", "not include", "no tagged",
                   "unavailable", "missing")


def _load(name: str) -> list[dict]:
    return [json.loads(line) for line in open(GOLDEN_DIR / name)]


def _abstained(result: dict) -> bool:
    if result["route"] == "out_of_scope":
        return True
    lowered = result["answer"].lower()
    return any(marker in lowered for marker in ABSTAIN_MARKERS)


# ------------------------------------------------------------- retrieval rows --

def retrieval_row(name: str, narrative: list[dict], use_lexical: bool,
                  use_rerank: bool) -> dict:
    reranker = None
    if use_rerank:
        from fa.retrievers import CrossEncoderReranker  # raises if not installed
        reranker = CrossEncoderReranker()
    embeddings = get_embeddings()
    recalls, mrrs, ndcgs = [], [], []
    for row in narrative:
        relevant = set(resolve_anchor(row["anchor"], row.get("anchor_ticker"),
                                      row.get("anchor_section")))
        retriever = build_hybrid_retriever(embeddings, use_lexical=use_lexical,
                                           top_n=30)
        documents = retriever.invoke(row["question"])
        if reranker:
            documents = reranker.rerank(row["question"], documents, top_n=10)
        retrieved = [d.metadata["chunk_id"] for d in documents]
        recalls.append(recall_at_k(retrieved, relevant, 10))
        mrrs.append(mrr(retrieved, relevant))
        ndcgs.append(ndcg_at_k(retrieved, relevant, 10))
    return {"config": name, "kind": "retrieval", "n": len(narrative),
            "recall@10": round(sum(recalls) / len(recalls), 3),
            "mrr": round(sum(mrrs) / len(mrrs), 3),
            "ndcg@10": round(sum(ndcgs) / len(ndcgs), 3)}


# ---------------------------------------------------------- orchestration rows --

def orchestration_row(name: str, answer_fn, numeric: list[dict],
                      unanswerable: list[dict], narrative: list[dict]) -> dict:
    latencies, steps = [], []
    errors = 0

    def safe_answer(question: str, **kwargs) -> dict:
        nonlocal errors
        if answer_fn is pipeline.answer:
            kwargs.setdefault("enrich", False)  # benchmarks never touch the web
        try:
            return answer_fn(question, **kwargs)
        except Exception as error:  # one bad question must not sink the row
            errors += 1
            print(f"  [{name}] error on question: {error}")
            return {"answer": "", "route": "error", "tier": None,
                    "citations": [], "latency_ms": 0, "steps": 0}

    numeric_hits = 0
    for row in numeric:
        result = safe_answer(row["question"], session_id=f"bench-{name}-{row['id']}")
        latencies.append(result["latency_ms"])
        steps.append(result.get("steps", 0))
        numeric_hits += numeric_match(result["answer"], row["expected_value"], row["unit"])

    abstain_hits = 0
    for row in unanswerable:
        result = safe_answer(row["question"], session_id=f"bench-{name}-{row['id']}")
        latencies.append(result["latency_ms"])
        abstain_hits += _abstained(result)

    faith, precision, correct, context_hits = [], [], [], 0
    for row in narrative:
        result = safe_answer(row["question"], include_context=True,
                             session_id=f"bench-{name}-{row['id']}")
        latencies.append(result["latency_ms"])
        steps.append(result.get("steps", 0))
        relevant = set(resolve_anchor(row["anchor"], row.get("anchor_ticker"),
                                      row.get("anchor_section")))
        cited_ids = {cid for c in result["citations"]
                     for cid in c.get("chunk_ids", [])}
        context_hits += bool(cited_ids & relevant)
        context_text = "\n\n".join(
            f"[{b['n']}] {b['header']}\n{b['text']}"
            for b in result.get("context_blocks", []))
        verdict = judge(row["question"], result["answer"], context_text,
                        row.get("reference_answer"))
        faith.append(verdict["faithfulness"])
        precision.append(verdict["citation_precision"])
        correct.append(verdict["correctness"])

    agent_steps = [s for s in steps if s]
    return {"config": name, "kind": "orchestration", "errors": errors,
            "numeric_acc": f"{numeric_hits}/{len(numeric)}",
            "abstain_acc": f"{abstain_hits}/{len(unanswerable)}",
            "cited_anchor_hit": f"{context_hits}/{len(narrative)}",
            "faithfulness": round(statistics.mean(faith), 3) if faith else None,
            "citation_precision": round(statistics.mean(precision), 3) if precision else None,
            "correctness": round(statistics.mean(correct), 2) if correct else None,
            "p50_latency_ms": int(statistics.median(latencies)),
            "avg_steps": round(statistics.mean(agent_steps), 1) if agent_steps else None}


def main(quick: bool = False) -> None:
    random.seed(11)
    narrative = _load("golden_narrative.jsonl")
    unanswerable = _load("golden_unanswerable.jsonl")
    numeric = random.sample(_load("golden_numeric.jsonl"), 6 if quick else 12)
    if quick:
        narrative = narrative[:6]
        unanswerable = unanswerable[:6]

    RESULTS_DIR.mkdir(exist_ok=True)
    output = RESULTS_DIR / "benchmark.json"

    rows: list[dict] = []

    def checkpoint(row: dict) -> None:  # partial results survive any crash
        rows.append(row)
        output.write_text(json.dumps(
            {"generated": time.strftime("%Y%m%d-%H%M%S"), "rows": rows}, indent=1))
        print(f"  done: {row['config']}")

    checkpoint(retrieval_row("dense_only", narrative, use_lexical=False,
                             use_rerank=False))
    checkpoint(retrieval_row("hybrid_rrf", narrative, use_lexical=True,
                             use_rerank=False))
    try:
        checkpoint(retrieval_row("hybrid_rerank", narrative, use_lexical=True,
                                 use_rerank=True))
    except ImportError as error:
        print(f"skipping hybrid_rerank: {error}")

    checkpoint(orchestration_row("pipeline_graph", pipeline.answer,
                                 numeric, unanswerable, narrative))
    checkpoint(orchestration_row("agent_graph", pipeline.answer_agent,
                                 numeric, unanswerable, narrative))

    for kind in ("retrieval", "orchestration"):
        subset = [r for r in rows if r["kind"] == kind]
        if not subset:
            continue
        columns = [c for c in subset[0] if c != "kind"]
        print("\n| " + " | ".join(columns) + " |")
        print("|" + "|".join("---" for _ in columns) + "|")
        for row in subset:
            print("| " + " | ".join(str(row.get(c, "")) for c in columns) + " |")
    print(f"\nwritten: {output}")


if __name__ == "__main__":
    main(quick="--quick" in sys.argv)
