"""Source scope is enforced before charging and on every answer frame."""
from types import SimpleNamespace

from api import session
from api.services import answers
from fa import filing_scope as scopes
from tests.api.conftest import CONVERSATION, CSRF, FakeAnswerBackend, ask, only, session_id_of
from tests.test_filing_scope import OLD, NEW, answer, selected


def test_demo_scoped_answer_contains_only_the_selected_synthetic_sources(demo_client):
    accession = "demo-AAPL-10-K-2024"
    done = only(ask(demo_client, "Explain tariff risks", filing_scope={"ticker": "AAPL", "accessions": [accession]}), "done")[0]
    assert (done["is_synthetic"], {citation["accession"] for citation in done["citations"]}, done["filing_scope"]["coverage"]) == (True, {accession}, "indexed_passages")


def test_runtime_advertises_enforced_exact_filing_scope(demo_client):
    assert demo_client.get("/api/runtime").json()["filing_scope_supported"] is True


def test_bad_synthetic_filing_is_rejected_before_spending_a_question(demo_client):
    response = demo_client.post("/api/answers", headers=CSRF, json={"question": "Brief the filing", "conversation_id": CONVERSATION,
        "filing_scope": {"ticker": "AAPL", "accessions": ["demo-MSFT-10-K-2024"]}})
    assert (response.status_code, session.quota.asked(session_id_of(demo_client))) == (404, 0)


def test_conflicting_company_and_scope_is_rejected(demo_client):
    response = demo_client.post("/api/answers", headers=CSRF, json={"question": "Brief the filing", "conversation_id": CONVERSATION,
        "context_ticker": "MSFT", "filing_scope": {"ticker": "AAPL", "accessions": ["demo-AAPL-10-K-2024"]}})
    assert response.status_code == 422


def test_live_source_validation_failure_precedes_readiness_and_allowance(live, live_client, monkeypatch):
    fake = FakeAnswerBackend(answer())
    live(SimpleNamespace(answer=fake.answer))
    monkeypatch.setattr(scopes, "validate_live", lambda scope: (_ for _ in ()).throw(scopes.ScopeUnavailable("Missing exact filing")))
    response = live_client.post("/api/answers", headers=CSRF, json={"question": "Risks?", "conversation_id": CONVERSATION,
        "filing_scope": selected().request.model_dump()})
    assert (response.status_code, fake.calls, session.quota.asked(session_id_of(live_client))) == (404, [], 0)


def test_live_scope_reaches_backend_and_forces_background_off(live, live_client, monkeypatch):
    monkeypatch.setattr(scopes, "validate_live", lambda scope: selected())
    fake = FakeAnswerBackend(answer())
    live(SimpleNamespace(answer=fake.answer))
    done = only(ask(live_client, "Risks?", filing_scope=selected().request.model_dump(), enrich=True), "done")[0]
    assert (fake.calls[0]["filing_scope"], fake.calls[0]["enrich"], done["filing_scope"]["accessions"]) == ({"ticker": "AAPL", "accessions": [OLD]}, False, [OLD])


def test_bad_partial_source_cannot_be_restored_by_a_later_correct_final(live, live_client, monkeypatch):
    monkeypatch.setattr(scopes, "validate_live", lambda scope: selected())
    fake = FakeAnswerBackend(answer(), script=[("answer", answer(NEW))])
    live(SimpleNamespace(answer=fake.answer))
    frames = ask(live_client, "Risks?", filing_scope=selected().request.model_dump())
    assert [(event, result["error_code"], result["citations"]) for event, result in frames if event in {"answer", "done"}] == [("answer", "filing_scope_violation", []), ("done", "filing_scope_violation", [])]


def test_scope_violation_refunds_the_session_question(live, live_client, monkeypatch):
    monkeypatch.setattr(scopes, "validate_live", lambda scope: selected())
    fake = FakeAnswerBackend(answer(NEW))
    live(SimpleNamespace(answer=fake.answer))
    done = only(ask(live_client, "Risks?", filing_scope=selected().request.model_dump()), "done")[0]
    assert (done["charged"], done["questions_asked"]) == (False, 0)


def test_background_frames_are_suppressed_for_exact_filing_requests(live, live_client, monkeypatch):
    monkeypatch.setattr(scopes, "validate_live", lambda scope: selected())
    fake = FakeAnswerBackend(answer(), script=[("background", {"text": "Outside web text", "sources": []})])
    live(SimpleNamespace(answer=fake.answer))
    assert only(ask(live_client, "Risks?", filing_scope=selected().request.model_dump()), "background") == []


def test_ordinary_ask_omits_scope_from_backend_and_clears_a_stale_scope_result(live, live_client):
    fake = FakeAnswerBackend({**answer(), "filing_scope": selected().public()})
    live(SimpleNamespace(answer=fake.answer))
    done = only(ask(live_client, "Risks?"), "done")[0]
    assert ("filing_scope" in fake.calls[0], "filing_scope" in done) == (False, False)
