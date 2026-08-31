"""Behavior tests for question gating and graph-session lifecycle."""
from ui import chat_state
from ui.data import QueryReadiness


def test_missing_prerequisite_does_not_add_or_count_a_question():
    state = {"messages": [], "questions_asked": 3, "awaiting_answer": False}
    readiness = QueryReadiness(False, "api_key_required", "Add a key.")

    queued = chat_state.queue_question(state, "What was revenue?", readiness, 40)

    assert (queued, state["messages"], state["questions_asked"]) == (False, [], 3)


def test_executable_question_is_added_and_counted_once():
    state = {"messages": [], "questions_asked": 0, "awaiting_answer": False}
    readiness = QueryReadiness(True, "ready", "Ready.")

    queued = chat_state.queue_question(state, " What was revenue? ", readiness, 40)

    assert (queued, state["messages"], state["questions_asked"]) == (
        True, [{"role": "user", "content": "What was revenue?"}], 1)


def test_new_conversation_resets_messages_and_checkpoint_but_not_quota():
    state = {
        "messages": [{"role": "user", "content": "old"}],
        "questions_asked": 7,
        "awaiting_answer": True,
        "session_id": "old-checkpoint",
        "pending_question": "stale",
    }

    chat_state.reset_conversation(state, session_id_factory=lambda: "new-checkpoint")

    assert (state["messages"], state["session_id"], state["questions_asked"]) == (
        [], "new-checkpoint", 7)


def test_limit_is_enforced_without_queuing_the_question():
    state = {"messages": [], "questions_asked": 40, "awaiting_answer": False}
    readiness = QueryReadiness(True, "ready", "Ready.")

    queued = chat_state.queue_question(state, "What was revenue?", readiness, 40)

    assert (queued, state.get("rate_limited"), state["messages"]) == (False, True, [])
