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
