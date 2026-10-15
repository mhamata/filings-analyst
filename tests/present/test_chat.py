"""The status line narrates the pipeline honestly, and the outcomes that
gave no answer give the question back."""
from fa.present import chat


def test_a_second_draft_is_narrated_as_verifier_feedback():
    assert chat.stage_label("Drafting with citations", 1) == "Drafting with citations"
    assert chat.stage_label("Drafting with citations", 2) == chat.REDRAFT_LABEL
    assert chat.stage_label("Verifying the numbers", 2) == "Verifying the numbers"
    assert chat.REDRAFT_LABEL == "Verifier flagged an issue · redrafting"


def test_writing_pulse_reports_progress_without_content():
    assert chat.writing_pulse(120) == "Drafting with citations · about 120 words"


def test_the_answer_ready_label_covers_the_web_search():
    assert chat.ANSWER_READY_LABEL == "Answer ready · searching the web for background"


def test_the_status_line_starts_reading_and_ends_done():
    assert chat.READING_LABEL == "Reading the filings"
    assert chat.DONE_LABEL == "Done"
    assert chat.SERVICE_UNAVAILABLE_LABEL == "Service unavailable"


def test_a_rejected_server_key_is_the_operators_service_error():
    assert chat.provider_auth_failure(user_key=False) == {
        "route": "service_error", "error_code": "provider_auth",
        "message": "The answer service's model key was rejected; the operator needs to update it."}


def test_a_rejected_visitor_key_is_the_visitors_setup_to_fix():
    assert chat.provider_auth_failure(user_key=True) == {
        "route": "setup_required", "error_code": "provider_auth",
        "message": "Your API key was rejected; check it and try again."}


def test_both_rejected_key_outcomes_give_the_question_back():
    assert all(chat.should_refund(chat.provider_auth_failure(user_key=user_key))
               for user_key in (False, True))


def test_outcomes_that_gave_no_answer_are_refunded():
    for route in ("out_of_scope", "service_busy", "service_error", "setup_required", "invalid_request"):
        assert chat.should_refund({"route": route}), route
    assert chat.REFUNDABLE_ROUTES == frozenset({
        "out_of_scope", "service_busy", "service_error", "setup_required", "invalid_request",
        "refusal",
    })
    assert not chat.should_refund({"route": "numeric"})
    assert not chat.should_refund({"route": "quota_exceeded"})
    assert not chat.should_refund({})


def test_event_labels_match_the_pipeline_for_the_shared_nodes():
    from fa import pipeline

    for node, label in pipeline._EVENT_LABELS.items():
        assert chat.EVENT_LABELS[node] == label, node


def test_the_numeric_fallback_node_has_words_and_unknown_nodes_pass_through():
    assert chat.EVENT_LABELS["numeric_fallback"] == "Searching the filings for the figure"
    assert chat.node_label("numeric_fallback") == "Searching the filings for the figure"
    assert chat.node_label("generate") == chat.DRAFT_EVENT
    assert chat.node_label("mystery_node") == "mystery_node"


def test_the_session_limit_message_names_the_limit():
    assert chat.session_limit_message(40) == (
        "Session limit reached (40 questions). Start a new browser session later or contact "
        "the operator for access.")
