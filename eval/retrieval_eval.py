"""Retrieval-only evaluation on the production retrieve() path.

The legacy retrieval rows run one raw question corpus-wide. Production runs
the analyzer's short queries plus the question, scoped by company, form,
target sections, and resolved filings, widens when a section is thin, then
expands parents to the context budget. This module measures that path and
cheap ablations of it without paid generation or a judge. The only model call
is the analyzer, whose output is cached in eval/analysis_fixtures.jsonl so
repeat runs cost embeddings only.

    python -m eval.retrieval_eval            # all variants, default budget
    python -m eval.retrieval_eval --json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
from pathlib import Path
from typing import Any

from eval.datasets import GOLDEN_DIR
from eval.metrics import mrr, recall_at_k

FIXTURES_PATH = GOLDEN_DIR / "analysis_fixtures.jsonl"

# (name, retrieval knobs). Each knob is one production behavior switched off,
# so a row's distance from "production" is that behavior's contribution.
DEFAULT_VARIANTS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("production", {}),
    ("production_no_lexical", {"use_lexical": False}),
    ("production_single_query", {"multi_query": False}),
    ("production_unscoped", {"scoped": False}),
)


def question_key(row: dict) -> str:
    basis = f"{row.get('id')}|{' '.join(str(row.get('question', '')).split())}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def load_analysis_fixtures(path: Path = FIXTURES_PATH) -> dict[str, dict]:
    fixtures: dict[str, dict] = {}
    if not path.exists():
        return fixtures
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                record = json.loads(line)
                fixtures[record["key"]] = record["analysis"]
    return fixtures


def save_analysis_fixture(key: str, question: str, analysis: dict,
                          path: Path = FIXTURES_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"key": key, "question": question,
                                 "analysis": analysis}, sort_keys=True) + "\n")


def analysis_for(row: dict, fixtures: dict[str, dict], *,
                 record: bool = True, path: Path = FIXTURES_PATH) -> dict:
    """The analyzer's routing decision for a golden row, from cache or live."""
    key = question_key(row)
    if key in fixtures:
        return fixtures[key]
    from fa import graph

    analysis = graph.analyze({
        "standalone_question": row["question"],
        "context_ticker": (row.get("tickers") or [None])[0],
    })["analysis"]
    fixtures[key] = analysis
    if record:
        save_analysis_fixture(key, row["question"], analysis, path)
    return analysis


def production_candidates(analysis: dict, question: str, embeddings: Any, *,
                          use_lexical: bool = True, use_rerank: bool = False,
                          scoped: bool = True, multi_query: bool = True) -> list:
    """The ordered child candidates production retrieval would assemble."""
    from fa import graph
    from fa.retrievers import build_hybrid_retriever

    ciks = analysis.get("ciks") or None
    sections = (analysis.get("target_sections") or None) if scoped else None
    forms = (analysis.get("forms") or None) if scoped else None
    resolution = graph._resolve_filing_accessions(analysis) if scoped else None
    accessions = list(resolution) if resolution is not None else None
    if resolution is not None and not accessions:
        return []
    queries = (((analysis.get("search_queries") or [])[:2] if multi_query else [])
               + [question])
    seen: set[int] = set()
    documents: list = []
    if sections:
        scoped_retriever = build_hybrid_retriever(
            embeddings, ciks=ciks, forms=forms, top_n=30, section_labels=sections,
            accessions=accessions, use_lexical=use_lexical,
            use_rerank=use_rerank, rerank_top_n=12)
        graph._run_queries(scoped_retriever, queries, seen, documents)
    if len(documents) < 4:
        broad = build_hybrid_retriever(
            embeddings, ciks=ciks, forms=forms, accessions=accessions, top_n=30,
            use_lexical=use_lexical, use_rerank=use_rerank, rerank_top_n=12)
        graph._run_queries(broad, queries, seen, documents)
    return documents


def parent_window_hit(blocks: list, relevant: set[int]) -> bool:
    """Did an anchor chunk land inside what the generator would read?"""
    return any(set(getattr(block, "chunk_ids", block.get("chunk_ids", [])
                if isinstance(block, dict) else [])) & relevant
               for block in blocks)


def tokens_before_relevant(blocks: list, relevant: set[int]) -> int | None:
    """Context tokens the model reads before the first relevant window."""
    from fa.chunking import count_tokens

    consumed = 0
    for block in blocks:
        chunk_ids = (block.get("chunk_ids", []) if isinstance(block, dict)
                     else getattr(block, "chunk_ids", []))
        text = block.get("text", "") if isinstance(block, dict) else getattr(block, "text", "")
        if set(chunk_ids) & relevant:
            return consumed
        consumed += count_tokens(text)
    return None


def production_retrieval_rows(
    narrative: list[dict], *,
    variants: tuple[tuple[str, dict[str, Any]], ...] = DEFAULT_VARIANTS,
    budget_tokens: int | None = None,
    record_fixtures: bool = True,
) -> list[dict]:
    from eval.run_experiments import resolve_narrative_anchor
    from fa.config import settings
    from fa.embeddings import get_embeddings
    from fa.retrievers import expand_parents

    budget = budget_tokens or settings.context_budget_tokens
    embeddings = get_embeddings()
    fixtures = load_analysis_fixtures()
    anchors = {row["id"]: resolve_narrative_anchor(row)[0] for row in narrative}
    analyses = {row["id"]: analysis_for(row, fixtures, record=record_fixtures)
                for row in narrative}
    rows: list[dict] = []
    for name, knobs in variants:
        recalls5, recalls10, ranks, parent_hits, tokens_before = [], [], [], [], []
        for row in narrative:
            relevant = anchors[row["id"]]
            documents = production_candidates(
                analyses[row["id"]], row["question"], embeddings, **knobs)
            retrieved = [document.metadata["chunk_id"] for document in documents]
            recalls5.append(recall_at_k(retrieved, relevant, 5))
            recalls10.append(recall_at_k(retrieved, relevant, 10))
            ranks.append(mrr(retrieved, relevant))
            blocks = expand_parents(documents[:10], budget_tokens=budget)
            parent_hits.append(parent_window_hit(blocks, relevant))
            before = tokens_before_relevant(blocks, relevant)
            if before is not None:
                tokens_before.append(before)
        rows.append({
            "config": name,
            "kind": "retrieval_production",
            "n": len(narrative),
            "recall@5": round(statistics.mean(recalls5), 3) if recalls5 else None,
            "recall@10": round(statistics.mean(recalls10), 3) if recalls10 else None,
            "mrr": round(statistics.mean(ranks), 3) if ranks else None,
            "parent_window_hit": (f"{sum(parent_hits)}/{len(parent_hits)}"
                                  if parent_hits else "0/0"),
            "median_tokens_before_relevant": (
                int(statistics.median(tokens_before)) if tokens_before else None),
            "context_budget_tokens": budget,
        })
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--budget", type=int, default=None,
                        help="context budget in tokens (default: settings)")
    parser.add_argument("--no-record", action="store_true",
                        help="do not append new analyzer fixtures")
    args = parser.parse_args(argv)
    from eval.datasets import load_golden_sets

    rows = production_retrieval_rows(
        load_golden_sets().narrative, budget_tokens=args.budget,
        record_fixtures=not args.no_record)
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        columns = [column for column in rows[0] if column != "kind"]
        print("| " + " | ".join(columns) + " |")
        print("|" + "|".join("---" for _ in columns) + "|")
        for row in rows:
            print("| " + " | ".join(str(row.get(column, "")) for column in columns) + " |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
