"""Build the judge-calibration set (PRD 13.6, addendum Section 4 protocol).

Thirty answers with deliberate quality spread: the 12 narrative golden
questions through BOTH engines (the agent's looser citation discipline gives
the variance a calibration needs), plus 6 unanswerable questions through the
pipeline so abstention judgment gets calibrated too. Each record stores the
question, reference, answer, the exact context the generator saw, and the
judge's scores.

The human grades the same records blind (the grading app never displays the
judge's scores); eval/calibrate.py then reports agreement.

    python -m eval.build_calibration_set
"""
from __future__ import annotations

import json
import random
from pathlib import Path

from eval.judge import judge
from fa import pipeline

OUTPUT = Path(__file__).resolve().parent / "calibration_set.jsonl"
GOLDEN_DIR = Path(__file__).resolve().parent


def _load(name: str) -> list[dict]:
    return [json.loads(line) for line in open(GOLDEN_DIR / name)]


def build() -> list[dict]:
    random.seed(5)
    narrative = _load("golden_narrative.jsonl")
    unanswerable = random.sample(_load("golden_unanswerable.jsonl"), 6)

    jobs = ([(row, "pipeline", pipeline.answer) for row in narrative] +
            [(row, "agent", pipeline.answer_agent) for row in narrative] +
            [(row, "pipeline", pipeline.answer) for row in unanswerable])

    records = []
    for golden, engine, answer_fn in jobs:
        kwargs = {"enrich": False} if answer_fn is pipeline.answer else {}
        result = answer_fn(golden["question"], include_context=True,
                           session_id=f"calib-{engine}-{golden['id']}", **kwargs)
        context_text = "\n\n".join(
            f"[{b['n']}] {b['header']}\n{b['text']}"
            for b in result.get("context_blocks", []))
        verdict = judge(golden["question"], result["answer"], context_text,
                        golden.get("reference_answer"))
        records.append({
            "id": f"{golden['id']}::{engine}",
            "golden_id": golden["id"],
            "engine": engine,
            "kind": golden["kind"],
            "question": golden["question"],
            "reference": golden.get("reference_answer"),
            "answer": result["answer"],
            "context_text": context_text[:40000],
            "route": result["route"],
            "judge": verdict,
        })
        print(f"  built {records[-1]['id']} ({len(records)}/{len(jobs)})", flush=True)
    return records


if __name__ == "__main__":
    rows = build()
    with open(OUTPUT, "w") as handle:
        for row in rows:
            handle.write(json.dumps(row, default=str) + "\n")
    print(f"{len(rows)} calibration records -> {OUTPUT}")
