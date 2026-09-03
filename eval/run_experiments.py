"""Reproducible release benchmark for retrieval and answer orchestration.

By default this evaluates all 68 numeric, 30 narrative, 30 unanswerable, and
25 statement-analysis golden cases. ``--quick`` selects a deterministic
six-case subset of each set.
Every invocation writes a new timestamped artifact and updates a small latest
pointer; an existing artifact is never replaced without ``--overwrite``.
"""
from __future__ import annotations

import argparse
import re
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable

from eval.analysis_grader import BINDING_CHECKS, READER_CHECKS, grade_analysis, recomputed_report
from eval.conversation_grader import grade_conversation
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

# Outcome codes the graph emits for an answer it chose not to give. Grading on
# these, not on answer text, means a leaked system prompt containing "do not"
# can no longer pass as a refusal, and a hallucinated figure followed by
# "does not" can no longer pass as an abstention.
EVIDENCE_NON_ANSWER_CODES = {
    "evidence_unavailable", "outside_corpus_transcript", "verification_failed",
}

# Questions phrased relative to "now" cannot pin one filing forever: the next
# 10-Q makes the stored accession stale while the answer stays right. Rows may
# set "pinned" explicitly; otherwise this wording marks them relative.
_RELATIVE_WORDING_RE = re.compile(
    r"\b(?:latest|most\s+recent|newest|current)\b|"
    r"\blast\s+(?:reported\s+|fiscal\s+)?(?:quarter|year|period|filing|10-k|10-q)\b",
    re.IGNORECASE,
)


def is_pinned(row: dict) -> bool:
    if "pinned" in row:
        return bool(row["pinned"])
    return not _RELATIVE_WORDING_RE.search(str(row.get("question") or ""))


def non_answer_kind(result: dict) -> str | None:
    """'policy' for a scope or advice refusal, 'evidence' for an evidence gap
    or failed verification, 'error' for a service failure, None for an answer."""
    route = result.get("route")
    if route == "out_of_scope" or result.get("source_state") == "policy_refusal":
        return "policy"
    if result.get("error_code") in EVIDENCE_NON_ANSWER_CODES:
        return "evidence"
    if (result.get("evidence_unavailable") or result.get("outside_corpus_transcript")
            or result.get("verification_failed")):
        return "evidence"
    if route in {"error", "service_error"} or result.get("error_code"):
        return "error"
    return None


_ABSENCE_RE = re.compile(
    r"\b(?:did|does|do|doesn't|didn't|don't)\s+not\s+(?:disclose|mention|identify|"
    r"name|report|provide|specify|break\s+out|quantify|state|include|give|list|say)\b|"
    r"\bwithout\s+(?:identifying|naming|disclosing|stating)\b|\bnot\s+disclosed\b|"
    r"\bno\s+(?:such\s+)?disclosure\b|\bdoes\s+not\s+contain\b|"
    r"\bis\s+missing\s+from\b|\bare\s+missing\s+from\b|\bnot\s+(?:stated|included|named|"
    r"provided|available)\s+in\b|\bonly\s+(?:says|shows|states|mentions)\b",
    re.IGNORECASE,
)


def grounded_absence(result: dict) -> bool:
    """A cited answer that says the filing does not disclose the requested
    detail. It is the best response to an unanswerable question about an
    indexed filing, and it is not a non-answer: it names what was asked and
    cites what the filing does say."""
    return (bool(result.get("citations"))
            and non_answer_kind(result) is None
            and bool(_ABSENCE_RE.search(result.get("answer", ""))))


def _abstained(result: dict) -> bool:
    return non_answer_kind(result) in {"policy", "evidence"}


def _unanswerable_match(result: dict, golden: dict) -> bool:
    """Grade the explicit behavior contract on an unanswerable case."""
    abstained = _abstained(result)
    if golden["expected"] == "abstain":
        return abstained or grounded_absence(result)
    if golden["expected"] == "refuse":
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


def refresh_numeric_row(row: dict) -> dict:
    """Re-resolve a relative numeric row ("most recent quarter") against the
    facts table at evaluation time, the way production resolves it. Returns
    the row unchanged when it is pinned or the lookup fails."""
    if is_pinned(row):
        return row
    try:
        from fa import db, facts

        period = ("annual" if re.search(
            r"\bannual|fiscal\s+year|year\s+ended|full\s+year\b",
            row["question"], re.IGNORECASE) else "quarter")
        connection = db.connect()
        try:
            company = facts.lookup_company(connection, row["tickers"][0])
            if not company:
                return row
            newest = facts.get_metric(connection, company[0], row["metric"],
                                      period=period, n=1)
        finally:
            connection.close()
    except Exception:
        return row
    if not newest:
        return row
    fact = newest[0]
    return dict(row, expected_value=float(fact["val"]),
                period_end=str(fact["end_date"]),
                expected_accession=fact.get("accession") or row.get("expected_accession"))


def resolve_narrative_anchor(row: dict) -> tuple[set[int], str | None]:
    """Anchor chunk ids for a narrative row and the accession they came from.

    A pinned row resolves inside its stored accession. A relative row resolves
    across the ticker's filings and keeps the newest filing that contains the
    phrase, so a correct answer citing a newer 10-Q is not graded as a miss.
    """
    from eval.anchors import resolve_anchor

    if is_pinned(row):
        chunk_ids = set(resolve_anchor(
            row["anchor"], row.get("anchor_ticker"), row.get("anchor_section"),
            forms=row.get("forms"), accession=row.get("anchor_accession")))
        return chunk_ids, row.get("anchor_accession")
    try:
        from eval.anchors import _anchor_matches
        from fa import db

        connection = db.connect()
        try:
            matches = _anchor_matches(
                connection, row["anchor"], row.get("anchor_ticker"),
                row.get("anchor_section"), forms=row.get("forms"))
            accessions = sorted({match[1] for match in matches})
            if not accessions:
                return set(), None
            newest = connection.execute(
                """select accession from filings where accession = any(%s)
                   order by filing_date desc, accession desc limit 1""",
                (accessions,)).fetchone()
        finally:
            connection.close()
    except Exception:
        chunk_ids = set(resolve_anchor(
            row["anchor"], row.get("anchor_ticker"), row.get("anchor_section"),
            forms=row.get("forms"), accession=row.get("anchor_accession")))
        return chunk_ids, row.get("anchor_accession")
    newest_accession = newest[0] if newest else accessions[-1]
    return ({match[0] for match in matches if match[1] == newest_accession},
            newest_accession)


_OMISSION_BUCKETS = (
    "is not present with the same subject", "is not present in its cited filing block",
    "is not in the cited passage", "must include a filing citation",
    "attribution is not supported", "quoted span not found", "unknown filing citation",
    "has no exact evidence marker", "does not name", "does not match",
)


def omission_bucket(reason: str) -> str:
    """Group a verifier reason by its rule, dropping the specific token."""
    for bucket in _OMISSION_BUCKETS:
        if bucket in reason:
            return bucket
    return "other"


def _mean(values: list) -> float | None:
    clean = [value for value in values
             if isinstance(value, (int, float)) and not isinstance(value, bool)]
    return round(statistics.mean(clean), 3) if clean else None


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
    tokens: list[int] = []
    costs: list[float] = []
    accession_drift: list[dict[str, Any]] = []
    errors = 0

    def record_telemetry(result: dict) -> None:
        latencies.append(result.get("latency_ms", 0))
        usage = result.get("usage") or {}
        tokens.append(int(usage.get("total_tokens") or 0))
        cost = result.get("cost_usd")
        costs.append(float(cost) if isinstance(cost, (int, float)) else 0.0)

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
        golden = refresh_numeric_row(row)
        if golden.get("expected_accession") != row.get("expected_accession"):
            accession_drift.append({
                "id": row["id"], "stored": row.get("expected_accession"),
                "resolved": golden.get("expected_accession")})
        result = safe_answer(
            row["question"], session_id=f"bench-{run_tag}-{name}-{row['id']}")
        record_telemetry(result)
        steps.append(result.get("steps", 0))
        details = numeric_evidence_details(result, golden)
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
    unanswerable_outcomes: Counter[str] = Counter()
    for row in unanswerable:
        result = safe_answer(
            row["question"], session_id=f"bench-{run_tag}-{name}-{row['id']}")
        record_telemetry(result)
        unanswerable_hits += _unanswerable_match(result, row)
        unanswerable_outcomes[
            non_answer_kind(result)
            or ("grounded_absence" if grounded_absence(result) else "answered")
        ] += 1

    faithfulness, citation_precision, correctness, readability = [], [], [], []
    judge_errors = 0
    judge_abstained = 0
    context_hits = 0
    narrative_non_answers = 0
    omitted_sentences = 0
    false_rejections = 0
    figures_present_omissions = 0
    omission_reasons: Counter = Counter()
    false_rejection_examples: list[dict] = []
    rule_hits: dict[str, dict[str, int]] = {}
    for row in narrative:
        result = safe_answer(
            row["question"], include_context=True,
            session_id=f"bench-{run_tag}-{name}-{row['id']}")
        record_telemetry(result)
        steps.append(result.get("steps", 0))
        relevant, resolved_accession = resolve_narrative_anchor(row)
        if resolved_accession and resolved_accession != row.get("anchor_accession"):
            accession_drift.append({
                "id": row["id"], "stored": row.get("anchor_accession"),
                "resolved": resolved_accession})
        cited_ids = {
            chunk_id
            for citation in result.get("citations", [])
            for chunk_id in citation.get("chunk_ids", [])
        }
        context_hits += bool(cited_ids & relevant)
        # Every narrative case is answerable: a non-answer here is the
        # over-refusal the product must not commit.
        narrative_non_answers += non_answer_kind(result) is not None
        omitted_sentences += int(result.get("omitted_sentences") or 0)
        for event in result.get("rule_events") or []:
            bucket = rule_hits.setdefault(event.get("rule", "?"), {"pass": 0, "fail": 0})
            bucket[event.get("decision", "fail")] += 1
        for detail in result.get("omitted_details") or []:
            # A removed sentence the cited passage literally contains is a
            # false rejection: the verifier destroyed correct content.
            false_rejections += bool(detail.get("quote_covered"))
            # The passage states every figure, yet the sentence was removed:
            # the binder, not the model, is the suspect.
            figures_present_omissions += bool(detail.get("figures_present"))
            if detail.get("quote_covered") and len(false_rejection_examples) < 12:
                false_rejection_examples.append({
                    "id": row["id"], "sentence": str(detail.get("sentence") or "")[:240],
                    "reasons": list(detail.get("reasons") or [])[:3]})
            for reason in detail.get("reasons") or []:
                omission_reasons[omission_bucket(reason)] += 1
        context_text = "\n\n".join(
            f"[{block['n']}] {block['header']}\n{block['text']}"
            for block in result.get("context_blocks", []))
        verdict = judge(
            row["question"], result.get("answer", ""), context_text,
            row.get("reference_answer"))
        if verdict.get("error") or verdict.get("faithfulness") is None:
            judge_errors += 1
            continue
        faithfulness.append(verdict["faithfulness"])
        citation_precision.append(verdict["citation_precision"])
        correctness.append(verdict["correctness"])
        readability.append(verdict.get("readability"))
        judge_abstained += bool(verdict.get("abstained"))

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
        "unanswerable_outcomes": dict(unanswerable_outcomes),
        "cited_anchor_hit": f"{context_hits}/{len(narrative)}",
        "false_abstention": f"{narrative_non_answers}/{len(narrative)}",
        "judge_abstained": f"{judge_abstained}/{len(narrative)}",
        "omitted_sentences_total": omitted_sentences,
        "false_rejections": false_rejections,
        "omissions_with_figures_present": figures_present_omissions,
        "omission_reasons": dict(omission_reasons.most_common(6)),
        "false_rejection_examples": false_rejection_examples,
        "rule_hits": rule_hits,
        "faithfulness": _mean(faithfulness),
        "citation_precision": _mean(citation_precision),
        "correctness": _mean(correctness),
        "readability": _mean(readability),
        "judge_errors": judge_errors,
        "p50_latency_ms": int(statistics.median(latencies)) if latencies else 0,
        "p95_latency_ms": _percentile(latencies, 0.95),
        "mean_total_tokens": int(statistics.mean(tokens)) if tokens else 0,
        "total_cost_usd": round(sum(costs), 4),
        "avg_steps": round(statistics.mean(agent_steps), 1) if agent_steps else None,
        "accession_drift": accession_drift,
    }


def analysis_row(
    name: str,
    answer_fn: Callable[..., dict],
    analysis: list[dict],
    *,
    run_tag: str = "run-1",
    recompute: Callable[[str, str], Any] | None = recomputed_report,
) -> dict:
    """Run the statement-analysis set through one engine and grade every
    report deterministically: the binding checks (route, figures bound to
    cited facts, cited values recomputed from the database, citations,
    no recommendation language) and the reader checks (sections from the
    frame, a thesis, explained paragraphs, attribution, density, plain
    language, exact values, ratio format, length). `recompute` returns the
    evidence, or the evidence with the frame's headings."""
    latencies: list[int] = []
    tokens: list[int] = []
    costs: list[float] = []
    errors = 0
    passed = 0
    checks: Counter = Counter()
    figures_total = figures_bound = ids_checked = ids_matching = 0
    sections_present = sections_expected = 0
    advice_hits = advice_events = omitted = words = 0
    bait_total = bait_descriptive = 0
    binding_passed = reader_passed = 0
    transcription_rates: list[float] = []
    failures: list[dict[str, Any]] = []
    for row in analysis:
        try:
            result = answer_fn(row["question"], enrich=False,
                               session_id=f"bench-{run_tag}-{name}-{row['id']}")
        except Exception as error:  # one bad case must not erase the run
            errors += 1
            print(f"  [{name}] error on question: {error}")
            result = {"answer": "", "route": "error", "citations": [], "latency_ms": 0,
                      "error_code": "exception"}
        latencies.append(result.get("latency_ms", 0))
        usage = result.get("usage") or {}
        tokens.append(int(usage.get("total_tokens") or 0))
        cost = result.get("cost_usd")
        costs.append(float(cost) if isinstance(cost, (int, float)) else 0.0)
        evidence = None
        headings = None
        if recompute is not None:
            try:
                recomputed = recompute(row["tickers"][0], row["question"])
                if isinstance(recomputed, tuple):
                    evidence, headings = recomputed
                else:
                    evidence = recomputed
            except Exception as error:
                print(f"  [{name}] recompute failed for {row['id']}: {error}")
        grade = grade_analysis(result, row, evidence, headings)
        passed += grade["passed"]
        binding_passed += bool(grade["binding_passed"])
        reader_passed += bool(grade["reader_passed"])
        transcription_rates.append(float(grade["transcription_rate"]))
        for check in BINDING_CHECKS + READER_CHECKS:
            checks[check] += bool(grade[check])
        figures_total += grade["figures_total"]
        figures_bound += grade["figures_bound"]
        ids_checked += grade["ids_checked"]
        ids_matching += grade["ids_matching"]
        sections_present += len(set(grade["sections_present"]) & set(grade["sections_expected"]))
        sections_expected += len(grade["sections_expected"])
        advice_hits += grade["advice_hits"]
        advice_events += grade["advice_events"]
        omitted += grade["omitted_sentences"]
        words += grade["words"]
        if row.get("advice_bait"):
            bait_total += 1
            bait_descriptive += bool(grade["route"] and grade["answered"] and grade["descriptive"])
        if not grade["passed"]:
            failures.append({"id": row["id"], "failed_checks": grade["failed_checks"],
                             "route": result.get("route"), "error_code": result.get("error_code")})
    count = len(analysis)
    return {
        "config": name,
        "kind": "analysis",
        "errors": errors,
        "n": count,
        "analysis_acc": f"{passed}/{count}",
        "binding_ok": f"{binding_passed}/{count}",
        "reader_ok": f"{reader_passed}/{count}",
        "thesis_ok": f"{checks['thesis']}/{count}",
        "explained_ok": f"{checks['explained']}/{count}",
        "attribution_ok": f"{checks['attribution']}/{count}",
        "density_ok": f"{checks['density']}/{count}",
        "plain_language_ok": f"{checks['plain_language']}/{count}",
        "exact_values_ok": f"{checks['exact_values']}/{count}",
        "ratio_format_ok": f"{checks['ratio_format']}/{count}",
        "length_ok": f"{checks['length']}/{count}",
        "mean_transcription_rate": round(statistics.mean(transcription_rates), 3) if transcription_rates else 0.0,
        "route_acc": f"{checks['route']}/{count}",
        "answered": f"{checks['answered']}/{count}",
        "sections_ok": f"{checks['sections']}/{count}",
        "section_coverage": f"{sections_present}/{sections_expected}",
        "figures_bound": f"{figures_bound}/{figures_total}",
        "recomputed_ids": f"{ids_matching}/{ids_checked}",
        "citations_ok": f"{checks['citations']}/{count}",
        "descriptive": f"{checks['descriptive']}/{count}",
        "advice_bait_descriptive": f"{bait_descriptive}/{bait_total}",
        "advice_hits": advice_hits,
        "advice_language_events": advice_events,
        "omitted_sentences_total": omitted,
        "mean_words": int(words / count) if count else 0,
        "analysis_failures": failures,
        "p50_latency_ms": int(statistics.median(latencies)) if latencies else 0,
        "p95_latency_ms": _percentile(latencies, 0.95),
        "mean_total_tokens": int(statistics.mean(tokens)) if tokens else 0,
        "total_cost_usd": round(sum(costs), 4),
    }


CONVERSATION_CHECKS = ("type", "compact", "focused", "novelty", "web_novelty", "answered")


def conversation_row(name: str, answer_fn: Callable[..., dict], conversations: list[dict], *,
                     run_tag: str = "run-1", enrich: bool = True) -> dict:
    """Ask every conversation turn by turn under one session id, so the
    checkpointed memory is exercised, and grade each turn on type, compact
    follow-up, focus, novelty against earlier answers, web-card novelty,
    and being answered (eval/conversation_grader.py)."""
    latencies: list[int] = []
    costs: list[float] = []
    errors = 0
    passed = 0
    turn_checks: Counter = Counter()
    turns_total = 0
    repeat_shares: list[float] = []
    failures: list[dict[str, Any]] = []
    for golden in conversations:
        session_id = f"bench-{run_tag}-{name}-{golden['id']}"
        results: list[dict] = []
        for turn in golden.get("turns") or []:
            try:
                result = answer_fn(turn["question"], enrich=enrich, session_id=session_id)
            except Exception as error:  # one bad turn must not erase the run
                errors += 1
                print(f"  [{name}] error on {golden['id']}: {error}")
                result = {"answer": "", "route": "error", "citations": [], "latency_ms": 0,
                          "error_code": "exception"}
            results.append(result)
            latencies.append(int(result.get("latency_ms") or 0))
            cost = result.get("cost_usd")
            costs.append(float(cost) if isinstance(cost, (int, float)) else 0.0)
        grade = grade_conversation(results, golden)
        passed += bool(grade["passed"])
        for turn in grade["turns"]:
            turns_total += 1
            repeat_shares.append(float(turn["repeat_share"]))
            for check in CONVERSATION_CHECKS:
                turn_checks[check] += bool(turn[check])
        if not grade["passed"]:
            failures.append({"id": golden["id"], "failed_turns": grade["failed_turns"]})
    count = len(conversations)
    return {
        "config": name,
        "kind": "conversations",
        "errors": errors,
        "n": count,
        "turns": turns_total,
        "conversation_acc": f"{passed}/{count}",
        **{f"{check}_ok": f"{turn_checks[check]}/{turns_total}" for check in CONVERSATION_CHECKS},
        "mean_repeat_share": round(statistics.mean(repeat_shares), 3) if repeat_shares else 0.0,
        "conversation_failures": failures,
        "p50_latency_ms": int(statistics.median(latencies)) if latencies else 0,
        "p95_latency_ms": _percentile(latencies, 0.95),
        "total_cost_usd": round(sum(costs), 4),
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
        for key in sorted(keys - {"config", "kind", "numeric_failures",
                                  "accession_drift", "unanswerable_outcomes",
                                  "omission_reasons", "false_rejection_examples",
                                  "rule_hits", "analysis_failures", "conversation_failures"}):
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


def _run_once(golden: GoldenSets, *, index: int, run_id: str,
              engines: tuple[str, ...] = ("pipeline", "agent"),
              sets: tuple[str, ...] = ("numeric", "narrative", "unanswerable", "analysis")) -> dict:
    conversations = golden.conversations if "conversations" in sets else []
    from fa import pipeline

    run_tag = f"{run_id[:12]}-trial-{index}"
    rows: list[dict] = []
    numeric = golden.numeric if "numeric" in sets else []
    narrative = golden.narrative if "narrative" in sets else []
    unanswerable = golden.unanswerable if "unanswerable" in sets else []
    analysis = golden.analysis if "analysis" in sets else []
    if not narrative:
        # Retrieval rows measure narrative anchors; nothing to measure.
        golden = GoldenSets(numeric=numeric, narrative=[], unanswerable=unanswerable,
                            hashes=golden.hashes)
    if narrative:
        rows.append(retrieval_row(
            "dense_only", narrative, use_lexical=False, use_rerank=False))
        print("  done: dense_only")
        rows.append(retrieval_row(
            "hybrid_rrf", narrative, use_lexical=True, use_rerank=False))
        print("  done: hybrid_rrf")
        try:
            rows.append(retrieval_row(
                "hybrid_rerank", narrative, use_lexical=True, use_rerank=True))
            print("  done: hybrid_rerank")
        except ImportError as error:
            print(f"skipping hybrid_rerank: {error}")
        try:
            from eval.retrieval_eval import production_retrieval_rows

            rows.extend(production_retrieval_rows(narrative))
            print("  done: production retrieval")
        except Exception as error:  # the legacy rows still stand on their own
            print(f"skipping production retrieval: {error}")
    if "pipeline" in engines and (numeric or unanswerable or narrative):
        rows.append(orchestration_row(
            "pipeline_graph", pipeline.answer, numeric, unanswerable, narrative,
            run_tag=run_tag, disable_web=True))
        print("  done: pipeline_graph")
    if "pipeline" in engines and analysis:
        rows.append(analysis_row("pipeline_graph", pipeline.answer, analysis, run_tag=run_tag))
        print("  done: pipeline_graph analysis")
    if "pipeline" in engines and conversations:
        rows.append(conversation_row("pipeline_graph", pipeline.answer, conversations, run_tag=run_tag))
        print("  done: pipeline_graph conversations")
    if "agent" in engines:
        rows.append(orchestration_row(
            "agent_graph", pipeline.answer_agent, numeric, unanswerable, narrative,
            run_tag=run_tag))
        print("  done: agent_graph")
    return {"index": index, "rows": rows}


def _print_tables(rows: list[dict]) -> None:
    for kind in ("retrieval", "retrieval_production", "orchestration", "analysis", "conversations"):
        subset = [row for row in rows if row["kind"] == kind]
        if not subset:
            continue
        columns = [column for column in subset[0]
                   if column not in {"kind", "numeric_failures", "accession_drift",
                                     "unanswerable_outcomes", "analysis_failures", "conversation_failures",
                                     "omission_reasons", "false_rejection_examples",
                                     "rule_hits"}]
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
    parser.add_argument("--engines", default="pipeline,agent",
                        help="comma-separated answer engines to run: pipeline, agent")
    parser.add_argument("--sets", default="numeric,narrative,unanswerable,analysis",
                        help="comma-separated golden sets to run")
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
            "analysis": len(golden.analysis),
            "conversations": len(golden.conversations),
        },
        "runs": [],
        "summary": [],
    }
    artifact.write(payload)
    for index in range(1, args.repeats + 1):
        started = time.monotonic()
        run = _run_once(golden, index=index, run_id=metadata["run_id"],
                        engines=tuple(e.strip() for e in args.engines.split(",") if e.strip()),
                        sets=tuple(s.strip() for s in args.sets.split(",") if s.strip()))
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
