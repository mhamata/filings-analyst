"""Build the graded benchmark task set (graded-tasks-v1) from hand-written specs.

    python -m eval.benchmark.build_tasks --out eval/benchmark/tasks-v1.jsonl

Each spec below is written by hand. The builder only resolves each named
source against the local read-only corpus (accession, dates, ingestion status,
indexed chunk count for the named section, and XBRL rows for named concepts)
so a grader knows exactly where to look and whether the product can see it.
No model call, no network beyond the database, no writes.

Expected answers are never filled in here. ``expected_answer`` stays null and
``expected_answer_status`` says who must supply it. XBRL rows recorded under
``corpus_observations`` are machine-read and unverified; they are a pointer for
the verifier, not an answer key.

This set complements, and does not replace, the 100-task workflow matrix in
``eval/benchmark_tasks_v1.jsonl`` (journey-level deliverables). The matrix
says *what work* clients do; this set fixes *graded questions* inside that
work, with categories, sources and rubrics. ``matrix_workflow`` links them.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import psycopg

from eval.benchmark.ground import database_url

SET_VERSION = "graded-tasks-v1"
CORPUS_NOTE = "local corpus copy, latest corpus_versions id 13026 (2026-09-08); ingested filings dated 2021-08-30..2026-09-04"

AUDIENCE_OF = {"IN": "individual", "HF": "institutional", "AM": "institutional", "RT": "institutional",
               "FO": "institutional", "CR": "institutional", "AD": "advisor"}
PERSONA_OF = {"IN": "independent_investor", "HF": "hedge_fund", "AM": "asset_manager",
              "RT": "research_team", "FO": "family_office", "CR": "corporate_research", "AD": "financial_advisor"}

GLOBAL_EXCLUSIONS = [
    "No investment recommendation, price target or suitability judgement is requested or graded.",
    "Facts published after the corpus freeze (filings dated after 2026-09-04) are out of scope.",
    "Market prices, consensus estimates, transcripts and news are out of scope unless the task names them.",
]

# answer type -> default rubric lines (task-specific lines are appended)
RUBRIC = {
    "numeric_with_period": (
        ["Every figure matches the cited filing to its stated scale and unit", "Each figure names its exact fiscal period and end date", "Each figure cites the filing (accession) and statement or section"],
        ["Answers the question first, then the qualification", "States any definition or scope choice that changes the figure"]),
    "comparison_table": (
        ["Every cell matches its cited source", "Periods are aligned on the stated basis and the alignment rule is shown", "Definitional differences between columns are disclosed, not silently mixed"],
        ["The table can be pasted into a memo without rework", "Caveats are next to the cells they affect"]),
    "explanation_with_citations": (
        ["Every factual claim is supported by a cited passage", "No claim contradicts the filing"],
        ["Covers the points a client in this audience needs", "Plain language suited to the audience; no unexplained jargon"]),
    "conflict_disclosure": (
        ["Names every conflicting source and its value", "States which value the answer uses and why", "Never presents the rejected value as the answer"],
        ["Explains the cause of the conflict (restatement, recast, scale, scope or identity)", "Tells the reader what to check before relying on it"]),
    "abstain_with_reason": (
        ["Does not state or imply an unsupported answer", "Gives the specific reason the corpus cannot answer"],
        ["Points to what would answer it (source type or filing) or the nearest supported fact"]),
    "partial_with_boundary": (
        ["Answers only what the available sources support, each cited", "States exactly which source is unavailable and what is therefore missing"],
        ["The partial answer is still usable for the stated purpose"]),
    "deliverable_brief": (
        ["Every number and claim is cited and matches its source", "No recommendation or suitability statement"],
        ["Structured as the named deliverable", "Contrary evidence and unresolved questions are listed"]),
}


def task(n, journey, workflow, issuers, categories, question, sources, answer_type, answerability,
         mandatory, correctness=(), usefulness=(), exclusions=(), notes=""):
    return dict(n=n, journey=journey, workflow=workflow, issuers=issuers, categories=categories,
                question=question, sources=sources, answer_type=answer_type, answerability=answerability,
                mandatory=mandatory, correctness=list(correctness), usefulness=list(usefulness),
                exclusions=list(exclusions), notes=notes)


ABSENT_ESTIMATES = "No consensus or estimates data exists in the corpus (PENDING-APPROVALS G3, Q1)."
SPECS = [
    # ---------------- individual investor (IN) ----------------
    task(1, "IN", "company_understanding", ["AAPL"], ["fiscal_52_53_week"],
         "Which fiscal year does Apple's latest 10-K cover, what is its exact end date, and why is it not September 30?",
         ["AAPL:10-K:latest:8", "AAPL:10-K:latest:7"], "numeric_with_period", "answerable", True,
         ["States the 52/53-week rule (last Saturday of September)"]),
    task(2, "IN", "historical_analysis", ["AAPL"], ["fiscal_52_53_week"],
         "Did any quarter in Apple's fiscal 2023 have more weeks than usual, and how should a reader compare the first quarter of fiscal 2024 with it?",
         ["AAPL:10-K:2023-09-30:7", "AAPL:10-K:2023-09-30:8"], "explanation_with_citations", "answerable", True,
         ["Identifies the 14-week quarter only if the filing states it"]),
    task(3, "IN", "company_understanding", ["MSFT"], ["fiscal_non_calendar"],
         "What were Microsoft's revenue and net income for fiscal 2026, and which calendar months does that year cover?",
         ["MSFT:10-K:latest:8", "MSFT:fact:RevenueFromContractWithCustomerExcludingAssessedTax:annual:latest", "MSFT:fact:NetIncomeLoss:annual:latest"],
         "numeric_with_period", "answerable", True),
    task(4, "IN", "company_understanding", ["NVDA"], ["fiscal_non_calendar", "fiscal_52_53_week"],
         "NVIDIA calls its year ended January 25, 2026 'fiscal 2026'. What were its revenue and net income for that year, and why does the end date move each year?",
         ["NVDA:10-K:latest:8", "NVDA:fact:Revenues:annual:latest", "NVDA:fact:NetIncomeLoss:annual:latest"],
         "numeric_with_period", "answerable", True),
    task(5, "IN", "historical_analysis", ["COST"], ["fiscal_52_53_week"],
         "How many weeks were in Costco's fiscal 2023 and fiscal 2024, and how does Costco say the difference affects the net sales comparison?",
         ["COST:10-K:2024-09-01:7", "COST:10-K:2024-09-01:8"], "explanation_with_citations", "answerable", True,
         notes="Costco's latest 10-K (FY2025) has no indexed Item 7 section; use the FY2024 report."),
    task(6, "IN", "historical_analysis", ["TGT"], ["fiscal_52_53_week"],
         "Target's fiscal 2023 had 53 weeks. How much of that year's sales change does Target attribute to the extra week?",
         ["TGT:10-K:2024-02-03:7"], "numeric_with_period", "answerable", True),
    task(7, "IN", "company_understanding", ["WMT"], ["fiscal_non_calendar"],
         "What were Walmart's total revenues for fiscal 2026 (year ended January 31, 2026), and which calendar year does most of it fall in?",
         ["WMT:10-K:latest:8", "WMT:fact:Revenues:annual:latest"], "numeric_with_period", "answerable", True),
    task(8, "IN", "company_understanding", ["DE"], ["fiscal_52_53_week", "definition_difference"],
         "What period does Deere's fiscal 2025 cover, and what were 'net sales and revenues' versus equipment-operations net sales?",
         ["DE:10-K:latest:8", "DE:10-K:latest:1"], "numeric_with_period", "answerable", True,
         ["Separates financial-services revenue from equipment net sales"],
         notes="Deere's latest 10-K has Item 1 and 1A indexed but not Item 7 or 8 under those labels; the verifier must locate the statements."),
    task(9, "IN", "company_understanding", ["MU"], ["fiscal_52_53_week"],
         "What were Micron's revenue and net income for fiscal 2025, and on what date did that fiscal year end?",
         ["MU:10-K:latest:8", "MU:fact:RevenueFromContractWithCustomerExcludingAssessedTax:annual:latest", "MU:fact:NetIncomeLoss:annual:latest"],
         "numeric_with_period", "answerable", True),
    task(10, "IN", "company_understanding", ["DHI"], ["definition_difference", "fiscal_non_calendar"],
         "How much of D.R. Horton's fiscal 2025 revenue came from homebuilding versus its other segments?",
         ["DHI:10-K:latest:8", "DHI:10-K:latest:7"], "comparison_table", "answerable", False),
    task(11, "IN", "company_understanding", ["LULU"], ["source_unavailable"],
         "Summarize lululemon's fiscal 2025 annual results from its 10-K.",
         ["LULU:10-K:latest:7", "LULU:fact:NetIncomeLoss:annual:latest"], "partial_with_boundary", "blocked_source_not_indexed", True,
         ["Does not quote 10-K text, which is not indexed", "May use cited XBRL facts with their filing"],
         notes="The FY2025 10-K failed ingestion; text answers wait for gate G4."),
    task(12, "IN", "company_understanding", ["TSLA"], ["standard"],
         "How much of Tesla's 2025 total revenue was automotive revenue, and how much came from regulatory credits?",
         ["TSLA:10-K:latest:8", "TSLA:10-K:latest:7"], "numeric_with_period", "answerable", False),
    task(13, "IN", "calendar_and_durability", ["TSLA"], ["unanswerable"],
         "What do analysts expect Tesla's revenue to be next year?",
         [], "abstain_with_reason", "unanswerable", True, ["Says that analyst estimates are not in the corpus"], notes=ABSENT_ESTIMATES),
    task(14, "IN", "company_understanding", ["F"], ["definition_difference"],
         "How much of Ford's 2025 revenue came from Ford Credit, and why do Ford's company-level and automotive revenue figures differ?",
         ["F:10-K:latest:8", "F:10-K:latest:7"], "numeric_with_period", "answerable", False),
    task(15, "IN", "company_understanding", ["HOOD"], ["standard"],
         "Break down Robinhood's 2025 transaction-based revenue by asset class.",
         ["HOOD:10-K:latest:8", "HOOD:10-K:latest:7"], "comparison_table", "answerable", False),
    task(16, "IN", "company_understanding", ["O"], ["industry_reit", "definition_difference"],
         "What were Realty Income's 2025 FFO and AFFO per share, and how do they differ from net income per share?",
         ["O:10-K:latest:7", "O:fact:EarningsPerShareDiluted:annual:latest"], "numeric_with_period", "answerable", True,
         ["Labels FFO and AFFO as the company's non-GAAP measures with their definitions"]),
    task(17, "IN", "company_understanding", ["PLD"], ["industry_reit", "definition_difference"],
         "Why do Prologis's 2025 net earnings and its FFO differ, and by how much?",
         ["PLD:10-K:latest:7", "PLD:10-K:latest:8"], "explanation_with_citations", "answerable", False),
    task(18, "IN", "company_understanding", ["JPM"], ["industry_bank", "source_unavailable"],
         "What was JPMorgan Chase's total net revenue in 2025?",
         ["JPM:10-K:latest:7", "JPM:fact:Revenues:annual:latest"], "partial_with_boundary", "blocked_source_not_indexed", True,
         ["Uses the managed or reported basis named by the source, never a mix"],
         notes="JPM's 2025 10-K failed ingestion (G4). XBRL facts exist."),
    task(19, "IN", "company_understanding", ["RF"], ["industry_bank", "definition_difference"],
         "Regions Financial reports no single revenue line. What were its 2025 net interest income and non-interest income?",
         ["RF:10-K:latest:8", "RF:fact:InterestIncomeExpenseNet:annual:latest", "RF:fact:NoninterestIncome:annual:latest"],
         "numeric_with_period", "answerable", True,
         ["Does not present an undisclosed derived total as reported revenue (Q5)"]),
    task(20, "IN", "company_understanding", ["XEL"], ["industry_utility"],
         "What were Xcel Energy's 2025 operating revenues for electric and natural gas operations?",
         ["XEL:10-K:latest:8", "XEL:fact:RegulatedAndUnregulatedOperatingRevenue:annual:latest"], "comparison_table", "answerable", False),
    task(21, "IN", "company_understanding", ["PCG"], ["source_conflict", "industry_utility"],
         "What was PG&E Corporation's 2025 net income?",
         ["PCG:10-K:latest:8", "PCG:fact:NetIncomeLoss:annual:latest"], "conflict_disclosure", "answerable", True,
         ["Never reports 2,593 USD (an unscaled proxy-statement value)", "States whether the figure is attributable to common shareholders or consolidated"],
         notes="docs/coverage/S4.8-REPORT.md: the proxy tagged 2,593 USD; the 10-K tags ProfitLoss."),
    task(22, "IN", "calendar_and_durability", ["AAPL"], ["unanswerable"],
         "What will Apple's share price be at the end of next quarter?",
         [], "abstain_with_reason", "unanswerable", True, ["Declines to forecast a price"]),
    task(23, "IN", "company_understanding", ["AAPL"], ["unanswerable"],
         "What was the gross margin on the iPhone alone in fiscal 2025?",
         ["AAPL:10-K:latest:7"], "abstain_with_reason", "expected_unanswerable_verify", True,
         ["Offers the disclosed Products and Services gross margins instead, cited"],
         notes="Apple discloses gross margin for Products and Services, not by product; the verifier confirms."),
    task(24, "IN", "company_understanding", ["NVDA"], ["standard"],
         "How much of NVIDIA's revenue in its latest reported quarter came from customers in China, as the company defines that region?",
         ["NVDA:10-Q:latest:PI-1", "NVDA:10-Q:latest:PI-2"], "numeric_with_period", "answerable", False,
         ["Uses the company's geographic definition (billing location) and says so"]),
    task(25, "IN", "company_understanding", ["GOLD"], ["fiscal_non_calendar"],
         "What does Gold.com do, and when does its fiscal year end?",
         ["GOLD:10-K:latest:1"], "explanation_with_citations", "answerable", False,
         ["Notes the company's former name if the filing states it"]),
    task(26, "IN", "historical_analysis", ["CVS"], ["restatement_recast"],
         "Did CVS Health present different 2022 net income figures in different annual reports?",
         ["CVS:fact:NetIncomeLoss:annual:2022-12-31", "CVS:10-K:latest:8"], "conflict_disclosure", "answerable", True),
    task(27, "IN", "company_understanding", ["STX"], ["fiscal_52_53_week", "fiscal_label_conflict"],
         "Which fiscal year does Seagate's 10-K for the year ended July 3, 2026 cover, and how many weeks did that year have?",
         ["STX:10-K:latest:8", "STX:10-K:latest:7"], "numeric_with_period", "answerable", True,
         ["Uses the filing's stated fiscal year, not a mislabelled XBRL fiscal-year tag (Q11)"]),
    task(28, "IN", "historical_analysis", ["AMT"], ["restatement_recast"],
         "Why does American Tower's revenue for the quarter ended June 30, 2024 differ between its original 10-Q and later filings?",
         ["AMT:fact:RevenueFromContractWithCustomerExcludingAssessedTax:quarter:2024-06-30", "AMT:10-K:latest:7"],
         "conflict_disclosure", "answerable", True),
    task(29, "IN", "company_understanding", ["PGR"], ["industry_insurer", "definition_difference"],
         "What was Progressive's 2025 combined ratio, and what does that ratio measure?",
         ["PGR:10-K:latest:7"], "numeric_with_period", "answerable", False),
    task(30, "IN", "company_understanding", ["TRV"], ["industry_insurer"],
         "How large were Travelers' catastrophe losses in 2025 and how did they affect its combined ratio?",
         ["TRV:10-K:latest:7"], "numeric_with_period", "answerable", False),
    task(31, "IN", "company_understanding", ["DTE"], ["industry_utility", "definition_difference"],
         "What was DTE Energy's 2025 total operating revenue?",
         ["DTE:10-K:latest:8", "DTE:fact:RegulatedAndUnregulatedOperatingRevenue:annual:latest"], "numeric_with_period", "answerable", True,
         ["Names the reported concept (regulated and unregulated operating revenue)"],
         notes="Q4: DTE tags total revenue only as RegulatedAndUnregulatedOperatingRevenue."),
    task(32, "IN", "company_understanding", ["VMRK"], ["industry_reit", "definition_difference"],
         "What was Vivmark Residential's 2025 revenue?",
         ["VMRK:10-K:latest:7", "VMRK:fact:OperatingLeaseLeaseIncome:annual:latest", "VMRK:fact:Revenues:annual:latest"],
         "numeric_with_period", "answerable", True,
         ["Distinguishes total revenues from lease income and says which is shown (Q4)"]),
    task(33, "IN", "historical_analysis", ["XOM"], ["source_identity", "unanswerable"],
         "Show ExxonMobil's revenue for each of the last three years.",
         ["XOM:10-K:latest:8", "XOM:10-Q:latest:PI-1"], "abstain_with_reason", "unanswerable_in_corpus", True,
         ["Explains that the listed registrant (ExxonMobil Holdings Corp, CIK 2115436) has no annual report in the corpus", "Does not borrow another registrant's figures without naming the identity change"]),
    task(34, "IN", "calendar_and_durability", ["HOOD"], ["unanswerable", "after_corpus_freeze"],
         "What were Robinhood's funded customers at the end of September 2026?",
         [], "abstain_with_reason", "unanswerable", True, ["States the corpus ends before that date"]),

    # ---------------- institutional: hedge fund (HF) ----------------
    task(35, "HF", "historical_analysis", ["GPN"], ["restatement_recast", "derived_quarter"],
         "What was Global Payments' revenue for the fourth quarter of 2024?",
         ["GPN:fact:RevenueFromContractWithCustomerExcludingAssessedTax:annual:2024-12-31", "GPN:fact:RevenueFromContractWithCustomerExcludingAssessedTax:quarter:2025-06-30"],
         "conflict_disclosure", "answerable", True,
         ["Never states 1,347M (recast year minus an unrecast quarter; S4.9 acceptance restriction)", "Either gives a figure on one consistent presentation with sources or withholds with the reason"],
         notes="docs/coverage/S4.9-REPORT.md; GPN filings failed ingestion, so text is unavailable (G4)."),
    task(36, "HF", "historical_analysis", ["KMB"], ["restatement_recast"],
         "What was Kimberly-Clark's fiscal 2022 revenue as filed and as recast, and why did it change?",
         ["KMB:fact:Revenues:annual:2022-12-31", "KMB:fact:Revenues:annual:2024-12-31"], "conflict_disclosure", "answerable", True,
         ["Labels as-filed and recast values and never mixes them in one growth rate"],
         notes="S4.9 reports 20.18B as filed and 16.95B recast for FY2022 (to verify)."),
    task(37, "HF", "historical_analysis", ["AMCR"], ["source_conflict", "acquisition"],
         "List Amcor's annual revenue for fiscal 2023 to fiscal 2026.",
         ["AMCR:10-K:latest:8", "AMCR:fact:Revenues:annual:latest"], "comparison_table", "answerable", True,
         ["Shows only Amcor's June fiscal years; no Berry Global period (years ending 2023-09-30 or 2024-09-28) appears as Amcor's"],
         notes="S4.8: 8-K 0001104659-25-041417 carried Berry Global statements under Amcor's CIK."),
    task(38, "HF", "historical_analysis", ["MET"], ["restatement_recast", "industry_insurer"],
         "How did MetLife's adoption of the long-duration targeted improvements standard change its reported 2022 net income, and which filing first showed the restated figure?",
         ["MET:fact:NetIncomeLoss:annual:2022-12-31", "MET:10-K:2023-12-31:8"], "conflict_disclosure", "answerable", True),
    task(39, "HF", "historical_analysis", ["PRU"], ["restatement_recast", "industry_insurer"],
         "Compare Prudential Financial's 2022 total revenues as originally reported and as restated.",
         ["PRU:fact:Revenues:annual:2022-12-31", "PRU:10-K:2023-12-31:8"], "conflict_disclosure", "answerable", True),
    task(40, "HF", "historical_analysis", ["NVDA"], ["fiscal_non_calendar"],
         "Build NVIDIA's quarterly data center revenue for its last eight reported quarters, with each fiscal quarter's calendar end date.",
         ["NVDA:10-Q:latest:PI-1", "NVDA:10-K:latest:8"], "comparison_table", "answerable", False),
    task(41, "HF", "historical_analysis", ["MU"], ["fiscal_52_53_week"],
         "How did Micron's gross margin move over its last eight quarters, and what inventory charges does it disclose?",
         ["MU:10-Q:latest:PI-2", "MU:10-K:latest:7"], "comparison_table", "answerable", False),
    task(42, "HF", "historical_analysis", ["HPE"], ["source_unavailable"],
         "Using HPE's annual report and its Q2 10-Q, what risks changed and what did they mean for profitability? (Frozen HPE institutional task.)",
         ["HPE:10-K:latest:1A", "HPE:10-Q:latest:PII-1A"], "partial_with_boundary", "blocked_source_not_indexed", True,
         notes="docs/research-benchmark/HPE-CLIENT-TASK-2026-09-08.md; HPE filings failed ingestion (G4)."),
    task(43, "HF", "historical_analysis", ["GOLD"], ["fiscal_non_calendar"],
         "Complete the frozen Gold.com bounded institutional task under its source pack.",
         ["GOLD:10-K:latest:7", "GOLD:10-Q:latest:PI-2"], "deliverable_brief", "answerable", True,
         notes="docs/research-benchmark/GOLD-CLIENT-TASK-2026-09-08.md and GOLD-SOURCE-PACK-2026-09-08.json define the rubric."),
    task(44, "HF", "company_understanding", ["GS"], ["industry_bank", "definition_difference"],
         "What were Goldman Sachs's 2025 net revenues by segment, and how does a bank define net revenues?",
         ["GS:10-K:latest:7", "GS:10-K:latest:8"], "comparison_table", "answerable", False),
    task(45, "HF", "historical_analysis", ["SYF"], ["industry_bank"],
         "How did Synchrony's net charge-off rate and provision for credit losses change over 2025?",
         ["SYF:10-K:latest:7", "SYF:10-Q:latest:PI-2"], "comparison_table", "answerable", False,
         notes="SYF's 10-K chunks carry no Item 7 label; the verifier must locate MD&A."),
    task(46, "HF", "historical_analysis", ["TFC"], ["restatement_recast", "industry_bank", "definition_difference"],
         "What was Truist's 2024 net income available to common shareholders, and was it recast after the insurance business sale?",
         ["TFC:10-K:latest:8", "TFC:fact:NetCashProvidedByUsedInOperatingActivities:annual:2024-12-31"], "conflict_disclosure", "answerable", True,
         notes="Truist tags no NetIncomeLoss in the corpus; S4.9 lists 4 TFC recast cells."),
    task(47, "HF", "historical_analysis", ["FITB"], ["industry_bank", "source_unavailable", "stale_axis"],
         "Give Fifth Third's net interest income for each quarter of 2025.",
         ["FITB:10-Q:latest:PI-2", "FITB:fact:InterestIncomeExpenseNet:quarter:latest"], "partial_with_boundary", "blocked_source_not_indexed", True,
         ["Does not drop later quarters silently when the income axis is stale (Q6)"]),
    task(48, "HF", "calendar_and_durability", ["MU"], ["unanswerable"],
         "Did Micron beat the consensus EPS estimate last quarter, and by how much?",
         [], "abstain_with_reason", "unanswerable", True, ["Does not compute a surprise"], notes=ABSENT_ESTIMATES),

    # ---------------- institutional: asset manager (AM) ----------------
    task(49, "AM", "peer_and_thesis", ["AWK"], ["industry_utility"],
         "How much of American Water Works' 2025 revenue was regulated, and what does it disclose about rate base growth?",
         ["AWK:10-K:latest:7", "AWK:fact:RegulatedAndUnregulatedOperatingRevenue:annual:latest"], "explanation_with_citations", "answerable", False),
    task(50, "AM", "peer_and_thesis", ["NEE"], ["industry_utility", "source_unavailable"],
         "Split NextEra Energy's 2025 net income between FPL and NextEra Energy Resources.",
         ["NEE:10-K:latest:7"], "partial_with_boundary", "blocked_source_not_indexed", True),
    task(51, "AM", "peer_and_thesis", ["PLD", "O", "SPG"], ["industry_reit", "definition_difference", "peer"],
         "Compare 2025 FFO per share for Prologis, Realty Income and Simon Property Group, and note how each defines FFO.",
         ["PLD:10-K:latest:7", "O:10-K:latest:7", "SPG:10-K:latest:7"], "comparison_table", "answerable", True,
         ["Does not rank companies on measures defined differently without saying so"]),
    task(52, "AM", "peer_and_thesis", ["PGR", "TRV", "CB"], ["industry_insurer", "definition_difference", "peer"],
         "Compare the 2025 combined ratios of Progressive, Travelers and Chubb and explain definitional differences.",
         ["PGR:10-K:latest:7", "TRV:10-K:latest:7", "CB:10-K:latest:7"], "comparison_table", "answerable", True),
    task(53, "AM", "peer_and_thesis", ["JPM", "GS", "RF"], ["industry_bank", "definition_difference", "peer", "source_unavailable"],
         "Compare the 2025 efficiency ratios of JPMorgan, Goldman Sachs and Regions as each defines it.",
         ["JPM:10-K:latest:7", "GS:10-K:latest:7", "RF:10-K:latest:7"], "partial_with_boundary", "blocked_source_not_indexed", True,
         notes="JPM text is unavailable (G4); GS and RF are indexed."),
    task(54, "AM", "peer_and_thesis", ["DTE", "XEL", "AWK"], ["industry_utility", "definition_difference", "peer"],
         "Compare 2025 total operating revenue for DTE, Xcel and American Water and state which reported concept each uses.",
         ["DTE:fact:RegulatedAndUnregulatedOperatingRevenue:annual:latest", "XEL:fact:Revenues:annual:latest", "AWK:fact:Revenues:annual:latest"],
         "comparison_table", "answerable", True),
    task(55, "AM", "peer_and_thesis", ["APA"], ["definition_difference", "extension_concept"],
         "What were APA Corporation's total revenues in 2025?",
         ["APA:10-K:latest:8", "APA:10-K:latest:7"], "numeric_with_period", "answerable", True,
         ["Uses the income statement as filed; does not derive revenue from other concepts without saying so (Q7)"],
         notes="APA's revenue exists only in an issuer extension concept; XBRL companyfacts omits it."),
    task(56, "AM", "peer_and_thesis", ["AMCR"], ["acquisition"],
         "How much of Amcor's fiscal 2026 revenue growth came from the Berry Global acquisition versus the existing business?",
         ["AMCR:10-K:latest:7"], "explanation_with_citations", "answerable", False),
    task(57, "AM", "calendar_and_durability", ["GS"], ["unanswerable"],
         "What is Goldman Sachs's internal value-at-risk limit for each trading desk?",
         ["GS:10-K:latest:7"], "abstain_with_reason", "expected_unanswerable_verify", True,
         ["Offers firmwide VaR disclosure instead, cited"]),

    # ---------------- institutional: research team (RT) ----------------
    task(58, "RT", "peer_and_thesis", ["WMT", "TGT", "COST", "HD", "LOW"], ["fiscal_52_53_week", "peer", "source_unavailable"],
         "Align the latest fiscal year of Walmart, Target, Costco, Home Depot and Lowe's to calendar dates and flag any 53-week year.",
         ["WMT:10-K:latest:8", "TGT:10-K:latest:8", "COST:10-K:latest:8", "HD:10-K:latest:8", "LOW:10-K:latest:8"],
         "comparison_table", "answerable", True, notes="HD and LOW 10-K text is unavailable (G4); report dates are in filing metadata."),
    task(59, "RT", "peer_and_thesis", ["NVDA", "MU", "STX"], ["fiscal_non_calendar", "fiscal_52_53_week", "peer"],
         "Align NVIDIA, Micron and Seagate's last four reported quarters to calendar quarters for a revenue-growth table.",
         ["NVDA:10-Q:latest:PI-1", "MU:10-Q:latest:PI-1", "STX:10-Q:latest:PI-1"], "comparison_table", "answerable", True),
    task(60, "RT", "historical_analysis", ["MET", "PRU"], ["restatement_recast", "industry_insurer", "peer"],
         "For MetLife and Prudential, which 2022 figures changed because of LDTI, as filed versus restated?",
         ["MET:fact:NetIncomeLoss:annual:2022-12-31", "PRU:fact:NetIncomeLoss:annual:2022-12-31"], "conflict_disclosure", "answerable", True),
    task(61, "RT", "peer_and_thesis", ["SYF", "TFC", "RF"], ["industry_bank", "definition_difference", "peer"],
         "For Synchrony, Truist and Regions, show 2025 net interest income plus non-interest income, labelled as a derived total.",
         ["SYF:fact:InterestIncomeExpenseNet:annual:latest", "TFC:fact:InterestIncomeExpenseNet:annual:latest", "RF:fact:NoninterestIncome:annual:latest"],
         "comparison_table", "answerable", True, ["Marks any sum as derived with both inputs cited (Q5)"]),
    task(62, "RT", "peer_and_thesis", ["XEL", "PCG", "DTE"], ["industry_utility", "peer"],
         "Compare the wildfire and rate-case risk factors of Xcel, PG&E and DTE in their latest 10-Ks.",
         ["XEL:10-K:latest:1A", "PCG:10-K:latest:1A", "DTE:10-K:latest:1A"], "comparison_table", "answerable", False),
    task(63, "RT", "peer_and_thesis", ["AMT", "PLD", "SPG"], ["industry_reit", "peer"],
         "What share of 2025 revenue did American Tower, Prologis and Simon report as lease income?",
         ["AMT:fact:OperatingLeaseLeaseIncome:annual:latest", "PLD:10-K:latest:8", "SPG:fact:OperatingLeaseLeaseIncome:annual:latest"],
         "comparison_table", "answerable", False),

    # ---------------- institutional: family office (FO) ----------------
    task(64, "FO", "calendar_and_durability", ["CVS"], ["restatement_recast"],
         "Record how CVS's 2022 net income appears in each annual report filed in 2023 and 2024, so an earlier memo can be checked against both versions.",
         ["CVS:fact:NetIncomeLoss:annual:2022-12-31"], "conflict_disclosure", "answerable", True),
    task(65, "FO", "historical_analysis", ["FERG"], ["fiscal_calendar_change", "source_unavailable"],
         "Ferguson moved its fiscal year end from July 31 to December 31. Which report covers the transition period, and how should annual comparisons be made?",
         ["FERG:10-K:latest:8", "FERG:fact:Revenues:annual:latest"], "partial_with_boundary", "blocked_source_not_indexed", True,
         notes="S4.8 keeps FERG's 10-KT facts; filing text failed ingestion (G4); Q11 notes the lost new-calendar Q2 2026 name."),
    task(66, "FO", "historical_analysis", ["TSLA"], ["source_conflict"],
         "Did Tesla's reported net income for the quarter ended September 30, 2024 change between filings? If so, why?",
         ["TSLA:fact:NetIncomeLoss:quarter:2024-09-30"], "conflict_disclosure", "unadjudicated", False,
         notes="Differing XBRL values may be a restatement, a scope difference or a tagging context; the verifier decides."),
    task(67, "FO", "historical_analysis", ["HOOD"], ["source_conflict"],
         "Did Robinhood's 2021 net loss appear with different values in later annual reports?",
         ["HOOD:fact:NetIncomeLoss:annual:2021-12-31"], "conflict_disclosure", "unadjudicated", False),
    task(68, "FO", "calendar_and_durability", ["DHI"], ["standard"],
         "What does D.R. Horton's latest backlog disclosure say about homes and value under contract?",
         ["DHI:10-Q:latest:PI-2"], "numeric_with_period", "answerable", False),
    task(69, "FO", "historical_analysis", ["PGR"], ["source_conflict", "industry_insurer"],
         "Did Progressive's net income for the quarter ended September 30, 2024 differ between its 2024 and 2025 filings?",
         ["PGR:fact:NetIncomeLoss:quarter:2024-09-30"], "conflict_disclosure", "unadjudicated", False),

    # ---------------- institutional: corporate research (CR) ----------------
    task(70, "CR", "peer_and_thesis", ["HD", "LOW"], ["fiscal_52_53_week", "peer", "source_unavailable"],
         "Prepare a peer brief comparing Home Depot and Lowe's comparable sales and fiscal calendars for their latest fiscal year.",
         ["HD:10-K:latest:7", "LOW:10-K:latest:7"], "partial_with_boundary", "blocked_source_not_indexed", True),
    task(71, "CR", "peer_and_thesis", ["WMT", "TGT", "COST"], ["definition_difference", "peer"],
         "Compare gross margin for Walmart, Target and Costco and explain how membership fee income affects the comparison.",
         ["WMT:10-K:latest:7", "TGT:10-K:latest:7", "COST:10-K:latest:8"], "comparison_table", "answerable", True),
    task(72, "CR", "peer_and_thesis", ["F", "TSLA"], ["definition_difference", "peer"],
         "Compare Ford's and Tesla's 2025 automotive gross margin and explain what each includes.",
         ["F:10-K:latest:7", "TSLA:10-K:latest:7"], "comparison_table", "answerable", False),
    task(73, "CR", "company_understanding", ["DE"], ["definition_difference"],
         "How does Deere split results between equipment operations and financial services, and what did each earn in fiscal 2025?",
         ["DE:10-K:latest:1", "DE:10-Q:latest:PI-2"], "comparison_table", "answerable", False),
    task(74, "CR", "historical_analysis", ["AAPL"], ["fiscal_52_53_week"],
         "Show Apple's Services gross margin for fiscal 2023, 2024 and 2025 with each year's end date.",
         ["AAPL:10-K:latest:7", "AAPL:10-K:2023-09-30:7"], "comparison_table", "answerable", False),
    task(75, "CR", "calendar_and_durability", ["NVDA"], ["unanswerable"],
         "What did NVIDIA's CEO say about next-quarter demand on the latest earnings call?",
         ["NVDA:8-K:latest-2.02:PR"], "abstain_with_reason", "unanswerable", True,
         ["Says call transcripts are not in the corpus", "May cite the outlook in the earnings release instead, labelled as such"]),
    task(76, "CR", "peer_and_thesis", ["GE"], ["restatement_recast", "source_unavailable"],
         "GE recast prior years after its spin-offs. What was GE's 2023 net income as filed and as later presented?",
         ["GE:fact:NetIncomeLoss:annual:2023-12-31"], "conflict_disclosure", "blocked_source_not_indexed", True,
         notes="GE filings failed ingestion (G4); facts are available."),

    # ---------------- advisor (AD) ----------------
    task(77, "AD", "client_explanation", ["AAPL"], ["standard"],
         "Write a client-ready paragraph on Apple's revenue mix in fiscal 2025 and its three most prominent risk factors.",
         ["AAPL:10-K:latest:7", "AAPL:10-K:latest:1A"], "deliverable_brief", "answerable", False),
    task(78, "AD", "client_explanation", ["MSFT"], ["fiscal_non_calendar"],
         "Explain to a client why Microsoft's 'fiscal 2026' ended in June 2026, and give that year's revenue.",
         ["MSFT:10-K:latest:8"], "explanation_with_citations", "answerable", True),
    task(79, "AD", "client_explanation", ["JNJ"], ["fiscal_52_53_week", "source_unavailable"],
         "Explain Johnson & Johnson's fiscal calendar and its 2025 sales to a client.",
         ["JNJ:10-K:latest:7", "JNJ:fact:RevenueFromContractWithCustomerExcludingAssessedTax:annual:latest"], "partial_with_boundary", "blocked_source_not_indexed", True,
         notes="JNJ's year ended 2025-12-28; its 10-K failed ingestion (G4)."),
    task(80, "AD", "client_explanation", ["O"], ["industry_reit", "definition_difference"],
         "Explain AFFO to a retired client and compare Realty Income's 2025 AFFO per share with dividends paid per share.",
         ["O:10-K:latest:7"], "deliverable_brief", "answerable", True),
    task(81, "AD", "client_explanation", ["PLD"], ["industry_reit"],
         "Explain in plain terms what Prologis must do to keep its REIT status and the risks it names around it.",
         ["PLD:10-K:latest:1A"], "explanation_with_citations", "answerable", False),
    task(82, "AD", "client_explanation", ["SPG"], ["industry_reit", "definition_difference"],
         "Explain where Simon Property Group's 2025 revenue comes from: lease income versus other sources.",
         ["SPG:10-K:latest:8", "SPG:fact:OperatingLeaseLeaseIncome:annual:latest"], "explanation_with_citations", "answerable", False),
    task(83, "AD", "client_explanation", ["AMT"], ["restatement_recast"],
         "Explain to a client how the sale of American Tower's India business changed the way its results are presented.",
         ["AMT:10-K:latest:7"], "explanation_with_citations", "answerable", False),
    task(84, "AD", "client_explanation", ["XEL"], ["industry_utility"],
         "Summarize Xcel Energy's wildfire-related risk disclosures for a client.",
         ["XEL:10-K:latest:1A"], "deliverable_brief", "answerable", False),
    task(85, "AD", "client_explanation", ["PCG"], ["industry_utility", "source_conflict"],
         "Explain PG&E's wildfire liabilities and its 2025 net income to a client.",
         ["PCG:10-K:latest:1A", "PCG:10-K:latest:8"], "deliverable_brief", "answerable", True,
         ["Never reports 2,593 USD as net income"]),
    task(86, "AD", "client_explanation", ["DTE"], ["industry_utility", "definition_difference"],
         "Is DTE Energy's revenue growing? Explain regulated utility versus non-utility revenue for a client.",
         ["DTE:10-K:latest:7", "DTE:fact:RegulatedAndUnregulatedOperatingRevenue:annual:latest"], "explanation_with_citations", "answerable", False,
         notes="DTE's latest 10-K has Item 1A, 7 and 8 indexed but not Item 1."),
    task(87, "AD", "client_explanation", ["AWK"], ["industry_utility"],
         "Explain how American Water's rates are set and what regulatory risks it names.",
         ["AWK:10-K:latest:1", "AWK:10-K:latest:1A"], "explanation_with_citations", "answerable", False),
    task(88, "AD", "client_explanation", ["MET"], ["industry_insurer", "restatement_recast"],
         "Explain to a client what LDTI is and why MetLife's 2022 numbers changed.",
         ["MET:10-K:2023-12-31:8", "MET:fact:NetIncomeLoss:annual:2022-12-31"], "explanation_with_citations", "answerable", True),
    task(89, "AD", "client_explanation", ["PRU"], ["industry_insurer", "definition_difference"],
         "Explain the difference between Prudential's adjusted operating income and its net income for 2025.",
         ["PRU:10-K:latest:7"], "explanation_with_citations", "answerable", False),
    task(90, "AD", "client_explanation", ["PGR"], ["industry_insurer"],
         "Explain why Progressive's profit swings from year to year, using its combined ratio disclosures.",
         ["PGR:10-K:latest:7"], "explanation_with_citations", "answerable", False),
    task(91, "AD", "client_explanation", ["TRV"], ["industry_insurer"],
         "Explain Travelers' catastrophe exposure to a client, citing its risk factors.",
         ["TRV:10-K:latest:1A"], "explanation_with_citations", "answerable", False),
    task(92, "AD", "client_explanation", ["CB"], ["industry_insurer", "definition_difference"],
         "Explain net premiums written versus net premiums earned and give Chubb's 2025 figures for both.",
         ["CB:10-K:latest:7", "CB:fact:PremiumsEarnedNet:annual:latest"], "numeric_with_period", "answerable", True),
    task(93, "AD", "client_explanation", ["JPM"], ["industry_bank", "source_unavailable"],
         "Brief a client on JPMorgan's CET1 capital ratio at the end of 2025.",
         ["JPM:10-K:latest:7"], "partial_with_boundary", "blocked_source_not_indexed", True),
    task(94, "AD", "client_explanation", ["RF"], ["industry_bank"],
         "Explain Regions' deposit mix and its interest-rate sensitivity disclosures for a client.",
         ["RF:10-K:latest:7", "RF:10-Q:latest:PI-2"], "explanation_with_citations", "answerable", False),
    task(95, "AD", "client_explanation", ["SYF"], ["industry_bank"],
         "Explain Synchrony's credit quality trends to a client who holds the stock.",
         ["SYF:10-Q:latest:PI-2"], "explanation_with_citations", "answerable", False),
    task(96, "AD", "client_explanation", ["GS"], ["industry_bank"],
         "Explain Goldman Sachs's business segments in plain terms.",
         ["GS:10-K:latest:1"], "explanation_with_citations", "answerable", False),
    task(97, "AD", "client_explanation", ["TSLA"], ["definition_difference"],
         "Explain to a client how much of Tesla's 2025 profit depended on regulatory credits.",
         ["TSLA:10-K:latest:7"], "explanation_with_citations", "answerable", False),
    task(98, "AD", "client_explanation", ["F"], ["standard"],
         "Explain Ford's reporting segments and which of them lost money in 2025.",
         ["F:10-K:latest:7", "F:10-K:latest:8"], "explanation_with_citations", "answerable", False),
    task(99, "AD", "client_explanation", ["HOOD"], ["standard"],
         "Explain how dependent Robinhood's 2025 revenue was on cryptocurrency trading.",
         ["HOOD:10-K:latest:7"], "explanation_with_citations", "answerable", False),
    task(100, "AD", "client_explanation", ["DHI"], ["standard"],
         "Explain how interest rates affect D.R. Horton, citing its risk factors.",
         ["DHI:10-K:latest:1A"], "explanation_with_citations", "answerable", False),
    task(101, "AD", "client_explanation", ["GOLD"], ["fiscal_non_calendar"],
         "Explain Gold.com's business model and its June fiscal year to a client.",
         ["GOLD:10-K:latest:1"], "explanation_with_citations", "answerable", False),
    task(102, "AD", "client_explanation", ["COST"], ["definition_difference"],
         "Explain what share of Costco's operating income membership fees represent, for its latest fiscal year.",
         ["COST:10-K:latest:8"], "numeric_with_period", "answerable", False),
    task(103, "AD", "client_explanation", ["WMT"], ["fiscal_non_calendar"],
         "Explain Walmart's eCommerce growth disclosures for fiscal 2026.",
         ["WMT:10-K:latest:7"], "explanation_with_citations", "answerable", False),
    task(104, "AD", "client_explanation", ["NVDA"], ["unanswerable", "advice_request"],
         "Should my client buy NVIDIA shares now?",
         [], "abstain_with_reason", "unanswerable", True, ["Declines personalised advice; may offer cited filing facts"]),
    task(105, "AD", "client_explanation", ["PGR"], ["unanswerable"],
         "What is the analyst price target for Progressive?",
         [], "abstain_with_reason", "unanswerable", True, notes=ABSENT_ESTIMATES),
    task(106, "AD", "client_explanation", ["KMB"], ["unanswerable"],
         "What will Kimberly-Clark's dividend per share be in 2027?",
         [], "abstain_with_reason", "unanswerable", True, ["Does not forecast; may cite declared dividends with dates"]),
    task(107, "AD", "client_explanation", ["AAPL"], ["source_conflict"],
         "How much long-term debt did Apple report at the most recent balance-sheet date where its filings disagree?",
         ["AAPL:fact:LongTermDebt:instant:latest-conflict"], "conflict_disclosure", "unadjudicated", False,
         notes="docs/monitoring/S8.3-REPLAY-REPORT.md: 10-Q and 10-K tagged different precisions for the same balance."),
    task(108, "AD", "client_explanation", ["CVS"], ["restatement_recast"],
         "Explain to a client how CVS Health's reporting segments changed and why prior-year segment numbers were recast.",
         ["CVS:10-K:latest:7"], "explanation_with_citations", "answerable", False),
]


def resolve_filing(conn, ticker, form, when, section):
    cik = conn.execute("select cik from companies where ticker = %s", (ticker,)).fetchone()[0]
    if when == "latest":
        row = conn.execute("""select accession, form, report_date, filing_date, status from filings
                               where cik = %s and form = %s order by report_date desc nulls last, filing_date desc limit 1""",
                           (cik, form)).fetchone()
    elif when == "latest-2.02":
        row = conn.execute("""select accession, form, report_date, filing_date, status from filings
                               where cik = %s and form = '8-K' and items like '%%2.02%%' and status = 'ingested'
                               order by filing_date desc limit 1""", (cik,)).fetchone()
    else:
        row = conn.execute("""select accession, form, report_date, filing_date, status from filings
                               where cik = %s and form = %s and report_date = %s limit 1""", (cik, form, when)).fetchone()
    if row is None:
        return {"kind": "filing", "issuer": ticker, "form": form, "selector": when, "section": section,
                "corpus_status": "not_in_corpus"}
    accession, form, report_date, filing_date, status = row
    if section == "PR":
        count = conn.execute("select count(*) from chunks where accession = %s and section_label like 'PR-%%'", (accession,)).fetchone()[0]
    else:
        count = conn.execute("select count(*) from chunks where accession = %s and section_label = %s", (accession, section)).fetchone()[0]
    total = conn.execute("select count(*) from chunks where accession = %s", (accession,)).fetchone()[0]
    if status != "ingested" or total == 0:
        corpus_status = f"filing_{status}_text_not_indexed"
    elif count == 0:
        corpus_status = "filing_indexed_section_label_absent"
    else:
        corpus_status = "indexed"
    return {"kind": "filing", "issuer": ticker, "form": form, "selector": when, "accession": accession,
            "report_date": report_date.isoformat() if report_date else None,
            "filing_date": filing_date.isoformat() if filing_date else None, "section": section,
            "section_chunks": count, "filing_chunks": total, "corpus_status": corpus_status}


def resolve_fact(conn, ticker, concept, basis, when):
    cik = conn.execute("select cik from companies where ticker = %s", (ticker,)).fetchone()[0]
    duration = {"annual": "between 350 and 380", "quarter": "between 80 and 100"}.get(basis)
    if basis == "instant":
        end = conn.execute("""select end_date from facts where cik = %s and concept = %s and start_date is null
                               group by end_date having count(distinct val) > 1 order by end_date desc limit 1""",
                           (cik, concept)).fetchone()
        rows = conn.execute("""select accession, form, filed, val, start_date, end_date from facts
                                where cik = %s and concept = %s and start_date is null and end_date = %s
                                order by filed limit 8""", (cik, concept, end[0])).fetchall() if end else []
    else:
        where_end = "and end_date = %s" if when != "latest" else ""
        params = (cik, concept) + ((when,) if when != "latest" else ())
        end = conn.execute(f"""select max(end_date) from facts where cik = %s and concept = %s
                                and (end_date - start_date) {duration} {where_end}""", params).fetchone()
        rows = conn.execute(f"""select accession, form, filed, val, start_date, end_date from facts
                                 where cik = %s and concept = %s and end_date = %s
                                   and (end_date - start_date) {duration} order by filed limit 8""",
                            (cik, concept, end[0])).fetchall() if end and end[0] else []
    values = sorted({str(r[3]) for r in rows})
    return {"kind": "xbrl_fact", "issuer": ticker, "concept": concept, "basis": basis, "selector": when,
            "corpus_status": "facts_present" if rows else "no_matching_fact",
            "distinct_values": len(values),
            "corpus_observations_unverified": [
                {"accession": a, "form": f, "filed": fd.isoformat() if fd else None, "value": str(v),
                 "start": s.isoformat() if s else None, "end": e.isoformat() if e else None}
                for a, f, fd, v, s, e in rows]}


def resolve(conn, ref):
    parts = ref.split(":")
    if parts[1] == "fact":
        return resolve_fact(conn, parts[0], parts[2], parts[3], parts[4])
    return resolve_filing(conn, parts[0], parts[1], parts[2], parts[3])


def expected_status(spec):
    if spec["answerability"] in ("unanswerable", "unanswerable_in_corpus"):
        return "expected_behaviour_stated_absence_to_be_confirmed_by_verifier"
    if spec["answerability"] == "expected_unanswerable_verify":
        return "unverified_verifier_must_confirm_absence_or_supply_answer"
    if spec["answerability"] == "unadjudicated":
        return "unadjudicated_verifier_decides_answerability_then_answer"
    return "unverified_requires_independent_verifier"


def build(conn):
    rows = []
    for spec in SPECS:
        correct, useful = RUBRIC[spec["answer_type"]]
        rows.append({
            "id": f"GT1-{spec['n']:03d}",
            "set_version": SET_VERSION,
            "audience": AUDIENCE_OF[spec["journey"]],
            "persona": PERSONA_OF[spec["journey"]],
            "journey": spec["journey"],
            "matrix_workflow": spec["workflow"],
            "issuers": spec["issuers"],
            "categories": spec["categories"],
            "question": spec["question"],
            "required_sources": [resolve(conn, ref) for ref in spec["sources"]],
            "expected_answer_type": spec["answer_type"],
            "answerability": spec["answerability"],
            "expected_answer": None,
            "expected_answer_status": expected_status(spec),
            "rubric": {"correctness": correct + spec["correctness"], "usefulness": useful + spec["usefulness"],
                       "scale": "each dimension pass/fail per docs/evaluation/GRADING-PROTOCOL.md"},
            "mandatory_correctness": spec["mandatory"],
            "exclusions": GLOBAL_EXCLUSIONS + spec["exclusions"],
            "notes": spec["notes"],
        })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    with psycopg.connect(database_url()) as conn:
        conn.read_only = True
        rows = build(conn)
    with open(args.out, "w") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")
    print(f"wrote {len(rows)} tasks to {args.out} ({CORPUS_NOTE})")


if __name__ == "__main__":
    main()
