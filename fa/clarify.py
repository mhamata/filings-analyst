"""Ways to restate a question the corpus could not answer as asked.

A refusal that leaves the reader nowhere to go is where they leave. When
verification withholds an answer or the evidence is not there, the outcome
carries two or three questions the corpus can answer, chosen from what the
question was about (revenue mix, a share of revenue, a segment, a line's
trend, a filing's words) and offered as chips the reader can click. The
questions are written deterministically from the question's own words and
the company's name; no model call and no guess about what was meant.
"""
from __future__ import annotations

import re

from fa import tables

_LINE_WORDS = (
    "revenue", "net sales", "sales", "gross margin", "operating income", "operating margin", "net income",
    "free cash flow", "operating cash flow", "cash flow", "capex", "capital expenditures", "buybacks",
    "dividends", "debt", "cash", "inventory", "receivables", "deferred revenue", "research and development",
    "r&d", "stock-based compensation", "headcount", "employees", "guidance", "risk factors", "segments",
)
_SHARE_RE = re.compile(r"\b(?:percentage|percent|share|%|proportion|portion)\s+of\b", re.IGNORECASE)
_TREND_RE = re.compile(r"\b(?:trend\w*|over time|over the (?:last|past)|history|historical|grow\w*|chang\w*|"
                       r"how (?:has|have|is|are)|been doing|doing|track record|improv\w*|deteriorat\w*)\b", re.IGNORECASE)
_WHY_RE = re.compile(r"\b(?:why|driver|drove|because|reason)\b", re.IGNORECASE)


def _company(name: str | None, ticker: str | None) -> str:
    return (name or ticker or "the company").strip()


def _line_named(question: str) -> str | None:
    lowered = question.casefold()
    for word in sorted(_LINE_WORDS, key=len, reverse=True):
        if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", lowered):
            return word
    return None


def clarifications(question: str, company_name: str | None = None, ticker: str | None = None,
                   period_label: str | None = None) -> list[str]:
    """Two or three questions the corpus answers well, nearest to what was
    asked; the first is the closest reading of the question."""
    company = _company(company_name, ticker)
    period = period_label or "its latest 10-K"
    kind = tables.table_kind(question)
    out: list[str] = []
    if kind == "revenue_mix" or (_SHARE_RE.search(question) and re.search(r"revenue|sales", question, re.IGNORECASE)):
        out += [f"What share of {company}'s total revenue came from each revenue line in {period}?",
                f"Which of {company}'s revenue lines grew fastest over the last two fiscal years?",
                f"How does {company}'s latest 10-K describe the ways it earns revenue?"]
    elif kind == "segments":
        out += [f"Break down {company}'s revenue and operating income by segment in {period}",
                f"Which of {company}'s segments grew fastest, and what does the filing say drove it?"]
    elif kind == "non_gaap":
        out += [f"Reconcile {company}'s adjusted earnings to GAAP net income in its latest earnings release",
                f"What items does {company} exclude from its non-GAAP measures?"]
    else:
        line = _line_named(question)
        if line and _WHY_RE.search(question):
            out += [f"Why did {company}'s {line} change in the most recent quarter compared with a year earlier?",
                    f"What does {company}'s latest filing say drove the change in {line}?"]
        elif line and (_SHARE_RE.search(question) or _TREND_RE.search(question)):
            out += [f"How has {company}'s {line} trended over the last eight quarters?",
                    f"What was {company}'s {line} in the most recent quarter, and how did it compare with a year earlier?"]
        elif line:
            out += [f"What was {company}'s {line} in the most recent quarter?",
                    f"What does {company}'s latest 10-K say about {line}?"]
        else:
            out += [f"Analyze {company}'s income statement",
                    f"What are the main risk factors in {company}'s latest 10-K?"]
    out.append(f"Which filing and period should I read for {company}? For example: in the FY2025 10-K, or in the latest 10-Q")
    seen: list[str] = []
    for item in out:
        if item not in seen:
            seen.append(item)
    return seen[:3]
