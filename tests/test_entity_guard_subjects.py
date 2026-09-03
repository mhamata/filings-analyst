"""The entity guarantee asks about what the question is about, never about
how it was asked. The analyzer's subject terms lead; the raw-token fallback
ignores the request frame (imperative verbs, modals, deliverable nouns)."""
from fa import graph

APPLE = ("can you analyze apple's income statement for me and create an analyst "
         "report from what the numbers tell you")
APPLE_ANALYSIS = {"company_names": ["Apple Inc."], "tickers": ["AAPL"]}


def test_the_request_frame_is_the_verbs_modals_and_deliverable_nouns():
    frame = graph._request_frame_words(APPLE)
    assert {"can", "you", "analyze", "create", "analyst", "report"} <= frame
    assert "income" not in frame and "statement" not in frame and "numbers" not in frame
    assert graph._request_frame_words("tell me more about their problem with virtu") >= {"tell"}
    assert "virtu" not in graph._request_frame_words("tell me more about their problem with virtu")


def test_the_apple_question_names_no_missing_entity():
    assert graph._distinctive_terms(APPLE, APPLE_ANALYSIS) == []
    assert graph._question_subjects(APPLE, {**APPLE_ANALYSIS, "subject_terms": []}) == []
    assert graph._question_subjects(APPLE, {**APPLE_ANALYSIS, "subject_terms": ["analyze", "report"]}) == []


def test_a_named_thing_still_reaches_the_guarantee_through_either_path():
    question = "tell me more about their problem with virtu"
    analysis = {"company_names": ["Robinhood Markets, Inc."], "tickers": ["HOOD"]}
    assert graph._question_subjects(question, analysis) == ["virtu"]
    assert graph._question_subjects(question, {**analysis, "subject_terms": ["virtu"]}) == ["virtu"]
    assert graph._question_subjects("Write a short report on the Netlist verdict",
                                    {"company_names": ["Micron Technology Inc"], "tickers": ["MU"]}
                                    ) == ["netlist"]
    assert graph._request_frame_words("Write a short report on the Netlist verdict") >= {"write", "a", "short", "report"}


def test_analyzer_subjects_are_cleaned_of_the_company_metrics_and_frame_words():
    analysis = {"company_names": ["Apple Inc."], "tickers": ["AAPL"],
                "subject_terms": ["Apple", "revenue", "report", "Vision Pro", "tariffs", "  "]}
    assert graph._question_subjects("analyze apple's revenue and vision pro tariffs", analysis) == [
        "vision pro", "tariffs"]


def test_entity_guarantee_uses_the_analyzer_subjects_before_raw_tokens(monkeypatch):
    asked = []

    class Conn:
        def execute(self, sql, params):
            asked.append(params[1])
            return type("R", (), {"fetchone": lambda self: (0,)})()

        def close(self):
            pass

    monkeypatch.setattr(graph.db, "connect", lambda: Conn())
    added, absent, hints = graph._entity_guarantee(
        "create an analyst report about the zephyrix contract",
        {"company_names": ["Apple Inc."], "tickers": ["AAPL"], "subject_terms": ["zephyrix contract"]},
        [320193], None, [{"n": 1, "text": "General risk factors."}], next_n=2)
    assert asked == ["zephyrix contract"] and absent == ["zephyrix contract"]
    assert added == [] and hints == []


def test_entity_guarantee_is_silent_for_the_apple_question(monkeypatch):
    monkeypatch.setattr(graph.db, "connect",
                        lambda: (_ for _ in ()).throw(AssertionError("no corpus query expected")))
    assert graph._entity_guarantee(APPLE, {**APPLE_ANALYSIS, "subject_terms": []}, [320193], None,
                                   [{"n": 1, "text": "MD&A text."}], next_n=2) == ([], [], [])
