"""Follow-ups about a specific name reach the passage that mentions it, and
the web background reads as labeled bullets with the figures a reader wants."""
from __future__ import annotations

from fa import graph, web_enrich


def test_distinctive_terms_keep_names_and_drop_function_and_metric_words():
    analysis = {"company_names": ["Robinhood Markets, Inc."], "tickers": ["HOOD"]}

    assert graph._distinctive_terms(
        "can you tell me more about their risk and problem with virtu?", analysis) == ["virtu"]
    assert graph._distinctive_terms(
        "What was Robinhood's revenue last quarter?", analysis) == []
    terms = graph._distinctive_terms(
        "What did the Netlist jury verdict assign to Micron?",
        {"company_names": ["Micron Technology Inc"], "tickers": ["MU"]})
    assert "netlist" in terms and "micron" not in terms


class _CountConnection:
    def __init__(self, counts):
        self.counts = counts

    def execute(self, sql, params):
        term = params[1]
        return _Row(self.counts.get(term, 0))

    def close(self):
        pass


class _Row:
    def __init__(self, value):
        self.value = value

    def fetchone(self):
        return (self.value,)


def test_entity_guarantee_fetches_rare_names_and_reports_absent_ones(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", lambda: _CountConnection({"virtu": 7, "zephyrix": 0}))
    monkeypatch.setattr(graph, "get_embeddings",
                        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("no embeddings in tests")))
    calls = []

    class Doc:
        def __init__(self, text):
            self.page_content = text

    class FakeLexical:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        def invoke(self, query):
            return [Doc("Virtu means Virtu Financial, Inc."),
                    Doc("A problem with Virtu could impair overnight trading.")]

    monkeypatch.setattr(graph, "LexicalFilingRetriever", FakeLexical)
    chosen = {}
    monkeypatch.setattr(graph, "expand_parents", lambda docs, budget_tokens: chosen.setdefault("docs", docs) and [
        type("B", (), {"n": 0, "accession": "acc", "header": "Robinhood | 10-K | 1: Business",
                       "text": docs[0].page_content,
                       "chunk_ids": [9], "url": "https://www.sec.gov/x"})()])

    added, absent, hints = graph._entity_guarantee(
        "tell me about the problem with virtu and zephyrix",
        {"company_names": ["Robinhood Markets, Inc."], "tickers": ["HOOD"]},
        [1783879], ["0001783879-26-000023"],
        [{"text": "General risk factors about growth and regulation."}], next_n=5)

    assert [block["n"] for block in added] == [5]
    assert added[0]["header"].endswith("| mentions virtu")
    # the passage carrying the question's other words outranks the glossary entry
    assert chosen["docs"][0].page_content.startswith("A problem with Virtu")
    assert absent == ["zephyrix"]
    assert hints == ['"virtu" appears in block(s) 5']
    assert calls[0]["accessions"] == ["0001783879-26-000023"]


def test_entity_guarantee_is_silent_when_the_name_is_already_in_context(monkeypatch):
    monkeypatch.setattr(graph.db, "connect", lambda: (_ for _ in ()).throw(AssertionError("no query")))

    added, absent, hints = graph._entity_guarantee(
        "problem with virtu", {"tickers": ["HOOD"]}, [1783879], None,
        [{"n": 2, "text": "A problem with Virtu could make it harder to support trading."}], next_n=3)

    assert (added, absent) == ([], [])
    assert hints == ['"virtu" appears in block(s) 2']


def test_generate_tells_the_model_when_a_name_is_absent(monkeypatch):
    captured = {}

    class Model:
        def bind(self, **kwargs):
            return self

        def invoke(self, messages):
            captured["user"] = messages[1]["content"]
            return type("R", (), {"content": "The passages never mention Zephyrix. [1]"})()

    monkeypatch.setattr(graph, "_model", lambda fast=False: Model())
    graph.generate({"standalone_question": "What about Zephyrix?", "analysis": {},
                    "facts_payload": None, "missing_entities": ["zephyrix"],
                    "entity_hints": ['"virtu" appears in block(s) 2'],
                    "blocks": [{"n": 1, "header": "h", "text": "Risk factors."}]})

    assert 'never mention "zephyrix"' in captured["user"]
    assert 'FOCUS: the question names something specific. "virtu" appears in block(s) 2' in captured["user"]


# --------------------------------------------------------------- web card --

def test_regulatory_figures_are_allowed_but_company_financials_are_not():
    forbidden = web_enrich._forbidden_background_sentence
    assert forbidden("The SEC fined Robinhood $65 million in 2020 over best-execution failures.") is False
    assert forbidden("Robinhood's Rule 606 reports show Virtu as its largest venue.") is False
    assert forbidden("Robinhood's revenue rose 20% to $2.1 billion last quarter.") is True
    assert forbidden("Analysts expect the stock price to climb.") is True
    assert forbidden("Investors should buy the shares before earnings.") is True


def test_bulleted_background_keeps_each_labeled_bullet_with_its_source():
    text = ("- Regulatory record: The SEC fined Robinhood $65 million in 2020. It also faulted best execution.\n"
            "- Market structure: Virtu executes a large share of retail orders.\n"
            "- Ignored: This bullet has no credible source.")
    first_end = text.index("\n")
    second_end = text.index("\n", first_end + 1)
    annotations = [
        {"url": "https://www.reuters.com/a", "title": "Reuters", "start": 0, "end": first_end},
        {"url": "https://www.marketwatch.com/b", "title": "MarketWatch", "start": first_end + 1, "end": second_end},
        {"url": "https://randomblog.example/c", "title": "Blog", "start": second_end + 1, "end": len(text)},
    ]

    result = web_enrich.source_bound_background(text, annotations)

    lines = result["text"].split("\n")
    assert len(lines) == 2
    assert lines[0].startswith("- Regulatory record: The SEC fined Robinhood $65 million in 2020. It also faulted best execution.")
    assert lines[0].endswith("[W1]") and lines[1].endswith("[W2]")
    assert [source["domain"] for source in result["sources"]] == ["reuters.com", "marketwatch.com"]


def test_prose_background_still_splits_by_sentence():
    text = "Virtu is a market maker. Robinhood routes orders to it."
    annotations = [{"url": "https://www.reuters.com/a", "title": "Reuters", "start": 0, "end": len(text)}]

    result = web_enrich.source_bound_background(text, annotations)

    assert result["text"].count("\n") == 1
    assert result["text"].startswith("- Virtu is a market maker. [W1]")


# --------------------------------------------------- digits inside names --

def test_a_number_inside_a_product_name_is_not_a_count_claim():
    blocks = [{"n": 2, "text": "Currently brokerage trades executed overnight primarily are routed "
                               "through one Liquidity Provider - Virtu, to support Robinhood 24 Hour Market."}]
    sentence = ("Orders through Robinhood 24 Hour Market are routed primarily through one "
                "liquidity provider, Virtu. [2]")

    assert graph.numkinds.counts(sentence) == []
    span = graph.numkinds.classify_numbers(sentence)[0]
    assert span.kind == "name"
    assert graph._copied_from_cited_block(sentence, span, blocks) is True


def test_a_real_count_with_lowercase_neighbours_is_still_checked():
    blocks = [{"n": 1, "text": "We operate 24 data centers across three regions."}]
    sentence = "The company operates 24 data centers. [1]"
    (span,) = graph.numkinds.counts(sentence)

    # "operates 24 data" is not in the passage ("operate 24 data" is), so the
    # count goes to the binder instead of being accepted as a verbatim copy
    assert graph._copied_from_cited_block(sentence, span, blocks, require_both=True) is False


def test_a_verbatim_count_copy_is_accepted():
    blocks = [{"n": 1, "text": "We operate 24 data centers across three regions."}]
    sentence = "The company said it will operate 24 data centers. [1]"
    (span,) = graph.numkinds.counts(sentence)

    assert graph._copied_from_cited_block(sentence, span, blocks, require_both=True) is True


def test_a_name_absent_from_the_passage_is_flagged_by_the_verifier():
    block = {"n": 1, "header": "Co | 10-K | 1A", "text": "We route orders to several liquidity providers."}
    state = {"standalone_question": "How are orders routed?",
             "draft": "Orders flow through the Apex 24 Hour Desk. [1]",
             "blocks": [block], "analysis": {}, "draft_quotes": {}, "retries": 3, "failure_count": None}

    result = graph._verify_narrative(state)

    assert result["verification_failed"] is True or result.get("omitted_sentences")


def test_rule_numbers_are_never_counts():
    assert graph.numkinds.counts("Rule 606 reports and Regulation NMS Rule 612 apply. [1]") == []


def test_web_sources_lose_tracking_parameters_and_get_readable_edgar_titles():
    assert web_enrich._clean_url("https://www.sec.gov/Archives/x/hood-20251231.htm?utm_source=openai") == \
        "https://www.sec.gov/Archives/x/hood-20251231.htm"
    assert web_enrich._clean_url("https://www.reuters.com/a?id=3&utm_source=openai") == "https://www.reuters.com/a?id=3"
    assert web_enrich._display_title("hood-20251231", "https://www.sec.gov/Archives/x/hood-20251231.htm") == \
        "HOOD SEC filing for the period ended 2025-12-31"
    assert web_enrich._display_title("SEC Charges Robinhood", "https://www.sec.gov/news") == "SEC Charges Robinhood"
    assert web_enrich._display_title("", "https://www.reuters.com/a") == "reuters.com"


def test_long_bulleted_cards_are_cut_on_whole_bullets_and_prune_unused_sources():
    bullets = [f"- Point {i}: " + ("word " * 200).strip() + "." for i in range(1, 6)]
    text = "\n".join(bullets)
    annotations, position = [], 0
    for i, bullet in enumerate(bullets, start=1):
        annotations.append({"url": f"https://www.reuters.com/{i}", "title": f"R{i}",
                            "start": position, "end": position + len(bullet)})
        position += len(bullet) + 1

    result = web_enrich.source_bound_background(text, annotations)

    lines = result["text"].split("\n")
    assert 1 < len(lines) < 5
    assert all(line.endswith(f"[W{i}]") for i, line in enumerate(lines, start=1))
    assert [source["n"] for source in result["sources"]] == list(range(1, len(lines) + 1))


def test_bare_host_titles_become_the_domain():
    assert web_enrich._display_title("www.finra.org", "https://www.finra.org/x") == "finra.org"


def test_repair_feedback_forbids_talking_about_the_correction():
    feedback = graph._repair_feedback(["$8.0 million is not present in its cited filing block"], "Draft. [1]")

    assert "never mention these corrections" in feedback


def test_the_company_itself_is_not_a_person_whose_quote_must_be_found():
    state = {"analysis": {"company_names": ["Robinhood Markets, Inc."], "tickers": ["HOOD"]},
             "blocks": [{"n": 1, "header": "Robinhood Markets, Inc. | 10-K | 1A: RISK FACTORS", "text": "x"}]}

    assert graph._speaker_is_company("Robinhood Markets", state) is True
    assert graph._speaker_is_company("HOOD", state) is True
    assert graph._speaker_is_company("Tim Cook", state) is False


def test_what_does_the_company_say_is_verified_as_a_filing_question(monkeypatch):
    block = {"n": 1, "header": "Robinhood Markets, Inc. | 10-K | 1A: RISK FACTORS",
             "text": "Brokerage trades executed overnight are routed primarily through one Liquidity Provider - Virtu."}
    state = {"standalone_question": "What does Robinhood Markets say in its latest SEC filing about Virtu?",
             "draft": "Robinhood says overnight trades are routed primarily through one liquidity provider, Virtu. [1]",
             "blocks": [block], "analysis": {"company_names": ["Robinhood Markets, Inc."], "tickers": ["HOOD"]},
             "draft_quotes": {}, "retries": 3, "failure_count": None}

    result = graph._verify_narrative(state)

    assert result["verification_failed"] is False
    assert result["answer"].startswith("Robinhood says overnight trades")


def test_fragment_titles_are_tidied():
    assert web_enrich._display_title("\u2022 Also beginning in July 2016, when RHF introduced", "https://www.finra.org/x") == \
        "Also beginning in July 2016, when RHF introduced"
    long_title = "A " * 60
    assert web_enrich._display_title(long_title, "https://www.finra.org/x").endswith("\u2026")


# ------------------------------------------------ declared figures + coverage --

def test_structured_draft_collects_declared_figures():
    content = ('{"sentences": [{"text": "The SEC penalty was $45 million. [2]", "citations": [2],'
               ' "quotes": [{"block": 2, "span": "civil penalty of $45 million"}],'
               ' "figures": [{"text": "$45 million", "subject": "civil penalty", "period": "January 13, 2025", "block": 2}]}]}')
    figures = {}

    prose, quotes = graph._parse_structured_draft(content, figures)

    assert prose == "The SEC penalty was $45 million. [2]"
    assert list(figures.values()) == [[{"text": "$45 million", "subject": "civil penalty",
                                        "period": "January 13, 2025", "block": 2}]]


def test_declared_figure_is_a_second_chance_through_the_same_binder(monkeypatch):
    seen = {}

    def fake_supports(claim, sentence, blocks):
        seen["sentence"] = sentence
        return "civil penalty" in sentence

    monkeypatch.setattr(graph, "_context_supports_claim", fake_supports)
    declared = [{"text": "$45 million", "subject": "civil penalty", "period": "January 13, 2025", "block": 2}]

    assert graph._declared_figure_supports("$45 million", "Robinhood paid $45 million. [2]", declared, []) is True
    assert seen["sentence"] == "civil penalty was $45 million for January 13, 2025. [2]"
    assert graph._declared_figure_supports("$45 million", "Robinhood paid $45 million. [2]",
                                           [{"text": "$45 million", "subject": "", "period": ""}], []) is False
    assert graph._declared_figure_supports("$45 million", "Robinhood paid $45 million.", declared, []) is False


def test_quote_covered_omissions_are_recognised():
    block = {"n": 1, "text": "Currently brokerage trades executed overnight primarily are routed "
                             "through one Liquidity Provider - Virtu, to support Robinhood 24 Hour Market."}
    assert graph._covered_by_cited_blocks(
        "Trades are routed through Robinhood 24 Hour Market. [1]", [block]) is True
    assert graph._covered_by_cited_blocks(
        "Virtu handled 60% of the flow. [1]", [block]) is False
    assert graph._covered_by_cited_blocks("No figures here. [1]", [block]) is False


def test_verify_reports_omitted_details_with_reasons_and_coverage():
    block = {"n": 1, "header": "Co | 10-K | 1A", "text": "We route orders to several liquidity providers."}
    state = {"standalone_question": "How are orders routed?",
             "draft": "Orders are routed to several liquidity providers. [1] Virtu handled 60% of the flow. [1]",
             "blocks": [block], "analysis": {}, "draft_quotes": {}, "draft_figures": {},
             "retries": 3, "failure_count": None}

    result = graph._verify_narrative(state)

    assert result["omitted_sentences"] == 1
    assert result["omitted_details"][0]["sentence"].startswith("Virtu handled 60%")
    assert result["omitted_details"][0]["quote_covered"] is False
    assert any("60%" in reason for reason in result["omitted_details"][0]["reasons"])


# ------------------------------------------------------- sentence joining --

def _sentences(text):
    return [m.group(0).strip() for m in graph._sentence_matches(text)]


def test_a_quotation_with_an_ellipsis_stays_one_sentence():
    text = ('In the latest 10-K, the risk involving Virtu is that trades are "primarily ... routed '
            'through one Liquidity Provider - Virtu," so if Virtu leaves, revenue could fall. [2] '
            'More broadly, the filing describes reliance on providers. [2]')
    sentences = _sentences(text)
    assert len(sentences) == 2
    assert sentences[0].startswith("In the latest 10-K") and sentences[0].endswith("could fall. [2]")


def test_lowercase_fragments_rejoin_but_real_sentences_do_not():
    assert _sentences("Revenue rose. [1] It fell later. [1]") == ["Revenue rose. [1]", "It fell later. [1]"]
    assert _sentences("Apple Inc. reported growth. [1] The U.S. market led. [1]") == [
        "Apple Inc. reported growth. [1]", "The U.S. market led. [1]"]
    assert _sentences("The filing says etc. and then continues. [1]") == ["The filing says etc. and then continues. [1]"]


def test_a_stray_quote_cannot_swallow_a_paragraph():
    text = 'He said "hello. [1] A second sentence. [1] A third one. [1] A fourth one. [1] A fifth one. [1]'
    assert len(_sentences(text)) >= 2


def test_verifier_keeps_the_quoted_virtu_sentence_whole():
    block = {"n": 2, "header": "Robinhood Markets, Inc. | 10-K | 1A: RISK FACTORS",
             "text": ("currently brokerage trades executed overnight primarily are routed through one "
                      "Liquidity Provider - Virtu. If Virtu becomes unwilling or unable to do business with us "
                      "in the future, we may be unable to find additional Liquidity Providers to support "
                      "Robinhood 24 Hour Market, which could negatively impact our transaction-based revenue.")}
    draft = ('In its latest 10-K, the specific risk involving Virtu is that brokerage trades executed '
             'overnight are "primarily ... routed through one Liquidity Provider - Virtu," so if Virtu '
             'becomes unwilling or unable to do business with the company, it may be unable to find '
             'additional Liquidity Providers to support Robinhood 24 Hour Market. [2]')
    state = {"standalone_question": "What is the risk with Virtu?", "draft": draft, "blocks": [block],
             "analysis": {"company_names": ["Robinhood Markets, Inc."], "tickers": ["HOOD"]},
             "draft_quotes": {}, "draft_figures": {}, "retries": 3, "failure_count": None}

    result = graph._verify_narrative(state)

    assert result["verification_failed"] is False
    assert result.get("omitted_sentences", 0) == 0
    assert result["answer"].startswith("In its latest 10-K")


def test_figures_present_distinguishes_binder_problems_from_fabrication():
    block = {"n": 1, "text": ("In the second quarter and first half of fiscal year 2027, we repurchased 94 million "
                              "and 203 million shares of our common stock for $19.7 billion and $39.8 billion, "
                              "respectively.")}
    assert graph._figures_present_in_blocks(
        "NVIDIA repurchased 94 million shares for $19.7 billion in the second quarter. [1]", [block]) is True
    assert graph._figures_present_in_blocks(
        "NVIDIA repurchased 94 million shares for $21.0 billion in the second quarter. [1]", [block]) is False
    assert graph._figures_present_in_blocks("No figures here. [1]", [block]) is False
