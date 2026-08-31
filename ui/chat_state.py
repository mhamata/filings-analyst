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


def queue_question(
    state: MutableMapping,
    question: str,
    readiness: QueryReadiness,
    question_limit: int,
) -> bool:
    """Queue only executable questions; setup failures do not consume quota."""
    cleaned = question.strip()
    if not cleaned:
        return False
    if not readiness.ready:
        state["setup_notice"] = readiness.message
        return False
    if int(state.get("questions_asked", 0)) >= question_limit:
        state["rate_limited"] = True
        return False
    state.setdefault("messages", []).append({"role": "user", "content": cleaned})
    state["awaiting_answer"] = True
    state["questions_asked"] = int(state.get("questions_asked", 0)) + 1
    state.pop("setup_notice", None)
    return True
