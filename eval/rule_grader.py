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
            "sentence_removed", "web_figure_rule", "web_source_tier",
            "derived_value", "derived_period", "derived_inputs", "advice_language",
            "citation_only_sentence", "figure_named", "interpretation", "figure_density",
            "attribution_repeat", "label_transcription", "exact_values", "report_length",
            "repetition")

JUDGE_SYSTEM = """You audit an automatic verifier for SEC filing answers. You are shown one
sentence from a draft answer, one token the verifier examined, the rule that
examined it, and the excerpt of the cited filing passage the verifier had.
Judge ONLY the question the rule asks about that token, not the rest of the
sentence:
- supported: the excerpt establishes it (a rounded figure, a paraphrase, or a
  distributive sentence like "A and B ... for X and Y, respectively" counts)
- unsupported: the excerpt contradicts it or does not contain it
- cannot_tell: the excerpt is too short or unrelated to decide
Give a one-sentence note."""

# What each rule is asking, so the judge grades the decision the rule made and
# not some other claim in the same sentence.
RULE_QUESTIONS = {
    "figure_bound": "Does the excerpt state this figure (value, unit, and what it measures, for the "
                    "period the sentence gives)? Rounding to the sentence's precision is fine.",
    "count_bound": "Does the excerpt state this count of the same thing the sentence counts?",
    "name_in_passage": "Does this name, product, rule number, or identifier appear in the excerpt? "
                       "Ignore every other figure in the sentence.",
    "quote_verbatim": "Does the excerpt contain this quoted text, allowing only whitespace, "
                      "punctuation, and table-formatting differences?",
    "attribution_person": "Does the excerpt attribute a statement to this named person?",
    "attribution_question": "Does the excerpt attribute a statement to this named person?",
    "citation_required": "Is the sentence's content stated in the excerpt? (The verifier removed it "
                         "for lacking a citation; you judge whether the content itself was supported.)",
    "sentence_removed": "Is the whole sentence supported by the excerpt?",
    "web_figure_rule": "Does the unit state a figure that the card policy forbids (a company financial "
                       "result from a press source, or any figure from a community source)? Answer "
                       "supported if the removal was right, unsupported if the unit carried no such figure.",
    "web_source_tier": "Was the unit's only source outside the allowed tiers? Answer supported if the "
                       "removal was right.",
    "derived_value": "Does the sentence state the computed figure the marker names (value in that "
                     "fact's unit, rounded to the sentence's precision)? The evidence shows the "
                     "fact's label, period, value, and formula.",
    "derived_period": "Does the sentence name the period the computed figure belongs to (its "
                      "quarter or fiscal-year label, its end date, or a year-ago reference to a "
                      "named later period)?",
    "derived_inputs": "Does the sentence name what the computed figure measures (the ratio or the "
                      "line and the kind of change), and could the figure be recomputed from its "
                      "inputs? Answer supported if the verifier's decision was right.",
    "advice_language": "Is the sentence a recommendation, a valuation opinion, a price target, or "
                       "a prediction about the stock (as opposed to a description of what the "
                       "figures or the filing say)? Answer supported if removing it was right.",
    "figure_named": "Does the sentence make clear, in its own words, what the cited figure measures "
                    "(the line or ratio the marker stands for), even without the catalog's label?",
    "interpretation": "Is this figure-free sentence a fair reading of the figures and passages in "
                      "its paragraph, adding no new fact, attribution, or recommendation?",
    "figure_density": "Would a reader follow this sentence or paragraph more easily with fewer "
                      "figures? Answer yes if it reads as a list of numbers.",
    "attribution_repeat": "Does the paragraph repeat \"Management says\" or the company's name as the "
                          "opener of more than one sentence where one attribution would do?",
    "label_transcription": "Does the sentence copy a computed fact's label (\"growth, year over year "
                           "was\") instead of saying in plain words what the figure measures?",
    "repetition": "Does this sentence restate something an earlier answer in the same conversation "
                  "already told the reader, rather than adding to it or referring back briefly?",
    "report_length": "Is the report longer than a reader needs to get the answer and its reasons? "
                     "Answer yes if a section repeats what another already said.",
    "exact_values": "Does the report show more than one exact as-filed value in parentheses "
                    "where rounded figures would read better?",
    "citation_only_sentence": "Is the sentence nothing but citation markers with no words? Answer "
                              "supported if removing it was right.",
}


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
               where e.created_at > now() - (%s * interval '1 hour')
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
    user = (f"QUESTION: {event.get('question')}\n\nRULE: {event['rule']} - "
            f"{RULE_QUESTIONS.get(event['rule'], 'Is the sentence supported by the excerpt?')}\n\n"
            f"SENTENCE: {event['sentence']}\n\n"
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
