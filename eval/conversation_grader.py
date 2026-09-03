"""Deterministic grading for multi-turn conversations.

A single-question benchmark cannot see the two failures a reader meets in
a session: the third answer restating the second, and a narrow follow-up
("why did operating cash flow drop") answered with the full report. Each
golden conversation is asked turn by turn under one session id, so the
checkpointed memory is exercised, and every turn is graded on:

- type: the expected kind of answer (narrative prose, a statement report of
  a given frame, or an explain_change bridge);
- compact: a report that follows an earlier report in the session, or any
  explain_change answer, shows no headline table or statement charts;
- focused: an explain_change answer stays under 400 words and five headings;
- novelty: at most 15 percent of the answer's sentences restate a sentence
  of an earlier answer in the session (token Jaccard 0.8);
- web novelty: the web card repeats no source shown earlier in the session;
- answered: the turn is an answer, not a refusal or a failure.

A conversation passes when every turn passes.
"""
from __future__ import annotations

from typing import Any

from fa import session_memory

MAX_FOCUSED_WORDS = 400
MAX_FOCUSED_HEADINGS = 5
MAX_REPEAT_SHARE = 0.15


def _type_of(result: dict) -> str:
    report = result.get("report") or {}
    frame = (report.get("frame") or {}).get("key")
    if result.get("route") == "analysis" and frame == "explain_change":
        return "explain_change"
    if result.get("route") == "analysis":
        return "analysis"
    return str(result.get("route") or "")


def grade_turn(result: dict, expected: dict, earlier_answers: list[str],
               earlier_urls: set[str], index: int, prior_report: bool) -> dict[str, Any]:
    answer = str(result.get("answer") or "")
    report = result.get("report") or {}
    kind = _type_of(result)
    expected_type = expected.get("expected_type")
    type_ok = kind == expected_type if expected_type else True
    if expected.get("expected_frame") and type_ok:
        type_ok = (report.get("frame") or {}).get("key") == expected["expected_frame"]
    if expected.get("focus_line") and kind == "explain_change":
        type_ok = type_ok and (report.get("change") or {}).get("line") == expected["focus_line"]
    needs_compact = bool(report) and (kind == "explain_change" or prior_report)
    compact_ok = bool(report.get("compact")) if needs_compact else True
    headings = sum(1 for line in answer.split("\n") if line.strip().endswith(":"))
    words = len(session_memory._MARKER_RE.sub("", answer).split())
    focused_ok = (words <= MAX_FOCUSED_WORDS and headings <= MAX_FOCUSED_HEADINGS) if kind == "explain_change" else True
    sentences = session_memory.sentences_of(answer)
    earlier = [s for text in earlier_answers for s in session_memory.sentences_of(text)]
    repeated = 0
    for sentence in sentences:
        if earlier and max(session_memory.similarity(sentence, old) for old in earlier) >= session_memory.REPEAT_THRESHOLD:
            repeated += 1
    repeat_share = (repeated / len(sentences)) if sentences else 0.0
    novelty_ok = repeat_share <= MAX_REPEAT_SHARE
    urls = {str(s.get("url")) for s in ((result.get("enrichment") or {}).get("sources") or []) if s.get("url")}
    web_novelty_ok = not (urls & earlier_urls)
    answered = not (result.get("verification_failed") or result.get("evidence_unavailable")
                    or result.get("error_code"))
    checks = {"type": type_ok, "compact": compact_ok, "focused": focused_ok, "novelty": novelty_ok,
              "web_novelty": web_novelty_ok, "answered": answered}
    return {
        **checks,
        "passed": all(checks.values()),
        "failed_checks": [name for name, ok in checks.items() if not ok],
        "kind": kind,
        "words": words,
        "headings": headings,
        "repeat_share": round(repeat_share, 3),
        "urls": sorted(urls),
        "turn": index,
    }


def grade_conversation(results: list[dict], golden: dict) -> dict[str, Any]:
    """Grade every turn of one conversation in order."""
    turns = golden.get("turns") or []
    graded: list[dict] = []
    earlier_answers: list[str] = []
    earlier_urls: set[str] = set()
    prior_report = False
    for index, (result, expected) in enumerate(zip(results, turns), 1):
        grade = grade_turn(result, expected, earlier_answers, earlier_urls, index, prior_report)
        graded.append(grade)
        earlier_answers.append(str(result.get("answer") or ""))
        earlier_urls |= set(grade["urls"])
        prior_report = prior_report or bool(result.get("report"))
    return {
        "id": golden.get("id"),
        "turns": graded,
        "passed": bool(graded) and all(turn["passed"] for turn in graded) and len(graded) == len(turns),
        "failed_turns": [{"turn": t["turn"], "failed_checks": t["failed_checks"], "kind": t["kind"]}
                         for t in graded if not t["passed"]],
    }
