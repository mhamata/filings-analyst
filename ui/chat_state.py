"""Pure chat-session transitions used by the Streamlit shell and tests."""
from __future__ import annotations

import uuid
from collections.abc import Callable, MutableMapping

from ui.data import QueryReadiness


def reset_conversation(
    state: MutableMapping,
    session_id_factory: Callable[[], str] = lambda: uuid.uuid4().hex,
) -> None:
    """Start a genuinely new graph checkpoint without resetting abuse limits."""
    state["messages"] = []
    state["awaiting_answer"] = False
    state["session_id"] = session_id_factory()
    state.pop("pending_question", None)
    state.pop("answer_error", None)


# Outcomes that gave the user no answer and cost no answer work worth
# metering: the session counter gives the question back.
REFUNDABLE_ROUTES = frozenset({
    "out_of_scope", "service_busy", "service_error", "setup_required",
    "invalid_request",
})


def queue_question(
    state: MutableMapping,
    question: str,
    readiness: QueryReadiness,
    question_limit: int,
    *,
    charge: bool = True,
) -> bool:
    """Queue only executable questions; setup failures do not consume quota.

    A question typed before setup is complete is held, not discarded, so the
    user can send it with one click once a key is in place. charge=False
    re-queues a question after a refusal or failure without counting it twice.
    """
    cleaned = question.strip()
    if not cleaned:
        return False
    if not readiness.ready:
        state["setup_notice"] = readiness.message
        state["held_question"] = cleaned
        return False
    if charge and int(state.get("questions_asked", 0)) >= question_limit:
        state["rate_limited"] = True
        return False
    state.setdefault("messages", []).append({"role": "user", "content": cleaned})
    state["awaiting_answer"] = True
    if charge:
        state["questions_asked"] = int(state.get("questions_asked", 0)) + 1
    state.pop("setup_notice", None)
    state.pop("held_question", None)
    return True


def should_refund(result: MutableMapping) -> bool:
    return str(result.get("route") or "") in REFUNDABLE_ROUTES


def refund_question(state: MutableMapping) -> None:
    state["questions_asked"] = max(0, int(state.get("questions_asked", 0)) - 1)


# ----------------------------------------------------------- answer progress --

DRAFT_EVENT = "Drafting with citations"
REDRAFT_LABEL = "Verifier flagged an issue · redrafting"
# Shown once the verified answer is on screen and only the optional web
# background is still running.
ANSWER_READY_LABEL = "Answer ready · searching the web for background"


def stage_label(event_label: str, drafts_seen: int) -> str:
    """The status line narrates the pipeline honestly: a second draft only
    ever happens because verification sent feedback, so say that instead of
    silently restarting. The draft text itself is never shown until every
    check passes - words that could be retracted create anxiety, not trust."""
    if event_label == DRAFT_EVENT and drafts_seen > 1:
        return REDRAFT_LABEL
    return event_label


def writing_pulse(word_count: int) -> str:
    """A liveness signal for the longest stage, without exposing the draft."""
    return f"{DRAFT_EVENT} · about {word_count} words"
