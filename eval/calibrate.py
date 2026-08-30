"""Judge calibration: agreement between the LLM judge and the human grades.

    python -m eval.calibrate

Joins eval/calibration_set.jsonl (judge scores) with eval/human_grades.jsonl
(your grades) and reports per-metric agreement plus one headline number. The
protocol (PRD 13.6): trust the judge's columns only above 85 percent headline
agreement; below that, tighten the judge rubric and re-run. Signed bias is
reported so a systematically lenient or harsh judge is visible, not just a
noisy one.
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
SET_PATH = EVAL_DIR / "calibration_set.jsonl"
GRADES_PATH = EVAL_DIR / "human_grades.jsonl"
OUTPUT = EVAL_DIR / "results" / "calibration.json"

TOLERANCE = 0.2          # score metrics agree when within this
THRESHOLD = 0.85         # trust the judge above this headline agreement


def agreement_stats(pairs: list[tuple[dict, dict]]) -> dict:
    """Per-metric and headline agreement for (judge, human) score pairs.

    Pure so it is unit-testable: score metrics agree within TOLERANCE,
    correctness agrees exactly (with a separate within-one rate), abstention
    agrees as a boolean. Headline = mean of the three primary agreement rates
    (faithfulness, citation precision, exact correctness).
    """
    def rate(values: list[bool]) -> float:
        return round(sum(values) / len(values), 3) if values else 0.0

    faith = [abs(j["faithfulness"] - h["faithfulness"]) <= TOLERANCE
             for j, h in pairs]
    cite = [abs(j["citation_precision"] - h["citation_precision"]) <= TOLERANCE
            for j, h in pairs]
    correct_exact = [j["correctness"] == h["correctness"] for j, h in pairs]
    correct_near = [abs(j["correctness"] - h["correctness"]) <= 1 for j, h in pairs]
    abstain = [bool(j["abstained"]) == bool(h["abstained"]) for j, h in pairs]

    def bias(key: str) -> float:
        return round(statistics.mean(j[key] - h[key] for j, h in pairs), 3)

    headline = round((rate(faith) + rate(cite) + rate(correct_exact)) / 3, 3)
    return {
        "n": len(pairs),
        "faithfulness_agreement": rate(faith),
        "faithfulness_bias": bias("faithfulness"),
        "citation_precision_agreement": rate(cite),
        "citation_precision_bias": bias("citation_precision"),
        "correctness_exact_agreement": rate(correct_exact),
        "correctness_within_one": rate(correct_near),
        "abstention_agreement": rate(abstain),
        "headline_agreement": headline,
        "judge_trusted": headline >= THRESHOLD,
    }


def main() -> None:
    if not SET_PATH.exists():
        raise SystemExit("No calibration set. Run: python -m eval.build_calibration_set")
    if not GRADES_PATH.exists():
        raise SystemExit("No human grades yet. Grade first: "
                         "streamlit run eval/grade_app.py --server.port 8518")

    judge_by_id = {r["id"]: r["judge"] for r in map(json.loads, open(SET_PATH))}
    humans = [json.loads(line) for line in open(GRADES_PATH)]
    latest_human = {h["id"]: h for h in humans}  # regrades: last one wins

    pairs = [(judge_by_id[i], h) for i, h in latest_human.items() if i in judge_by_id]
    if len(pairs) < len(judge_by_id):
        print(f"note: {len(judge_by_id) - len(pairs)} of {len(judge_by_id)} "
              "records are ungraded; agreement below covers the graded ones.")

    stats = agreement_stats(pairs)
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(json.dumps(stats, indent=1))

    print(f"\ngraded pairs: {stats['n']}")
    print(f"faithfulness        agreement {stats['faithfulness_agreement']:.0%}  "
          f"(judge bias {stats['faithfulness_bias']:+.2f})")
    print(f"citation precision  agreement {stats['citation_precision_agreement']:.0%}  "
          f"(judge bias {stats['citation_precision_bias']:+.2f})")
    print(f"correctness         exact {stats['correctness_exact_agreement']:.0%}, "
          f"within one {stats['correctness_within_one']:.0%}")
    print(f"abstention          agreement {stats['abstention_agreement']:.0%}")
    print(f"\nheadline agreement: {stats['headline_agreement']:.0%} "
          f"(threshold {THRESHOLD:.0%})")
    print("verdict:", "judge columns are trustworthy; cite this number in the report"
          if stats["judge_trusted"] else
          "below threshold; tighten the judge rubric and re-run calibration")
    print(f"written: {OUTPUT}")


if __name__ == "__main__":
    main()
