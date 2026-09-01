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


def test_a_second_draft_is_narrated_as_verifier_feedback():
    from ui.chat_state import REDRAFT_LABEL, stage_label

    assert stage_label("Drafting with citations", 1) == "Drafting with citations"
    assert stage_label("Drafting with citations", 2) == REDRAFT_LABEL
    assert stage_label("Verifying the numbers", 2) == "Verifying the numbers"


def test_writing_pulse_reports_progress_without_content():
    from ui.chat_state import writing_pulse

    assert writing_pulse(120) == "Drafting with citations · about 120 words"
