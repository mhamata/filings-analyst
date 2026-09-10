"""Source cards: identity printed once per filing, a safe filing link, the
fact line, and the passage disclosure."""
from fa.present import citations

SEC_DOC = "https://www.sec.gov/Archives/edgar/data/320193/x/aapl.htm"


def _passage(n, *, accession, section="1A", url=SEC_DOC, text=None, snippet="A short excerpt."):
    citation = {"n": n, "company": "Apple Inc.", "ticker": "AAPL", "form": "10-Q",
                "filed_date": "2026-07-31", "period_end": "2026-06-27", "section": section,
                "accession": accession, "snippet": snippet, "url": url}
    if text is not None:
        citation["evidence_span"] = {"kind": "filing_text", "text": text, "chunk_ids": [n]}
    return citation


def test_repeat_citations_of_one_filing_point_back_to_the_first():
    markers = citations.same_filing_markers([
        {"n": "1", "accession": "A"}, {"n": "2", "accession": "B"}, {"n": "3", "accession": "A"},
        {"n": "4", "accession": "C"}, {"n": "5", "accession": "B"},
    ])
    assert markers == {0: None, 1: None, 2: "1", 3: None, 4: "2"}


def test_a_compact_card_does_not_repeat_the_filing_identity():
    first, compact = citations.presented_citations([
        _passage(1, accession="0000950170-25-069268", section="1A"),
        {"n": "3", "company": "Gold.com, Inc.", "ticker": "GOLD", "form": "10-Q",
         "filed": "2025-05-12", "period": "2025-03-31", "section": "PII-1A",
         "accession": "0000950170-25-069268", "snippet": "our Direct-to-Consumer businesses",
         "url": "https://www.sec.gov/Archives/example"},
    ])
    assert first["same_as"] is None and first["heading"] == "Apple Inc. (AAPL) · 10-Q"
    assert compact["heading"] == "Same filing as [1]"
    assert compact["same_as"] == "1"
    assert compact["meta"] == "period ended 2025-03-31 · Section PII-1A"
    assert compact["details"] is None and compact["details_label"] is None
    assert "Accession" not in compact["meta"] and "Filed" not in compact["meta"]
    assert compact["n"] == "3"


def test_a_full_card_has_complete_identity_and_a_safe_filing_link():
    (card,) = citations.presented_citations([{
        "n": "F1", "company": "Example Corp", "ticker": "EXM",
        "form": "10-Q", "filed_date": "2026-08-01", "period_end": "2026-06-30",
        "section": "Statements of Operations", "accession": "0001-26-000001",
        "snippet": '<script>alert("x")</script>',
        "url": "https://www.sec.gov/Archives/example.htm",
    }])
    assert card["heading"] == "Example Corp (EXM) · 10-Q"
    assert card["meta"] == "10-Q · period ended 2026-06-30 · Statements of Operations"
    assert card["details"] == "Filed 2026-08-01 · Accession 0001-26-000001"
    assert card["details_label"] == "Filing details"
    assert card["url"] == "https://www.sec.gov/Archives/example.htm"
    assert card["is_deep_link"] is False
    assert card["link_label"] == "Open filing"
    assert card["link_aria"] == "Open filing in a new tab"
    assert card["kind"] == "fact"
    # The words are data; escaping is the renderer's job, so nothing is lost here.
    assert card["snippet"] == '<script>alert("x")</script>'


def test_a_synthetic_card_never_presents_the_browse_link_as_evidence():
    first, second = citations.presented_citations([
        {"n": 1, "company": "Example Corp", "ticker": "EXM", "form": "10-K", "accession": "same",
         "snippet": "Illustrative revenue", "url": "https://www.sec.gov/example"},
        {"n": 2, "company": "Example Corp", "ticker": "EXM", "form": "10-K", "accession": "same",
         "snippet": "Illustrative margin", "url": "https://www.sec.gov/example"},
    ], synthetic=True)
    assert first["meta"] == "Illustrative fixture · not SEC-sourced"
    assert first["synthetic_note"] == ("Illustrative fixture only. The excerpt is generated demo "
                                       "content, and the SEC browse link does not support the claim.")
    assert first["link_label"] == "Browse real SEC filings (separate from this demo fixture)"
    assert first["details"] is None and first["fact_line"] is None and first["show_passage"] is False
    # A demo card keeps its full heading even when it shares a fixture accession.
    assert second["heading"] == "Example Corp (EXM) · 10-K" and second["same_as"] is None


def test_deep_links_open_the_cited_passage_and_plain_urls_open_the_filing():
    deep, plain, rejected = citations.presented_citations([
        _passage(1, accession="A", url=SEC_DOC + "#:~:text=Sentence%200"),
        _passage(2, accession="B", url=SEC_DOC),
        _passage(3, accession="C", url="https://sec.gov.evil.example/#item-1a"),
    ])
    assert (deep["is_deep_link"], deep["link_label"]) == (True, "Open cited passage")
    assert deep["link_aria"] == "Open cited passage in a new tab"
    assert (plain["is_deep_link"], plain["link_label"]) == (False, "Open filing")
    assert rejected["url"] is None
    assert rejected["link_label"] is None and rejected["link_aria"] is None


def test_the_passage_disclosure_appears_only_when_the_block_says_more():
    passage = " ".join(f"Sentence {index} explains net sales in detail." for index in range(12))
    longer = _passage(1, accession="A", text=passage, snippet=passage[:180] + "...")
    same = _passage(2, accession="B", text="Short passage.", snippet="Short passage.")
    assert citations.passage_is_longer(longer) is True
    assert citations.passage_is_longer(same) is False
    assert citations.passage_is_longer({"evidence_span": {"kind": "structured_fact"}}) is False
    cards = citations.presented_citations([longer, same])
    assert [card["show_passage"] for card in cards] == [True, False]
    assert cards[0]["passage_label"] == "Show the full passage"


def test_the_fact_line_reads_as_a_sentence():
    assert citations.fact_line({
        "n": "F1", "metric": "revenue", "value": 94036000000, "unit": "USD", "period_end": "2026-06-27",
        "evidence_span": {"kind": "structured_fact", "concept": "Revenues"},
    }) == "Revenue for the period ended 2026-06-27: $94.0 billion"
    assert citations.fact_line({
        "metric": "net_income", "value": -1200000000, "unit": "USD", "period_end": "2025-12-31",
        "evidence_span": {"kind": "structured_fact"},
    }) == "Net income for the period ended 2025-12-31: -$1.2 billion"
    assert citations.fact_line({"metric": "eps_diluted", "value": 1.57, "unit": "USD/shares",
                                "evidence_span": {"kind": "structured_fact"}}) == "Eps diluted: $1.57 per share"
    assert citations.fact_line({"metric": "shares_outstanding", "value": 15e9, "unit": "shares",
                                "evidence_span": {"kind": "structured_fact"}}) == (
        "Shares outstanding: 15,000.0 million shares")
    assert citations.fact_line({"metric": "revenue", "value": 2.5e6, "unit": "USD",
                                "evidence_span": {"kind": "structured_fact"}}) == "Revenue: $2.5 million"
    assert citations.fact_line({"value": "n/a", "evidence_span": {"kind": "structured_fact"}}) is None
    assert citations.fact_line({"value": 1, "evidence_span": {"kind": "filing_text"}}) is None


def test_citation_kinds_follow_the_marker():
    assert citations.citation_kind({"n": 1}) == "passage"
    assert citations.citation_kind({"n": "F1"}) == "fact"
    assert citations.citation_kind({"n": "D3"}) == "derived"
    assert citations.citation_kind({"n": 2, "evidence_span": {"kind": "structured_fact"}}) == "fact"
    assert citations.citation_kind({"n": 2, "evidence_span": {"kind": "derived_fact"}}) == "derived"


def test_identity_parses_older_header_only_citations():
    identity = citations.citation_identity({
        "header": "BACKGROUND | Robinhood Markets, Inc. | 10-K (period ended 2025-12-31) | 1A: Risk Factors"})
    assert identity["company"] == "Robinhood Markets, Inc."
    assert identity["form"] == "10-K"
    assert identity["period"] == "2025-12-31"
    assert identity["section"] == "1A: Risk Factors"
    assert identity["ticker"] == "Ticker unavailable"
    assert identity["filed"] == "Not provided"
    filed = citations.citation_identity({"header": "Apple Inc. | 10-Q (filed 2026-08-05) | 7 | MD&A"})
    assert filed["filed"] == "2026-08-05" and filed["section"] == "7 | MD&A"
    assert citations.citation_identity({})["company"] == "Company unavailable"
    assert citations.citation_identity({})["form"] == "Form unavailable"


def test_the_directory_resolves_a_missing_ticker_by_company_name():
    citation = {"company": "Apple Inc.", "form": "10-K"}
    assert citations.citation_identity(citation, {"apple inc.": "AAPL"})["ticker"] == "AAPL"
    assert citations.citation_identity(citation)["ticker"] == "Ticker unavailable"
    assert citations.citation_identity({**citation, "ticker": "AAPL"}, {})["ticker"] == "AAPL"


def test_sources_count_and_title():
    assert citations.sources_count([
        {"n": 1, "accession": "A"}, {"n": 2, "accession": "A"}, {"n": 3, "accession": "B"},
    ]) == "3 passages · 2 known filings"
    assert citations.sources_count([{"n": 1, "accession": "A"}]) == "1 passage · 1 known filing"
    assert citations.sources_count([{"n": 1}, {"n": 2}]) == "2 passages"
    assert citations.sources_count([]) is None
    assert citations.sources_title(False) == "Sources"
    assert citations.sources_title(True) == "Illustrative demo fixtures"


def test_sources_distinguish_facts_calculations_and_passages():
    assert citations.sources_count([
        {"n": "F1", "accession": "A"},
        {"n": "2", "evidence_span": {"kind": "structured_fact"}, "accession": "A"},
        {"n": "D1", "accession": "B"},
        {"n": "3", "evidence_span": {"kind": "filing_text"}, "accession": "B"},
    ]) == "1 passage · 2 facts · 1 calculation · 2 known filings"


def test_a_calculation_without_an_accession_does_not_invent_a_filing():
    assert citations.sources_count([
        {"n": "D1", "accession": "  "},
        {"n": "2", "evidence_span": {"kind": "derived_fact"}},
    ]) == "2 calculations"


def test_missing_source_identity_does_not_inflate_the_known_filing_count():
    assert citations.sources_count([
        {"n": "F1", "accession": "A"}, {"n": "F2", "accession": " A "},
        {"n": "F3"},
    ]) == "3 facts · 1 known filing"


def test_a_report_hides_the_fact_cells_from_the_cards():
    cards = citations.presented_citations([
        {"n": "F8", "company": "Apple Inc.", "url": SEC_DOC, "snippet": "revenue"},
        {"n": "D171", "company": "Apple Inc.", "url": SEC_DOC, "snippet": "margin"},
        {"n": 1, "company": "Apple Inc.", "url": SEC_DOC, "snippet": "a passage"},
    ], hide_facts=True)
    assert [card["n"] for card in cards] == ["D171", "1"]
    assert [card["kind"] for card in cards] == ["derived", "passage"]


def test_the_snippet_falls_back_to_the_excerpt_note():
    (card,) = citations.presented_citations([{"n": 1, "company": "Apple Inc."}])
    assert card["snippet"] == "Excerpt unavailable."
    assert card["url"] is None and card["link_label"] is None
    assert card["meta"] == "Form unavailable · Reporting period unavailable"
    assert card["details"] == "Filed Not provided"


def test_the_fact_line_keeps_the_sign_of_a_loss():
    assert citations.fact_line({
        "metric": "net_income", "value": -1200000000, "unit": "USD",
        "period_end": "2025-12-31",
        "evidence_span": {"kind": "structured_fact"},
    }) == "Net income for the period ended 2025-12-31: -$1.2 billion"
