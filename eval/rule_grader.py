"""Grade recorded verifier decisions: was each pass or fail the right call?

Reads rule_events (joined to their queries) from the database, samples fails
and passes per rule, and asks a judge model whether the sentence is supported
by the evidence excerpt the verifier saw. A failed sentence the judge finds
supported is a false rejection; a passed sentence the judge finds unsupported
is a false accept. The output is a per-rule scorecard plus the false
rejections as candidate lines for the labeled corpus. Paid: one judge call
per sampled event. Usage:

    python -m eval.rule_grader --since-hours 48 --per-rule 20
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from fa import db
from fa.config import settings

RESULTS_DIR = Path(__file__).resolve().parent / "results"
GRADABLE = ("figure_bound", "count_bound", "name_in_passage", "quote_verbatim",
            "attribution_person", "attribution_question", "citation_required",
            "sentence_removed", "web_figure_rule", "web_source_tier")

JUDGE_SYSTEM = """You audit an automatic verifier for SEC filing answers. You are shown one
sentence from a draft answer, one token the verifier examined (a figure, a
name, a quote, or a speaker), and the excerpt of the cited filing passage the
verifier had. Decide whether the sentence's claim about that token is
supported by the excerpt:
- supported: the excerpt states it (a rounded figure, a paraphrase, or a
  distributive sentence like "A and B ... for X and Y, respectively" counts)
- unsupported: the excerpt contradicts it or does not contain it
- cannot_tell: the excerpt is too short or unrelated to decide
Give a one-sentence note."""


class Grade(BaseModel):
    verdict: str = Field(pattern="^(supported|unsupported|cannot_tell)$")
    note: str = ""


def fetch_events(since_hours: float, per_rule: int, rules: tuple[str, ...]) -> list[dict]:
    conn = db.connect()
    try:
        rows = conn.execute(
            """select e.id, e.rule, e.decision, e.sentence, e.token, e.reason, e.evidence,
                      e.figures_present, e.quote_covered, q.question, e.created_at
               from rule_events e join queries q on q.id = e.query_id
               where e.created_at > now() - make_interval(hours => %s)
                 and e.sentence is not null and e.rule = any(%s)
               order by e.created_at desc""",
            (since_hours, list(rules))).fetchall()
    finally:
        conn.close()
    keys = ("id", "rule", "decision", "sentence", "token", "reason", "evidence",
            "figures_present", "quote_covered", "question", "created_at")
    events = [dict(zip(keys, row)) for row in rows]
    sampled: list[dict] = []
    seen: dict[tuple[str, str], int] = defaultdict(int)
    for event in events:
        key = (event["rule"], event["decision"])
        if seen[key] >= per_rule:
            continue
        seen[key] += 1
        sampled.append(event)
    return sampled


def grade(event: dict) -> dict:
    model = ChatOpenAI(model=settings.fast_model).with_structured_output(Grade)
    user = (f"QUESTION: {event.get('question')}\n\nSENTENCE: {event['sentence']}\n\n"
            f"TOKEN EXAMINED: {event.get('token') or '(whole sentence)'}\n\n"
            f"VERIFIER DECISION: {event['decision']} ({event.get('reason') or 'passed'})\n\n"
            f"CITED PASSAGE EXCERPT:\n{event.get('evidence') or '(none recorded)'}")
    try:
        verdict = model.invoke([{"role": "system", "content": JUDGE_SYSTEM},
                                {"role": "user", "content": user}]).model_dump()
    except Exception as error:
        verdict = {"verdict": "cannot_tell", "note": f"judge error: {error}"}
    return verdict


def classify(decision: str, verdict: str) -> str:
    if verdict == "cannot_tell":
        return "ungraded"
    if decision == "fail":
        return "false_rejection" if verdict == "supported" else "correct_rejection"
    return "false_accept" if verdict == "unsupported" else "correct_accept"


def run(since_hours: float, per_rule: int, rules: tuple[str, ...]) -> Path:
    events = fetch_events(since_hours, per_rule, rules)
    scorecard: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    graded = []
    for event in events:
        verdict = grade(event)
        outcome = classify(event["decision"], verdict["verdict"])
        scorecard[event["rule"]][outcome] += 1
        graded.append({**{k: (v.isoformat() if hasattr(v, "isoformat") else v)
                          for k, v in event.items()}, "judge": verdict, "outcome": outcome})
        print(f"{event['rule']:22} {event['decision']:4} -> {outcome:18} | {str(event.get('token'))[:28]:28} | {verdict['note'][:70]}")
    summary = {}
    for rule, counts in scorecard.items():
        fails = counts["false_rejection"] + counts["correct_rejection"]
        passes = counts["false_accept"] + counts["correct_accept"]
        summary[rule] = {
            **dict(counts),
            "rejection_precision": round(counts["correct_rejection"] / fails, 2) if fails else None,
            "accept_precision": round(counts["correct_accept"] / passes, 2) if passes else None,
        }
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = RESULTS_DIR / f"rule-grades-{stamp}.json"
    path.write_text(json.dumps({"since_hours": since_hours, "per_rule": per_rule,
                                "summary": summary, "graded": graded}, indent=1, default=str))
    candidates = RESULTS_DIR / f"rule-grades-{stamp}-false-rejections.jsonl"
    candidates.write_text("".join(
        json.dumps({"rule": g["rule"], "sentence": g["sentence"], "token": g["token"],
                    "evidence": g["evidence"], "note": g["judge"]["note"]}) + "\n"
        for g in graded if g["outcome"] == "false_rejection"))
    print("\nscorecard:", json.dumps(summary, indent=1))
    print("written:", path)
    return path


def main(argv: list[str] | None = None) -> Path:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since-hours", type=float, default=48)
    parser.add_argument("--per-rule", type=int, default=20, help="events per rule and decision")
    parser.add_argument("--rules", default=",".join(GRADABLE))
    args = parser.parse_args(argv)
    return run(args.since_hours, args.per_rule, tuple(r for r in args.rules.split(",") if r))


if __name__ == "__main__":
    main()
