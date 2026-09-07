"""One click to recover from a refusal or failure, in words."""
from fa.present import actions

RECOVERIES = [
    {"kind": "switch_ticker", "ticker": "nvda"},
    {"kind": "retry"},
    {"kind": "ask_instead", "question": "What did AAPL's latest earnings press release say?"},
    {"kind": "ingest", "ticker": "NVDA"},
]


def test_one_button_per_recovery_in_order():
    presented = actions.presented_actions({"next_actions": RECOVERIES}, can_ingest=True)
    assert [action["label"] for action in presented] == [
        "Switch to NVDA and ask again",
        "Retry this question",
        "What did AAPL's latest earnings press release say?",
        "Ingest NVDA now",
    ]
    assert [action["kind"] for action in presented] == ["switch_ticker", "retry", "ask_instead", "ingest"]
    assert presented[0]["ticker"] == "NVDA" and presented[3]["ticker"] == "NVDA"
    assert presented[2]["question"] == "What did AAPL's latest earnings press release say?"
    assert all(action["caption"] is None for action in presented)


def test_silent_without_actions():
    assert actions.presented_actions({"next_actions": []}) == []
    assert actions.presented_actions({}) == []
    assert actions.actions_note({}) is None


def test_ingest_is_offered_only_where_the_deployment_allows_it():
    assert actions.presented_actions({"next_actions": [{"kind": "ingest", "ticker": "NVDA"}]}) == []
    assert actions.presented_actions({"next_actions": [{"kind": "ingest", "ticker": "NVDA"}]},
                                     can_ingest=True)[0]["label"] == "Ingest NVDA now"


def test_a_pending_filing_is_a_caption_not_a_button():
    (pending,) = actions.presented_actions({"next_actions": [
        {"kind": "pending_filing", "accession": "0001783879-26-000041", "status": "queued"}]})
    assert pending["label"] is None
    assert pending["caption"] == ("The newest requested filing (0001783879-26-000041) is queued in "
                                  "the index and becomes answerable when ingestion finishes.")
    (default,) = actions.presented_actions({"next_actions": [
        {"kind": "pending_filing", "accession": "0001783879-26-000041"}]})
    assert "is pending in the index" in default["caption"]
    assert default["status"] == "pending"


def test_retry_and_switch_are_free_and_ask_instead_is_charged():
    switch, retry, ask, _ingest = actions.presented_actions({"next_actions": RECOVERIES}, can_ingest=True)
    assert switch["charge"] is False and retry["charge"] is False
    assert ask["charge"] is True


def test_the_restate_note_appears_only_when_the_answer_fell_short():
    restated = {"next_actions": [{"kind": "ask_instead", "question": "What was revenue?"}]}
    assert actions.actions_note({**restated, "verification_failed": True}) == (
        "If you meant one of these, click it to ask; or restate the question with the line, "
        "the period, and the filing you have in mind.")
    assert actions.actions_note({**restated, "evidence_unavailable": True}) is not None
    assert actions.actions_note(restated) is None
    assert actions.actions_note({"next_actions": [{"kind": "retry"}], "evidence_unavailable": True}) is None


def test_at_most_four_actions_are_shown():
    many = [{"kind": "ask_instead", "question": f"Question {index}?"} for index in range(6)]
    assert len(actions.presented_actions({"next_actions": many})) == 4


def test_unknown_or_incomplete_actions_render_nothing():
    assert actions.presented_actions({"next_actions": [
        {"kind": "switch_ticker"}, {"kind": "ask_instead"}, {"kind": "teleport"}, "retry", None]}) == []
