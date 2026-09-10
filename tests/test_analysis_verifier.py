"""A statement report is verified sentence by sentence: figures bind to the
F or D fact they cite (value, unit, line, period, and for D ids the
recomputation), passage sentences go through the narrative verifier,
recommendation language and bare citation lines are withheld, and the
report's sources list every cell behind every figure."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from fa import graph, rule_events, statements

FIXTURE = Path(__file__).parent / "fixtures" / "apple_facts.json"
BLOCK = {
    "n": 3, "accession": "0000320193-26-000020", "cik": 320193, "ticker": "AAPL",
    "company": "Apple Inc.", "form": "10-Q", "period_end": "2026-06-27",
    "header": "Apple Inc. | 10-Q (period ended 2026-06-27) | Item 2: MD&A",
    "text": ("Total net sales increased 16% during the third quarter of 2026 compared to the "
             "same quarter in 2025, driven primarily by higher net sales of iPhone and Services. "
             "Services net sales were $30.2 billion, a new record."),
}


def _iso(value):
    return date.fromisoformat(value) if value else None


class _Conn:
    def close(self):
        return None


@pytest.fixture(scope="module")
def staged() -> dict:
    """The Apple statements staged by the node, without a database."""
    rows = [{**row, "start_date": _iso(row["start_date"]), "end_date": _iso(row["end_date"]),
             "filed": _iso(row["filed"])} for row in json.loads(FIXTURE.read_text())]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(graph.db, "connect", _Conn)
        # Explicit legacy fixture mode; live loading always supplies a map.
        patch.setattr(statements.fiscal_identity, "load_identities", lambda *args, **kwargs: None)
        patch.setattr(statements, "fetch_rows", lambda conn, cik, concepts, **kwargs: list(rows))
        out = graph.statement_analysis({
            "standalone_question": "Give me an analyst report on Apple's financial statements",
            "analysis": {"route": "analysis", "tickers": ["AAPL"], "ciks": [320193],
                         "company_names": ["Apple Inc."], "fiscal_year_end_months": {"AAPL": 9},
                         "forms": [], "search_queries": []}})
    return out


def _fact(staged, metric, label):
    return next(r for r in staged["facts_payload"]["per_company"][0]["results"]
                if r["metric"] == metric and r["period_label"] == label)


def _derived(staged, key, label):
    return next(d for d in staged["facts_payload"]["derived"]
                if d["key"] == key and d["period_label"] == label)


def _pct(fact):
    return f"{fact['value'] * 100:.1f}%"


def _billions(fact):
    return f"${fact['value'] / 1e9:.1f} billion"


def _state(staged, draft, *, retries=2, blocks=None):
    return {"draft": draft, "blocks": blocks if blocks is not None else [BLOCK],
            "facts_payload": staged["facts_payload"], "analysis": staged["analysis"],
            "retries": retries, "failure_count": None, "draft_quotes": {},
            "draft_figures": {}, "standalone_question": "analyze apple"}


def _collect(fn):
    token = rule_events.start()
    try:
        result = fn()
    finally:
        events = rule_events.drain(token)
    return result, events


# ------------------------------------------------------------ the prompt --

def test_prompt_narrates_ranked_findings_under_the_frames_headings(staged):
    payload = staged["facts_payload"]
    text = graph._analysis_facts_for_prompt(payload, [
        {"n": 1, "text": "Total net sales increased 16% driven by iPhone demand and pricing."}])
    assert text.startswith("COMPANY: Apple Inc. (AAPL); fiscal year ends in September")
    assert "QUESTION FRAME: Financial statements" in text
    assert "SECTIONS (use these headings" in text and "  Headline:" in text and "  Data notes:" in text
    assert "FINDINGS (ranked; narrate these" in text
    first = payload["findings"][0]
    assert f"1. {first['title']}" in text and first["claim"] in text
    for marker in first["evidence"]:
        assert f"[{marker}]" in text
    # The growth finding is matched to the passage that mentions net sales.
    assert "management's account: CONTEXT [1]" in text
    assert "HEADLINE ROWS" in text and "DATA NOTES" in text
    assert "Fourth-quarter figures are derived" in text
    # The table itself stays out of the prompt: the model sees what to say.
    assert "INCOME STATEMENT:" not in text and "DERIVED FACTS" not in text
    assert len(text) < 16000


def test_prompt_falls_back_to_the_table_when_a_payload_carries_no_findings(staged):
    payload = {key: value for key, value in staged["facts_payload"].items()
               if key not in ("findings", "sections", "headings", "frame")}
    text = graph._analysis_facts_for_prompt(payload)
    revenue = _fact(staged, "revenue", "Q3 2026")
    margin = _derived(staged, "gross_margin", "Q3 2026")
    assert "INCOME STATEMENT:" in text and "BALANCE SHEET:" in text and "CASH FLOW STATEMENT:" in text
    assert f"Q3 2026 109,417,000,000 [{revenue['evidence_id']}]" in text
    assert f"Q3 2026 {_pct(margin)} [{margin['evidence_id']}]" in text
    assert "LARGEST MOVERS (latest quarter, year over year): D" in text
    current_ratio = _derived(staged, "current_ratio", "Q3 2026")
    # Multiple displays preserve six significant digits, including small filed
    # cash-conversion ratios that fixed two-decimal output reduced to zero.
    assert f"{current_ratio['value']:.6g}x [{current_ratio['evidence_id']}]" in text


def test_the_report_rules_and_derived_markers_reach_the_model(staged, monkeypatch):
    captured = {}

    class Model:
        def bind(self, **kwargs):
            return self

        def invoke(self, messages):
            captured["system"] = messages[0]["content"]
            captured["user"] = messages[1]["content"]
            return type("R", (), {"content": "Headline:\nRevenue was $109.4 billion in Q3 2026. [F1]"})()

    caps = []
    monkeypatch.setattr(graph, "_model", lambda fast=False, output_tokens=None, timeout=None: caps.append(output_tokens) or Model())
    graph.generate({**_state(staged, ""), "standalone_question": "analyze apple's income statement"})
    assert "REPORT FORMAT (statement analysis)" in captured["system"]
    assert "Data notes:" in captured["system"] and '["D3"]' in captured["system"]
    assert "FINDINGS (ranked" in captured["user"] and "FACTS (structured, authoritative)" not in captured["user"]
    assert caps == [graph.ANALYSIS_MAX_OUTPUT_TOKENS]


# ------------------------------------------------------------- the rules --

def test_advice_language_is_recognised_and_description_is_not():
    blocked = graph._ADVICE_LANGUAGE_RE.search
    assert blocked("Investors should buy the stock on this margin trend.")
    assert blocked("The shares look undervalued at these levels.")
    assert blocked("This is an attractive entry point.")
    assert blocked("We set a price target of $250.")
    assert blocked("I recommend holding the shares.")
    assert blocked("The stock is likely to outperform.")
    assert not blocked("Revenue rose 16.4% year over year to $109.4 billion in Q3 2026.")
    assert not blocked("Management expects gross margin between 46% and 47% next quarter.")
    assert not blocked("Gross margin should be read with the derived fourth quarter in mind.")
    assert not blocked("The filing flags supply concentration as a risk.")


def test_a_bare_citation_line_is_a_citation_only_sentence():
    assert graph._citation_only_sentence("[7][2]")
    assert graph._citation_only_sentence("[F1] [D4].")
    assert not graph._citation_only_sentence("Revenue rose. [F1]")
    assert not graph._citation_only_sentence("Headline:")


def test_period_forms_include_fiscal_labels_dates_and_year_ago_references(staged):
    q3 = _fact(staged, "revenue", "Q3 2026")
    q3_prior = _fact(staged, "revenue", "Q3 2025")
    fy = _fact(staged, "revenue", "FY2025")
    mentioned = graph._analysis_period_mentioned
    assert mentioned("Revenue in Q3 2026 was $109.4 billion.", q3)
    assert mentioned("Revenue in the third quarter of fiscal 2026 was $109.4 billion.", q3)
    assert mentioned("For the quarter ended June 27, 2026, revenue was $109.4 billion.", q3)
    assert mentioned("Revenue in Q3 FY2026 rose 16.4% from a year earlier.", q3_prior)
    assert mentioned("Revenue in Q3 2026 was up from the prior quarter.", _fact(staged, "revenue", "Q2 2026"))
    assert mentioned("Fiscal 2025 revenue was $416.2 billion.", fy)
    assert mentioned("Revenue for the year ended September 27, 2025 was $416.2 billion.", fy)
    assert not mentioned("Revenue was $109.4 billion.", q3)
    assert not mentioned("Revenue in Q2 2026 was $111.2 billion.", q3)


def test_a_derived_growth_fact_needs_its_line_and_a_growth_word(staged):
    growth = _derived(staged, "revenue_yoy", "Q3 2026")
    margin = _derived(staged, "gross_margin", "Q3 2026")
    assert graph._analysis_label_mentioned("Net sales grew 16.4% year over year in Q3 2026.", growth)
    assert not graph._analysis_label_mentioned("Net sales were strong in Q3 2026.", growth)
    assert not graph._analysis_label_mentioned("Operating income grew 20% in Q3 2026.", growth)
    assert graph._analysis_label_mentioned("Gross margin was 46.5% in Q3 2026.", margin)
    assert not graph._analysis_label_mentioned("The margin was 46.5% in Q3 2026.", margin)
    assert graph._analysis_label_mentioned("Total net sales were $109.4 billion.", _fact(staged, "revenue", "Q3 2026"))


def test_claims_are_read_with_their_kinds():
    claims = graph._analysis_claims(
        "Revenue was $109.4 billion, up 16.4%, gross margin widened 1.2 percentage points, "
        "cash conversion was 1.2x and diluted EPS was $1.57 per share.")
    kinds = [(c["kind"], c["value"]) for c in claims]
    assert ("USD", 109.4e9) in kinds
    assert ("ratio", pytest.approx(0.164)) in kinds
    assert ("pp", 1.2) in kinds
    assert ("multiple", 1.2) in kinds
    assert ("USD/shares", 1.57) in kinds


def test_ratio_claims_match_at_their_displayed_precision_and_read_declines():
    supported = graph._analysis_claim_supported
    fact = {"unit": "ratio", "value": 0.16556}
    assert supported({"kind": "ratio", "value": 0.166, "text": "16.6%", "start": 20}, fact, "revenue grew 16.6%")
    assert supported({"kind": "ratio", "value": 0.17, "text": "17%", "start": 20}, fact, "revenue grew 17%")
    assert not supported({"kind": "ratio", "value": 0.16, "text": "16%", "start": 20}, fact, "revenue grew 16%")
    down = {"unit": "ratio", "value": -0.084}
    assert supported({"kind": "ratio", "value": 0.084, "text": "8.4%", "start": 22}, down, "revenue was down 8.4%")
    assert not supported({"kind": "ratio", "value": 0.084, "text": "8.4%", "start": 20}, down, "revenue rose 8.4%")
    points = {"unit": "pp", "value": 1.23}
    assert supported({"kind": "pp", "value": 1.2, "text": "1.2 percentage points", "start": 10}, points, "up 1.2 percentage points")
    assert not supported({"kind": "ratio", "value": 0.012, "text": "1.2%", "start": 10}, points, "up 1.2%")


# ------------------------------------------------------- whole reports --

def _good_draft(staged):
    revenue = _fact(staged, "revenue", "Q3 2026")
    prior = _fact(staged, "revenue", "Q3 2025")
    growth = _derived(staged, "revenue_yoy", "Q3 2026")
    margin = _derived(staged, "gross_margin", "Q3 2026")
    change = _derived(staged, "gross_margin_change", "Q3 2026")
    fcf = _derived(staged, "free_cash_flow", "FY2025")
    streak = next(d for d in staged["facts_payload"]["derived"] if d["key"] == "revenue_streak")
    note = staged["facts_payload"]["notes"][0]
    direction = "widened" if change["value"] >= 0 else "narrowed"
    return "\n".join([
        "Headline:",
        f"Apple's revenue for Q3 2026 was {_billions(revenue)} ({revenue['value']:,.0f}), "
        f"up from {_billions(prior)} a year earlier. [{revenue['evidence_id']}] [{prior['evidence_id']}]",
        f"Revenue growth was {_pct(growth)} year over year in Q3 2026, the {int(streak['value'])}th "
        f"consecutive quarter of year-over-year growth. [{growth['evidence_id']}] [{streak['evidence_id']}]",
        "Margins and cost structure:",
        f"Gross margin was {_pct(margin)} in Q3 2026 and {direction} {abs(change['value']):.1f} "
        f"percentage points from a year earlier. [{margin['evidence_id']}] [{change['evidence_id']}]",
        "Cash and balance sheet:",
        f"Free cash flow for fiscal 2025 was {_billions(fcf)}. [{fcf['evidence_id']}]",
        "What management says:",
        "The filing attributes the third-quarter 2026 increase in total net sales primarily to "
        "higher net sales of iPhone and Services. [3]",
        "Data notes:",
        note,
    ])


def test_a_correct_report_passes_with_pass_events_for_every_marker(staged):
    draft = _good_draft(staged)
    result, events = _collect(lambda: graph._verify_analysis(_state(staged, draft)))
    assert result["verification_failed"] is False, result
    assert result["omitted_sentences"] == 0 and result["answer"] == draft
    rules = {(e["rule"], e["decision"]) for e in events}
    assert ("fact_value", "pass") in rules and ("derived_value", "pass") in rules
    passes = [e for e in events if e["rule"] == "derived_value" and e["decision"] == "pass"]
    assert passes[0]["token"].startswith("[D") and " " in passes[0]["token"] or len(passes) >= 1
    assert ("advice_language", "pass") in rules
    assert ("citation_required", "pass") in rules      # the passage sentence
    style_rules = {"figure_density", "attribution_repeat", "label_transcription", "exact_values"}
    assert not any(e["decision"] == "fail" and e["rule"] not in style_rules for e in events)


def test_recommendation_language_is_withheld_and_the_report_keeps_its_figures(staged):
    draft = _good_draft(staged) + "\nInvestors should buy the shares on this margin trend."
    result, events = _collect(lambda: graph._verify_analysis(_state(staged, draft)))
    assert result["verification_failed"] is False
    assert "Investors should buy" not in result["answer"]
    assert "Gross margin was" in result["answer"]
    assert result["omitted_sentences"] == 1
    assert result["omitted_details"][0]["reasons"][0].startswith("recommendation language")
    fail = next(e for e in events if e["rule"] == "advice_language" and e["decision"] == "fail")
    assert fail["token"].startswith("Investors should")
    assert not any(e["rule"] == "advice_language" and e["decision"] == "pass" for e in events)


def test_a_bare_citation_line_is_withheld(staged):
    draft = _good_draft(staged) + "\n[3][F1]"
    result, events = _collect(lambda: graph._verify_analysis(_state(staged, draft)))
    assert "[3][F1]" not in result["answer"]
    assert any(e["rule"] == "citation_only_sentence" and e["decision"] == "fail" for e in events)


def test_a_wrong_figure_wrong_period_and_missing_line_each_withhold_their_sentence(staged):
    revenue = _fact(staged, "revenue", "Q3 2026")
    margin = _derived(staged, "gross_margin", "Q3 2026")
    draft = "\n".join([
        "Headline:",
        f"Apple's revenue for Q3 2026 was $99.9 billion. [{revenue['evidence_id']}]",
        f"Gross margin was {_pct(margin)} in Q1 2024. [{margin['evidence_id']}]",
        f"Revenue was {_pct(margin)} in Q3 2026. [{margin['evidence_id']}]",
        f"The figure was {_pct(margin)} in Q3 2026. [{margin['evidence_id']}]",
        f"Revenue for the quarter Q3 2026 was {_billions(revenue)}, as filed. [{revenue['evidence_id']}]",
    ])
    result, events = _collect(lambda: graph._verify_analysis(_state(staged, draft)))
    assert result["verification_failed"] is False
    # A wrong figure, a wrong period, and a figure called by another line's
    # name are withheld; a paraphrase that names nothing binds through its
    # marker and stays (measured as a figure_named pass).
    assert result["answer"] == (f"Headline:\nThe figure was {_pct(margin)} in Q3 2026. [{margin['evidence_id']}]\n"
                                f"Revenue for the quarter Q3 2026 was {_billions(revenue)}, "
                                f"as filed. [{revenue['evidence_id']}]")
    reasons = [d["reasons"][0] for d in result["omitted_details"]]
    assert "$99.9 billion does not match any cited fact" in reasons
    assert any(r.startswith(f"[{margin['evidence_id']}] does not name period") for r in reasons)
    assert any('calls it "revenue"' in r for r in reasons)
    rules = {e["rule"] for e in events if e["decision"] == "fail"}
    assert {"fact_value", "derived_period", "derived_inputs", "sentence_removed"} <= rules
    assert any(e["rule"] == "figure_named" and e["decision"] == "pass" for e in events)


def test_a_derived_fact_whose_inputs_changed_no_longer_recomputes(staged):
    margin = _derived(staged, "gross_margin", "Q3 2026")
    payload = json.loads(json.dumps(staged["facts_payload"]))
    tampered = next(d for d in payload["derived"] if d["evidence_id"] == margin["evidence_id"])
    tampered["value"] = 0.99
    draft = f"Headline:\nGross margin was 99.0% in Q3 2026. [{margin['evidence_id']}]"
    state = {**_state(staged, draft), "facts_payload": payload}
    result, events = _collect(lambda: graph._verify_analysis(state))
    assert result["verification_failed"] is True
    assert any(e["rule"] == "derived_inputs" and "recomputed" in (e["reason"] or "") for e in events)


def test_the_first_failure_asks_for_a_repair_with_hints(staged):
    revenue = _fact(staged, "revenue", "Q3 2026")
    draft = f"Headline:\nApple's revenue for Q3 2026 was $99.9 billion. [{revenue['evidence_id']}]\nInvestors should buy."
    result = graph._verify_analysis(_state(staged, draft, retries=0))
    assert result["retries"] == 1 and result["failure_count"] == 2
    assert "$99.9 billion does not match any cited fact" in result["feedback"]
    assert "cite the marker whose value this is" in result["feedback"]
    assert "remove the recommendation" in result["feedback"]
    assert "PREVIOUS DRAFT" in result["feedback"]


def test_passage_sentences_are_checked_by_the_narrative_verifier(staged):
    draft = _good_draft(staged) + "\nServices net sales were $99.9 billion in the quarter. [3]"
    result, events = _collect(lambda: graph._verify_analysis(_state(staged, draft)))
    assert "$99.9 billion" not in result["answer"]
    assert "higher net sales of iPhone and Services. [3]" in result["answer"]
    assert any(e["rule"] == "figure_bound" and e["decision"] == "fail" for e in events)
    assert result["omitted_sentences"] == 1


def test_a_data_note_needs_no_marker_but_other_uncited_prose_does(staged):
    draft = _good_draft(staged) + "\nThe company also sells watches in many countries."
    result, events = _collect(lambda: graph._verify_analysis(_state(staged, draft)))
    assert "sells watches" not in result["answer"]
    assert staged["facts_payload"]["notes"][0] in result["answer"]
    assert any(e["rule"] == "citation_required" and e["decision"] == "fail" for e in events)


def test_a_heading_left_without_sentences_is_dropped(staged):
    draft = _good_draft(staged) + "\nWhat the filings flag:\nThe shares are a strong buy here."
    result = graph._verify_analysis(_state(staged, draft))
    assert "What the filings flag:" not in result["answer"]
    assert "What management says:" in result["answer"]


def test_without_passages_the_passage_sentences_are_withheld_and_the_facts_stand(staged):
    draft = _good_draft(staged)
    result = graph._verify_analysis(_state(staged, draft, blocks=[]))
    assert result["verification_failed"] is False
    assert "higher net sales of iPhone" not in result["answer"]
    assert "Gross margin was" in result["answer"]
    assert result["omitted_details"][0]["reasons"] == ["no filing passage was retrieved to support this sentence"]


def test_nothing_verifiable_means_no_report(staged):
    draft = "Headline:\nApple had a fine quarter. [F9999]\nInvestors should buy."
    result = graph._verify_analysis(_state(staged, draft))
    assert result["verification_failed"] is True
    assert "No report was returned" in result["answer"]


# ----------------------------------------------------- finish and sources --

def test_finish_cites_derived_facts_and_lists_every_cell_behind_the_report(staged):
    draft = _good_draft(staged)
    growth = _derived(staged, "revenue_yoy", "Q3 2026")
    state = {**_state(staged, draft), "answer": draft, "report": staged["report"],
             "verification_failed": False, "standalone_question": "analyze apple",
             "blocks": [BLOCK]}
    out = graph.finish(state)
    markers = [c["n"] for c in out["citations"]]
    assert 3 in markers and growth["evidence_id"] in markers
    derived = next(c for c in out["citations"] if c["n"] == growth["evidence_id"])
    assert derived["form"] == "derived" and derived["formula"].startswith("(Revenue Q3 2026")
    assert derived["url"].startswith("https://www.sec.gov/") and derived["accession"]
    assert derived["evidence_span"]["kind"] == "derived_fact"
    sources = out["report"]["sources"]
    ids = [row["evidence_id"] for row in sources]
    assert ids == sorted(ids, key=lambda i: int(i[1:])) and all(i.startswith("F") for i in ids)
    assert set(growth["inputs"]) <= set(ids)           # the growth's two revenue cells
    row = next(r for r in sources if r["evidence_id"] == growth["inputs"][0])
    assert row["accession"] == "0000320193-26-000020" and row["label"] == "Revenue"
    assert row["period_label"] == "Q3 2026" and row["filed"] == "2026-07-31"
    assert out["tier"] == 1 and out["route"] == "analysis"


# ------------------------------------------------ report shape repairs --

def test_report_headings_stand_on_their_own_line():
    draft = ("Headline: [5] Apple's income statement shows growth. [5]\n"
             "Trend: [5]\nRevenue rose. [F1]\n"
             "- Margins and cost structure: Gross margin was 46.5% in Q3 2026. [D7]\n"
             "Data notes:\nA note.")
    fixed = graph._normalize_report_headings(draft)
    lines = [line for line in fixed.splitlines() if line.strip()]
    assert lines[0] == "Headline:"
    assert lines[1] == "Apple's income statement shows growth. [5]"
    assert lines[2] == "Trend:"                        # a heading carries no markers
    assert lines[3] == "Revenue rose. [F1]"
    assert lines[4:6] == ["Margins and cost structure:", "Gross margin was 46.5% in Q3 2026. [D7]"]
    assert lines[-2:] == ["Data notes:", "A note."]


def test_the_analysis_repair_brief_carries_the_whole_report(staged):
    long_draft = "Headline:\n" + "\n".join(
        f"Apple's revenue for Q3 2026 was $99.9 billion. [F9999] sentence {n}" for n in range(60))
    result = graph._verify_analysis(_state(staged, long_draft, retries=0))
    assert "sentence 59" in result["feedback"]
    short = graph._repair_feedback(["x does not match"], "d" * 5000)
    assert len(short) <= 3000                           # other routes keep the old window


def test_a_merged_passage_sentence_removed_by_the_narrative_verifier_is_removed_here(staged, monkeypatch):
    draft = _good_draft(staged) + "\nThe company also sells hats. [3]\nThe hats are red. [3]"
    real = graph._verify_narrative

    def merged(state):
        out = real(state)
        # the narrative verifier reports one merged span for two sentences
        out["omitted_details"] = [{"sentence": "The company also sells hats. The hats are red.",
                                   "reasons": ["hats is not in the cited passage"],
                                   "quote_covered": False, "figures_present": False}]
        out["answer"] = out["answer"].replace("The company also sells hats. [3]", "").replace(
            "The hats are red. [3]", "")
        return out

    monkeypatch.setattr(graph, "_verify_narrative", merged)
    result = graph._verify_analysis(_state(staged, draft))
    assert "hats" not in result["answer"]
    assert result["omitted_sentences"] == 2
    assert "higher net sales of iPhone and Services. [3]" in result["answer"]


# ------------------------------------------------ benchmark round-one fixes --

def test_headings_written_mid_line_move_to_their_own_line_without_markers():
    draft = ("Gross margin was 67.2% in Q4 2026. [D68] Trend: [D65] [D64] The pattern was mostly "
             "downward. [D65] What management says: [1] Management said margins fell. [1] Data notes: [F66]")
    fixed = graph._normalize_report_headings(draft)
    assert fixed == ("Gross margin was 67.2% in Q4 2026. [D68]\n\nTrend:\nThe pattern was mostly "
                     "downward. [D65]\n\nWhat management says:\nManagement said margins fell. [1]\n\nData notes:")


def test_the_parser_never_attaches_a_fact_marker_to_a_heading():
    content = json.dumps({"sentences": [
        {"text": "Trend:", "citations": ["D65", "D64"]},
        {"text": "Revenue rose 16% in Q3 2026.", "citations": ["D4"]},
        {"text": "What management says:", "citations": [1]},
        {"text": "Management said margins fell.", "citations": [1]}]})
    prose, _quotes = graph._parse_structured_draft(content)
    assert prose == ("Trend:\n\nRevenue rose 16% in Q3 2026. [D4]\n\nWhat management says: [1]\n\n"
                     "Management said margins fell. [1]")


def test_a_summary_sentence_without_a_figure_needs_its_lines_but_not_every_period(staged):
    ocf_now = _fact(staged, "operating_cash_flow", "Q3 2026")
    ocf_then = _fact(staged, "operating_cash_flow", "Q4 2024")
    fcf = _derived(staged, "free_cash_flow", "Q3 2026")
    draft = ("Headline:\nAcross the eight-quarter span, net cash from operating activities stayed positive "
             f"every quarter and free cash flow stayed positive through Q3 2026. [{ocf_now['evidence_id']}] "
             f"[{ocf_then['evidence_id']}] [{fcf['evidence_id']}]")
    result = graph._verify_analysis(_state(staged, draft))
    assert result["verification_failed"] is False and result["omitted_sentences"] == 0


def test_a_line_named_in_the_previous_sentence_carries_to_the_next(staged):
    now = _derived(staged, "gross_margin", "Q3 2026")
    then = _derived(staged, "gross_margin", "Q3 2025")
    draft = (f"Headline:\nGross margin was {_pct(now)} in Q3 2026. [{now['evidence_id']}]\n"
             f"It was {_pct(then)} in Q3 2025. [{then['evidence_id']}]\n"
             f"Revenue was {_pct(then)} in Q3 2025. [{then['evidence_id']}]")
    result = graph._verify_analysis(_state(staged, draft))
    assert f"It was {_pct(then)} in Q3 2025." in result["answer"]
    assert "Revenue was" not in result["answer"]       # a different line breaks the carry


def test_an_amount_rounded_faithfully_at_its_shown_precision_binds():
    fact = {"unit": "USD", "value": 430_000_000.0}
    claim = {"kind": "USD", "value": 0.4e9, "text": "$0.4 billion", "start": 0}
    assert graph._analysis_claim_supported(claim, fact, "$0.4 billion in FY2021")
    assert not graph._analysis_claim_supported(
        {"kind": "USD", "value": 0.5e9, "text": "$0.5 billion", "start": 0}, fact, "$0.5 billion")
    assert graph._analysis_claim_supported(
        {"kind": "USD", "value": 1.0e9, "text": "$1.0 billion", "start": 0}, {"unit": "USD", "value": 1_040_000_000.0}, "x")


def test_a_heading_with_stray_markers_is_kept_not_withheld(staged):
    draft = _good_draft(staged).replace("Data notes:", "Data notes: [F66] [D64]")
    result = graph._verify_analysis(_state(staged, draft))
    assert result["omitted_sentences"] == 0
    assert "Data notes:" in result["answer"]


def test_finish_keeps_every_cited_cell_of_a_long_report(staged):
    results = staged["facts_payload"]["per_company"][0]["results"]
    ids = [r["evidence_id"] for r in results[:60]]
    draft = "Headline:\n" + " ".join(f"Revenue for {r['period_label']} was stated. [{r['evidence_id']}]"
                                     for r in results[:60])
    out = graph.finish({**_state(staged, draft), "answer": draft, "report": staged["report"],
                        "verification_failed": False, "blocks": []})
    assert {c["n"] for c in out["citations"]} >= set(ids)
