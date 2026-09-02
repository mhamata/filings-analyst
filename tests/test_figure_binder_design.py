"""Removed-but-supported sentences from the 2026-09-02 omission dump, now bound.

Each case is a real answer sentence and the real passage it was judged
against. They fail with an exception-based binder; they must pass with the
normalised one, and fabricated variants must still fail."""
from __future__ import annotations

from fa import graph


def _block(n, text, **meta):
    return {"n": n, "header": meta.pop("header", "Co | 10-K | 7: MD&A"), "text": text,
            "company": meta.pop("company", None), "ticker": meta.pop("ticker", None), **meta}


NVDA_REPURCHASE = _block(1, (
    "Capital Return to Shareholders We repurchased 70 million and 262 million shares of our common "
    "stock for $12.6 billion and $36.7 billion during the third quarter and first nine months of "
    "fiscal year 2026, respectively. On August 26, 2025, our Board of Directors approved an additional "
    "$60.0 billion in share repurchase authorization, without expiration. As of October 26, 2025, we were "
    "authorized, subject to certain specifications, to repurchase up to $62.2 billion of our common stock. "
    "From October 27, 2025 through November 14, 2025, we repurchased 6 million shares for $1.1 billion "
    "pursuant to a pre-established trading plan."), company="NVIDIA CORP", ticker="NVDA",
    period_end="2025-10-26", fiscal_year_end_month=1)


def test_distributive_repurchase_figures_bind_per_period():
    sentence = ("In NVIDIA's 10-Q for the period ended October 26, 2025, the company said it repurchased "
                "70 million shares of its common stock for $12.6 billion during the third quarter of fiscal "
                "year 2026, and 262 million shares for $36.7 billion during the first nine months of fiscal "
                "year 2026. [1]")
    for claim in ("70 million shares", "$12.6 billion", "262 million shares", "$36.7 billion"):
        assert graph._context_supports_claim(claim, sentence, [NVDA_REPURCHASE]), claim
    wrong = sentence.replace("$12.6 billion", "$14.6 billion")
    assert not graph._context_supports_claim("$14.6 billion", wrong, [NVDA_REPURCHASE])


def test_authorization_figures_bind_from_adjacent_sentences():
    sentence = ("The filing also says NVIDIA's Board of Directors approved an additional $60.0 billion in "
                "share repurchase authorization on August 26, 2025, without expiration, and that as of "
                "October 26, 2025 NVIDIA was authorized to repurchase up to $62.2 billion of its common stock. [1]")
    assert graph._context_supports_claim("$60.0 billion", sentence, [NVDA_REPURCHASE])
    assert graph._context_supports_claim("$62.2 billion", sentence, [NVDA_REPURCHASE])


META_RL = _block(2, (
    "Reality Labs RL loss from operations in the three months ended June 30, 2026 increased $89 million, "
    "or 2%, compared to the same period in 2025, driven by higher RL costs and expenses partially offset "
    "by an increase in revenue. RL loss from operations in the six months ended June 30, 2026 increased "
    "$92 million, or 1%, compared to the same period in 2025."), company="Meta Platforms, Inc.",
    ticker="META", period_end="2026-06-30", fiscal_year_end_month=12)


def test_explanatory_tail_does_not_make_a_second_subject():
    sentence = ("Meta's RL loss from operations in the three months ended June 30, 2026 increased $89 million, "
                "or 2%, compared to the same period in 2025, driven by higher RL costs and expenses partially "
                "offset by an increase in revenue. [2]")
    assert graph._context_supports_claim("$89 million", sentence, [META_RL])
    assert graph._context_supports_claim("2%", sentence, [META_RL])
    assert not graph._context_supports_claim("$99 million", sentence.replace("$89", "$99"), [META_RL])


META_RL_REVENUE = _block(4, (
    "Reality Labs RL revenue in the three and six months ended June 30, 2026 increased $61 million, or 16%, "
    "and $51 million, or 7%, respectively, compared to the same periods in 2025. The increases were driven "
    "by higher sales of AI glasses, partially offset by lower Meta Quest sales."),
    company="Meta Platforms, Inc.", ticker="META", period_end="2026-06-30", fiscal_year_end_month=12)


def test_appositive_pairs_distribute_to_their_own_period():
    sentence = ("Meta's RL revenue in the three months ended June 30, 2026 increased $61 million, or 16%, "
                "compared to the same period in 2025, driven by higher sales of AI glasses, partially offset "
                "by lower Meta Quest sales. [4]")
    assert graph._context_supports_claim("$61 million", sentence, [META_RL_REVENUE])
    assert graph._context_supports_claim("16%", sentence, [META_RL_REVENUE])
    six = sentence.replace("three months", "six months").replace("$61 million, or 16%", "$51 million, or 7%")
    assert graph._context_supports_claim("$51 million", six, [META_RL_REVENUE])
    swapped = sentence.replace("$61 million", "$51 million")
    assert not graph._context_supports_claim("$51 million", swapped, [META_RL_REVENUE])


MSFT_8K = _block(1, (
    "Revenue in Intelligent Cloud was $39.3 billion and increased 32% (up 31% in constant currency), with "
    "the following business highlights: • Azure and other cloud services revenue increased 43% Revenue in "
    "More Personal Computing was $12.9 billion and decreased 4% (down 5% in constant currency)."),
    header="Microsoft Corp | 8-K (period ended 2026-06-30) | Exhibit 99.1", company="Microsoft Corp",
    ticker="MSFT", period_end="2026-06-30", form="8-K", fiscal_year_end_month=6)


def test_bullet_figure_takes_the_period_from_the_filing():
    sentence = ("The Microsoft 8-K said Azure and other cloud services revenue for the Three Months Ended "
                "June 30, 2026 increased 43%. [1]")
    assert graph._context_supports_claim("43%", sentence, [MSFT_8K])
    assert not graph._context_supports_claim("41%", sentence.replace("43%", "41%"), [MSFT_8K])


GOOG_FINES = _block(5, (
    "Shopping: In June 2017, the EC announced its decision that certain actions taken by Google relating to "
    "its display and ranking of shopping search results and ads infringed European antitrust laws and imposed "
    "a €2.4 billion ($2.7 billion as of June 27, 2017) fine. On September 11, 2017, we appealed the EC "
    "decision to the General Court, and on September 10, 2024, the European Court of Justice rejected our "
    "appeal and upheld the fine. In 2024, we made a cash payment of $3.0 billion for the fine."),
    header="Alphabet Inc. | 10-K (period ended 2024-12-31, FY2024) | 8: Notes", company="Alphabet Inc.",
    ticker="GOOGL", period_end="2024-12-31", fiscal_year_end_month=12)


def test_euro_fine_with_conversion_and_synthesised_sentence_binds():
    sentence = ("For Shopping, Alphabet says the European Court of Justice in September 2024 rejected its "
                "appeal and upheld the €2.4 billion fine. [5]")
    assert graph._context_supports_claim("€2.4 billion", sentence, [GOOG_FINES])
    assert not graph._context_supports_claim("€2.9 billion", sentence.replace("€2.4", "€2.9"), [GOOG_FINES])


NVDA_H200 = _block(1, (
    "The new licenses require an inspection process in the United States prior to any shipment to the "
    "customer. As a result, any H200s shipped under the new licensing program are subject to a 25% tariff "
    "upon importation into the United States. We have been unable to pass along any of the tariff to our "
    "customers, and do not anticipate being able to do so."), company="NVIDIA CORP", ticker="NVDA",
    period_end="2026-07-26", fiscal_year_end_month=1)


def test_percent_bound_when_answer_merges_two_passage_sentences():
    sentence = ("The filing also said the H200 licenses require inspection in the United States before "
                "shipment, so any H200 shipped under that program is subject to a 25% tariff upon importation "
                "into the United States. [1]")
    assert graph._context_supports_claim("25%", sentence, [NVDA_H200])


def test_percent_beside_a_constant_currency_parenthetical_binds():
    sentence = ("Microsoft's Intelligent Cloud revenue for the quarter ended June 30, 2026 was $39.3 billion "
                "and increased 32%, and Azure and other cloud services revenue increased 43%. [1]")
    assert graph._context_supports_claim("32%", sentence, [MSFT_8K])
    assert not graph._context_supports_claim("34%", sentence.replace("32%", "34%"), [MSFT_8K])


def test_shortened_actor_and_reordered_noun_still_bind():
    sentence = ("NVIDIA also reported that on August 26, 2025, its Board approved an additional share repurchase "
                "authorization of $60.0 billion, and as of October 26, 2025, NVIDIA was authorized to repurchase "
                "up to $62.2 billion. [1]")
    assert graph._context_supports_claim("$60.0 billion", sentence, [NVDA_REPURCHASE])


NVDA_EXCISE = _block(1, (
    "The U.S. Inflation Reduction Act of 2022 requires a 1% excise tax on certain share repurchases in excess "
    "of shares issued for employee compensation made after December 31, 2022. The excise tax is included in "
    "the cost of the share repurchases and was not significant for the third quarter and first nine months of "
    "fiscal year 2026."), company="NVIDIA CORP", ticker="NVDA", period_end="2025-10-26", fiscal_year_end_month=1)


def test_label_less_percent_accepts_a_year_the_passage_discusses():
    sentence = ("NVIDIA further said the 1% excise tax on certain share repurchases is included in repurchase cost "
                "and was not significant in the third quarter and first nine months of fiscal year 2026. [1]")
    assert graph._context_supports_claim("1%", sentence, [NVDA_EXCISE])


TSLA_RPO = _block(6, (
    "As of June 30, 2026, total transaction price allocated to performance obligations that were unsatisfied or "
    "partially unsatisfied for contracts with an original expected length of more than one year was $10.05 "
    "billion. Of this amount, we expect to recognize $4.56 billion in the next 12 months and the rest over the "
    "remaining performance obligation period."), company="Tesla, Inc.", ticker="TSLA", period_end="2026-06-30",
    fiscal_year_end_month=12)


def test_rounded_figure_and_inflected_verbs_bind():
    first = ("At June 30, 2026, Tesla disclosed that total transaction price allocated to unsatisfied performance "
             "obligations for contracts longer than one year was $10.1 billion. [6]")
    assert graph._context_supports_claim("$10.1 billion", first, [TSLA_RPO])
    second = ("Tesla said it expected to recognize $4.6 billion of this amount in the next 12 months, with the rest "
              "recognized over the remaining performance obligation period. [6]")
    assert graph._context_supports_claim("$4.6 billion", second, [TSLA_RPO])


def test_stems_unify_inflections_without_merging_distinct_words():
    assert graph._stem("recognize") == graph._stem("recognized") == graph._stem("recognizes")
    assert graph._stem("expected") == graph._stem("expect") == graph._stem("expects")
    assert graph._stem("increase") == graph._stem("increased")
    assert graph._stem("expense") != graph._stem("expend")


GOOG_PLAY = _block(2, (
    "Google Play: In July 2021, a number of state Attorneys General filed a lawsuit alleging that Android and "
    "Google Play violated U.S. antitrust laws and state antitrust and consumer protection laws. In September 2023, "
    "we reached a settlement in principle with 50 state Attorneys General and three territories and recognized a "
    "charge. In May 2024, we funded the settlement amount to an escrow agent."),
    header="Alphabet Inc. | 10-K (period ended 2024-12-31, FY2024) | 8: Notes", company="Alphabet Inc.",
    ticker="GOOGL", period_end="2024-12-31", fiscal_year_end_month=12)


def test_list_items_inherit_the_heading_citation():
    draft = ("Alphabet's filings discuss these antitrust matters: [2]\n"
             "- Google Play: The filing says Alphabet reached a settlement in principle in September 2023 with "
             "50 state Attorneys General and three territories, and funded the settlement amount to an escrow "
             "agent in May 2024.\n"
             "- Android: The filing says the appeal remains pending. [2]")
    state = {"standalone_question": "What antitrust matters does Alphabet discuss?", "draft": draft,
             "blocks": [GOOG_PLAY], "analysis": {"company_names": ["Alphabet Inc."], "tickers": ["GOOGL"]},
             "draft_quotes": {}, "draft_figures": {}, "retries": 3, "failure_count": None}

    result = graph._verify_narrative(state)

    assert result["verification_failed"] is False
    assert result.get("omitted_sentences", 0) == 0
    assert "50 state Attorneys General" in result["answer"]


GOOG_SHOPPING = _block(2, (
    "Shopping: In June 2017, the EC announced its decision that certain actions taken by Google relating to "
    "its display and ranking of shopping search results and ads infringed European antitrust laws and imposed "
    "a €2.4 billion fine. In September 2024, the European Court of Justice rejected our appeal and upheld the "
    "€2.4 billion fine. In 2024, we made a cash payment of $3.0 billion for the fine."),
    header="Alphabet Inc. | 10-K (period ended 2024-12-31, FY2024) | 8: Notes", company="Alphabet Inc.",
    ticker="GOOGL", period_end="2024-12-31", fiscal_year_end_month=12)


def test_a_label_in_the_next_clause_does_not_become_this_figures_subject():
    sentence = ("For Shopping, Alphabet says the European Court of Justice rejected its appeal in September 2024 "
                "and upheld the €2.4 billion fine, and Alphabet's cash payment for the fine in 2024 was $3.0 billion. [2]")
    assert graph._context_supports_claim("€2.4 billion", sentence, [GOOG_SHOPPING])
    assert graph._context_supports_claim("$3.0 billion", sentence, [GOOG_SHOPPING])


def test_table_row_quote_may_skip_columns():
    block = {"n": 3, "text": ("(in millions, except percentages)\n\nFamily of Apps | 23,394 | 24,971 | (6)% | 50,294 | 46,736 | 8%\n"
                              "Reality Labs | (4,619) | (4,530) | (2)% | (8,647) | (8,739) | 1%\n"
                              "Total income from operations | 18,775 | 20,441 | (8)% | 41,647 | 37,997 | 10%")}
    sentence = "Reality Labs lost $(8,647) million in the six months. [3]"
    assert graph._quote_block({"block": 3, "span": "Reality Labs | (8,647) | (8,739) | 1%"}, sentence, [block]) is block
    assert graph._quote_block({"block": 3, "span": "Reality Labs | (8,739) | (8,647)"}, sentence, [block]) is None
    assert graph._quote_block({"block": 3, "span": "Family of Apps | (8,647)"}, sentence, [block]) is None


def test_a_sentence_citing_the_wrong_block_is_re_cited_not_removed():
    other = _block(7, "Our Board of Directors approved a dividend policy in 2025.", company="NVIDIA CORP", ticker="NVDA",
                   period_end="2025-10-26", fiscal_year_end_month=1)
    state = {"standalone_question": "What does NVIDIA report about share repurchases?",
             "draft": ("From October 27, 2025 through November 14, 2025, NVIDIA repurchased 6 million shares for "
                       "$1.1 billion pursuant to a pre-established trading plan. [7]"),
             "blocks": [other, NVDA_REPURCHASE], "analysis": {"company_names": ["NVIDIA CORP"], "tickers": ["NVDA"]},
             "draft_quotes": {}, "draft_figures": {}, "retries": 3, "failure_count": None}

    result = graph._verify_narrative(state)

    assert result["verification_failed"] is False
    assert result.get("omitted_sentences", 0) == 0
    assert result["answer"].endswith("[1]")          # re-cited to the block that states it
    assert result["citations_repaired"] == 1


def test_a_figure_no_block_states_is_still_removed():
    state = {"standalone_question": "What does NVIDIA report about share repurchases?",
             "draft": "NVIDIA repurchased 9 million shares for $2.9 billion under the plan. [1]",
             "blocks": [NVDA_REPURCHASE], "analysis": {"company_names": ["NVIDIA CORP"], "tickers": ["NVDA"]},
             "draft_quotes": {}, "draft_figures": {}, "retries": 3, "failure_count": None}

    result = graph._verify_narrative(state)

    assert result["verification_failed"] is True or result.get("omitted_sentences")


def test_a_bare_decimal_must_appear_in_the_passage_and_never_crashes():
    block = {"n": 1, "header": "Co | 10-Q | 2: MD&A", "text": "The debt-to-equity ratio was 0.76 at quarter end."}
    base = {"standalone_question": "What was the ratio?", "blocks": [block], "analysis": {},
            "draft_quotes": {}, "draft_figures": {}, "retries": 3, "failure_count": None}

    kept = graph._verify_narrative({**base, "draft": "The debt-to-equity ratio was 0.76 at quarter end. [1]"})
    assert kept["verification_failed"] is False and "0.76" in kept["answer"]

    removed = graph._verify_narrative({**base, "draft": "The debt-to-equity ratio was 0.81 at quarter end. [1]"})
    assert removed["verification_failed"] is True or removed.get("omitted_sentences")

    quoted = graph._verify_narrative({**base, "draft": "The ratio was 0.76 at quarter end. [1]",
                                      "draft_quotes": {graph._sentence_key("The ratio was 0.76 at quarter end. [1]"):
                                                       [{"block": 1, "span": "ratio was 0.76"}]}})
    assert quoted["verification_failed"] is False
