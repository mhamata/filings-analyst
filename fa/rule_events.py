"""Record every verifier decision so the rules can be graded, not guessed at.

Each check the verifier makes on a sentence (does it cite a block, does its
figure bind to the passage, is a name in the passage, ...) is an event:
which rule, pass or fail, the sentence, the token, the reason, and the
evidence excerpt the decision was made against. Events are collected per
request in a ContextVar, returned with the result, and stored beside the
query log so a grader (model or human) can later ask: was this decision
right? Recording is a no-op when no collector is active (tests, tools).
"""
from __future__ import annotations

import re
from contextvars import ContextVar

_COLLECTOR: ContextVar[list | None] = ContextVar("rule_events", default=None)
# A statement report records a decision per cited sentence and per
# withheld one; the cap leaves room for the narrative rules beside them.
MAX_EVENTS = 240
RULES = (
    "citation_required", "citation_known", "quote_verbatim", "attribution_person",
    "attribution_question", "figure_bound", "count_bound", "name_in_passage",
    "fact_marker", "fact_identity", "fact_period", "fact_company", "fact_metric",
    "fact_value", "fact_unit", "sentence_removed", "answer_refused",
    "web_source_tier", "web_no_citation", "web_figure_rule",
    # statement analysis: computed figures and the descriptive-only boundary
    "derived_value", "derived_period", "derived_inputs", "advice_language",
    "citation_only_sentence",
)


def start():
    """Begin collecting for the current context; returns a token for drain()."""
    return _COLLECTOR.set([])


def drain(token) -> list[dict]:
    """Return the collected events and restore the previous collector."""
    events = list(_COLLECTOR.get() or [])
    _COLLECTOR.reset(token)
    return events


def active() -> bool:
    return _COLLECTOR.get() is not None


def record(rule: str, decision: str, sentence: str = "", *, token: str | None = None,
           reason: str | None = None, block: int | None = None, path: str | None = None,
           evidence: str | None = None, **extra) -> None:
    """Append one decision; silently ignored when nothing is collecting."""
    events = _COLLECTOR.get()
    if events is None or len(events) >= MAX_EVENTS:
        return
    event = {
        "rule": rule,
        "decision": "fail" if decision == "fail" else "pass",
        "sentence": " ".join(str(sentence or "").split())[:400],
        "token": (str(token)[:80] if token else None),
        "reason": (str(reason)[:300] if reason else None),
        "block": block,
        "path": path,
        "evidence": (" ".join(str(evidence).split())[:500] if evidence else None),
    }
    for key, value in extra.items():
        if value is not None:
            event[key] = value
    events.append(event)


def excerpt(text: str, token: str | None, width: int = 220) -> str:
    """The passage around the first occurrence of a token's digits, or its head."""
    text = " ".join(str(text or "").split())
    if not text:
        return ""
    digits = re.search(r"\d[\d,]*(?:\.\d+)?", token or "")
    if digits:
        found = text.find(digits.group(0))
        if found >= 0:
            return text[max(0, found - width):found + width]
    return text[:2 * width]
