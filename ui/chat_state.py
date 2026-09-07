"""Pure chat-session transitions used by the Streamlit shell and tests.

The constants and helpers the HTTP API also needs (refund routes, status
labels) live in ``fa.present.chat``; they are re-exported here so the shell
and the existing tests keep their import paths."""
from __future__ import annotations

import uuid
from collections.abc import Callable, MutableMapping

from fa.present.chat import (  # noqa: F401
    ANSWER_READY_LABEL,
    DRAFT_EVENT,
    REDRAFT_LABEL,
    REFUNDABLE_ROUTES,
    should_refund,
    stage_label,
    writing_pulse,
)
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


def refund_question(state: MutableMapping) -> None:
    state["questions_asked"] = max(0, int(state.get("questions_asked", 0)) - 1)
