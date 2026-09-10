"""Findings: what a statement report should say, ranked, before a model
writes a word.

The analytics engine computes every figure a statement supports, several
hundred per company. Handed all of them, a model transcribes the table:
"X was A in Q3 2026, up from B", sentence after sentence, and never answers
the question. This module sits between the table and the prose. It asks the
analyst's questions of the numbers and returns *findings*: typed
observations, each with a deterministic claim (figures and markers the
verifier can bind), the facts behind it, the history that gives it context,
the words that locate management's own explanation in the retrieved
passages, and a salience score that ranks it.

A *frame* is the set of questions a kind of request is answered by. "How
strong is the balance sheet?" is answered by coverage of the debt, leverage
and why it moved, near-term liquidity, and the cash generation behind all
three; an income-statement report by growth, operating leverage,
profitability, cost structure, and the arithmetic behind earnings per share.
The frame's questions become the report's section headings, so the shape of
the report follows the question, not the shape of the statements.

Everything here is pure: tables and derived facts in, findings out, no
model and no database. The same findings feed the prompt (as the ranked
list the model narrates), the verifier (every figure in a claim is a
marker it already knows), and the benchmark grader (which findings a report
should have covered).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from fa import analytics, earnings
from fa.analytics import _Grid, parse_label, year_ago_label
from fa.statements import STATEMENTS, line_item
from fa.present.report_text import format_multiple

MAX_FINDINGS = 5
# A leftover finding (outside the frame's sections) is worth a closing
# section only when its move is large by the company's own standards.
_NOTABLE_MAGNITUDE = 1.5


@dataclass
class Finding:
    key: str
    family: str
    title: str
    claim: str
    evidence: list[str]
    salience: float
    topics: tuple[str, ...]
    ask: str
    period_label: str
    magnitude: float = 0.5
    history: list[str] = field(default_factory=list)
    # The playbook note the narrator receives: what the indicator measures,
    # how to read it, the benign causes, the thresholds.
    reading: str = ""

    def to_dict(self) -> dict:
        return {
            "key": self.key, "family": self.family, "title": self.title, "claim": self.claim,
            "evidence": list(self.evidence), "salience": round(self.salience, 4),
            "magnitude": round(self.magnitude, 4), "topics": list(self.topics), "ask": self.ask,
            "period_label": self.period_label, "history": list(self.history), "reading": self.reading,
        }


@dataclass(frozen=True)
class Frame:
    key: str
    title: str
    question: str
    sections: tuple[tuple[str, tuple[str, ...]], ...]
    weights: dict[str, float]
    # A change question answers one thing; the risk-factor flags belong to
    # the full report, not to it.
    flags: bool = True
    # The word budget the prompt asks for.
    words: tuple[int, int] = (400, 600)
    # Notes for passage-only sections: what to look for in the CONTEXT.
    passage_notes: dict[str, str] = field(default_factory=dict)

    def headings(self) -> list[str]:
        return [heading for heading, _keys in self.sections]


# --------------------------------------------------------------- frames --

_BALANCE_SECTIONS = (
    # Coverage by cash, by a year of operating cash flow, and by earnings
    # answer one question.
    ("Can it cover its debt?", ("net_position", "debt_coverage", "credit")),
    ("How leveraged is it, and why did that change?", ("leverage",)),
    ("Can it meet near-term obligations?", ("liquidity",)),
    ("Is the business generating the cash behind this?", ("cash_generation", "capital_return")),
)
_INCOME_SECTIONS = (
    ("Is it growing?", ("growth", "seasonality")),
    ("Is growth turning into profit?", ("operating_leverage", "profitability")),
    ("Where does the money go?", ("cost_structure", "bank_efficiency")),
    ("What returns does it earn on its capital?", ("returns",)),
    ("What is behind earnings per share?", ("earnings_quality",)),
)
_CASH_SECTIONS = (
    ("How much cash does the business generate?", ("cash_generation",)),
    ("Where does the cash go?", ("capital_return", "investment")),
    ("Is it reinvesting or returning?", ("capital_allocation",)),
    ("What does that do to the balance sheet?", ("net_position", "leverage", "credit")),
)

FRAMES: dict[str, Frame] = {
    "balance_sheet": Frame(
        "balance_sheet", "Balance sheet strength", "How strong is the balance sheet?",
        _BALANCE_SECTIONS,
        {"solvency": 1.0, "leverage": 0.9, "credit": 0.9, "liquidity": 0.8, "cash": 0.6, "capital_return": 0.5,
         "growth": 0.2, "profitability": 0.2, "cost": 0.1, "quality": 0.1, "seasonality": 0.05,
         "investment": 0.3, "returns": 0.3, "allocation": 0.3}),
    "income_statement": Frame(
        "income_statement", "Income statement", "What do the income statement's numbers say?",
        _INCOME_SECTIONS,
        {"growth": 1.0, "profitability": 0.9, "cost": 0.7, "quality": 0.7, "returns": 0.7, "seasonality": 0.5,
         "cash": 0.3, "capital_return": 0.2, "solvency": 0.1, "leverage": 0.1, "liquidity": 0.05,
         "investment": 0.2, "credit": 0.1, "allocation": 0.1}),
    "cash_flow": Frame(
        "cash_flow", "Cash flow", "How much cash does the business generate, and where does it go?",
        _CASH_SECTIONS,
        {"cash": 1.0, "capital_return": 0.9, "allocation": 0.9, "investment": 0.8, "solvency": 0.6,
         "leverage": 0.5, "credit": 0.5, "growth": 0.3, "profitability": 0.3, "cost": 0.1, "quality": 0.2,
         "seasonality": 0.05, "liquidity": 0.3, "returns": 0.2}),
    "margins": Frame(
        "margins", "Margins", "Where are margins, and what moved them?",
        (("Where are margins now?", ("profitability",)),
         ("What moved them?", ("operating_leverage", "cost_structure")),
         ("Is the pattern seasonal?", ("seasonality",))),
        {"profitability": 1.0, "cost": 0.9, "growth": 0.5, "seasonality": 0.4, "quality": 0.3,
         "cash": 0.2, "capital_return": 0.1, "solvency": 0.1, "leverage": 0.1, "liquidity": 0.05,
         "investment": 0.1}),
    "growth": Frame(
        "growth", "Growth", "Is the business growing, and is the growth turning into profit?",
        (("Is it growing?", ("growth",)),
         ("Is growth turning into profit?", ("operating_leverage", "profitability")),
         ("How seasonal is the business?", ("seasonality",))),
        {"growth": 1.0, "profitability": 0.8, "seasonality": 0.6, "cost": 0.4, "quality": 0.3,
         "cash": 0.3, "capital_return": 0.1, "solvency": 0.1, "leverage": 0.1, "liquidity": 0.05,
         "investment": 0.2}),
    "explain_change": Frame(
        "explain_change", "What moved it", "Why did it change?",
        (("What moved it", ("bridge",)), ("What the filing says", ())),
        {"bridge": 2.0, "growth": 0.2, "profitability": 0.2, "cash": 0.2, "solvency": 0.1,
         "leverage": 0.1, "liquidity": 0.1, "capital_return": 0.1, "cost": 0.1, "quality": 0.1,
         "seasonality": 0.05, "investment": 0.1}, flags=False, words=(200, 350),
        passage_notes={"What the filing says": (
            "Management's own account of the move, from the CONTEXT passages of the filing that covers "
            "the later period; cite [n]. If the passages do not discuss it, say so in one sentence.")}),
    "analytical_review": Frame(
        "analytical_review", "Analytical review",
        "What would an analytical review of the statements flag?",
        (("Do the statements tie?", ("articulation",)),
         ("Is profit turning into cash?", ("cash_quality",)),
         ("Is working capital moving normally?", ("working_capital_cycle",)),
         ("What moved unusually?", ("unusual_fluctuations",)),
         ("What does the earnings-quality screen say?", ("manipulation_screen",)),
         ("What did the auditor and management flag?", ())),
        {"tie": 1.2, "quality": 1.1, "cycle": 1.0, "fluctuation": 1.0, "screen": 0.9, "growth": 0.1,
         "profitability": 0.1, "cash": 0.2, "solvency": 0.1, "leverage": 0.1, "liquidity": 0.1,
         "capital_return": 0.05, "cost": 0.05, "seasonality": 0.05, "investment": 0.05, "bridge": 0.1},
        flags=False, words=(450, 700),
        passage_notes={"What did the auditor and management flag?": (
            "From the CONTEXT passages only: the critical audit matters in the auditor's report, any "
            "material weakness or change in internal control, changes in accounting policies or "
            "estimates, restatements, related-party transactions, and contingencies. Name the filing "
            "and cite [n]; if the passages carry none of these, say that the retrieved passages do not "
            "and stop.")}),
    "full": Frame(
        "full", "Financial statements", "What do the financial statements say about the business?",
        (("Is it growing?", ("growth", "seasonality")),
         ("Is growth turning into profit?", ("operating_leverage", "profitability")),
         ("Where does the money go?", ("cost_structure", "earnings_quality")),
         ("How much cash does it generate, and where does it go?",
          ("cash_generation", "capital_return", "investment")),
         ("What returns does it earn on its capital?", ("returns",)),
         ("How strong is the balance sheet?", ("net_position", "debt_coverage", "leverage", "credit", "liquidity"))),
        {"growth": 1.0, "profitability": 0.9, "cash": 0.8, "solvency": 0.8, "leverage": 0.7, "returns": 0.7,
         "capital_return": 0.6, "cost": 0.6, "credit": 0.6, "quality": 0.5, "liquidity": 0.5, "seasonality": 0.3,
         "investment": 0.4, "allocation": 0.4}),
}

_FRAME_STATEMENT_RE = (
    ("income_statement", re.compile(
        r"\bincome\s+statement|\bp&l\b|\bprofit\s+and\s+loss|\bstatement\s+of\s+(?:operations|income)|"
        r"\bearnings\s+(?:report|quality|power)|\banalyst\s+report\b", re.IGNORECASE)),
    ("cash_flow", re.compile(
        r"\bcash[- ]flows?\b|\bcash\s+generation\b|\bfree\s+cash\b|\bcapital\s+(?:allocation|return)|"
        r"\bbuybacks?\b|\brepurchases?\b|\bdividends?\b|\bcapex\b|\bcapital\s+expenditure",
        re.IGNORECASE)),
    ("balance_sheet", re.compile(
        r"\bbalance[- ]sheet|\bliquidity\b|\bleverage[d]?\b|\bsolvency\b|\bindebted|\bdebt\b|"
        r"\bnet\s+cash\b|\bcash\s+position\b|\bworking\s+capital\b|"
        r"\bfinancial\s+(?:strength|health|position|condition)\b", re.IGNORECASE)),
)
_MARGIN_RE = re.compile(r"\bmargins?\b|\bprofitability\b|\bcost\s+structure\b|"
                        r"\b(?:share|percentage|percent|%)\s+of\s+(?:net\s+)?(?:revenue|sales)\b|\bintensity\b",
                        re.IGNORECASE)
_GROWTH_RE = re.compile(r"\b(?:revenue|sales|top[- ]line)\s+(?:growth|trend|trajectory)|\bgrowth\b|"
                        r"\bgrow(?:ing|n)?\b|\bhow\s+fast\b", re.IGNORECASE)
_ALL_RE = re.compile(r"\bfinancial\s+statements?\b|\bfinancials\b|\bfundamentals\b|\ball\s+three\b|"
                     r"\boverall\b|\bfinancial\s+performance\b", re.IGNORECASE)


def frame_for(question: str, statements_in_scope: list[str] | None = None) -> Frame:
    """The frame a question is answered by. Named statements win; then the
    topic words (margins, growth); then the statements the scope resolved
    to; a mixed or unspecified request gets the full frame."""
    text = question or ""
    from fa import review as reviews
    if reviews.is_review_question(text):
        return FRAMES["analytical_review"]
    if _ALL_RE.search(text):
        return FRAMES["full"]
    for key, pattern in _FRAME_STATEMENT_RE:
        if pattern.search(text):
            if key == "income_statement" and _MARGIN_RE.search(text) and not re.search(
                    r"\bincome\s+statement|\banalyst\s+report", text, re.IGNORECASE):
                return FRAMES["margins"]
            return FRAMES[key]
    if _MARGIN_RE.search(text):
        return FRAMES["margins"]
    if _GROWTH_RE.search(text):
        return FRAMES["growth"]
    scope = list(statements_in_scope or [])
    if scope == ["income"]:
        return FRAMES["income_statement"]
    if scope == ["balance"]:
        return FRAMES["balance_sheet"]
    if scope == ["cash_flow"]:
        return FRAMES["cash_flow"]
    return FRAMES["full"]


# ------------------------------------------------------------ formatting --

def money(value: float) -> str:
    sign = "-" if value < 0 else ""
    amount = abs(value)
    if amount >= 1e9:
        return f"{sign}${amount / 1e9:.1f} billion"
    if amount >= 1e6:
        return f"{sign}${amount / 1e6:.1f} million"
    return f"{sign}${amount:,.0f}"


def pct(value: float) -> str:
    return f"{abs(value) * 100:.1f}%"


def signed_pct(value: float) -> str:
    return f"{value * 100:+.1f}%"


def mult(value: float) -> str:
    """A standalone multiple: 1.74x."""
    return format_multiple(value)


def times(value: float) -> str:
    """A multiple before a noun: "1.74 times total debt"."""
    return format_multiple(value, ' times')


def points(value: float) -> str:
    return f"{abs(value):.1f} percentage points"


def _grew(value: float, up: str = "grew", down: str = "fell") -> str:
    return up if value >= 0 else down


def _wider(value: float) -> str:
    return "wider" if value >= 0 else "narrower"


def _cite(fact: dict) -> str:
    return f"[{fact['evidence_id']}]"


def _fy_of(label: str) -> str:
    parsed = parse_label(label)
    return f"fiscal {parsed[0]}" if parsed else label


# ----------------------------------------------------------------- lookup --

class _Facts:
    """Cells and derived facts addressed by (key, period label)."""

    def __init__(self, tables: dict[str, dict], derived: list[dict],
                 change: tuple[str, str, str] | None = None):
        self.change = change
        self.grid = _Grid(tables, start=1)
        self.derived: dict[tuple[str, str], dict] = {}
        for fact in derived:
            self.derived.setdefault((str(fact.get("key")), str(fact.get("period_label"))), fact)
        self.quarters = list(self.grid.quarters)
        self.years = list(self.grid.years)
        self.latest = self.quarters[-1] if self.quarters else (self.years[-1] if self.years else "")

    def cell(self, line: str, label: str) -> dict | None:
        cell = self.grid.cell(line, label)
        if cell is None or not cell.get("evidence_id"):
            return None
        return {"evidence_id": cell["evidence_id"], "value": float(cell["value"]),
                "unit": line_item(line).unit, "label": line_item(line).label, "period_label": label}

    def fact(self, key: str, label: str) -> dict | None:
        return self.derived.get((key, label))

    def any(self, key: str, label: str) -> dict | None:
        """A derived fact by key, else a cell by line key."""
        found = self.fact(key, label)
        if found is not None:
            return found
        try:
            return self.cell(key, label)
        except KeyError:
            return None

    def series(self, key: str, labels: list[str]) -> list[dict]:
        out = []
        for label in labels:
            found = self.any(key, label)
            if found is not None:
                out.append(found)
        return out


def _history(facts: _Facts, key: str, formatter, labels: list[str]) -> list[str]:
    """The last three points of a series: enough to show the trend, few
    enough that a report describes it instead of reciting it."""
    return [f"{fact['period_label']} {formatter(float(fact['value']))} {_cite(fact)}"
            for fact in facts.series(key, labels)][-3:]


def _typical_move(values: list[float]) -> float:
    """The median absolute period-to-period move in a series: the company's
    own yardstick for whether the latest move is large."""
    moves = sorted(abs(b - a) for a, b in zip(values, values[1:]))
    if not moves:
        return 0.0
    middle = len(moves) // 2
    return moves[middle] if len(moves) % 2 else (moves[middle - 1] + moves[middle]) / 2


def _magnitude(latest_move: float | None, history_values: list[float], default: float = 0.5) -> float:
    """How large the latest move is against the company's own history: 1.0
    means a typical move, 2.0 (the cap) twice the typical move."""
    if latest_move is None:
        return default
    typical = _typical_move(history_values)
    if typical <= 0:
        return min(2.0, default + abs(latest_move) * 10)
    return min(2.0, abs(latest_move) / typical)


# --------------------------------------------------------------- builders --

def _net_position(f: _Facts, L: str) -> Finding | None:
    liquid, debt = f.fact("cash_and_securities", L), f.fact("total_debt", L)
    if liquid is None or debt is None:
        return None
    net = f.fact("net_cash", L) or f.fact("net_debt", L)
    coverage = f.fact("cash_to_debt", L)
    if net is None or coverage is None:
        return None
    is_net_cash = net["key"] == "net_cash"
    claim = (f"Cash and investments of {money(liquid['value'])} {_cite(liquid)} stood against total debt of "
             f"{money(debt['value'])} {_cite(debt)} at the end of {L}. That leaves "
             f"{'net cash' if is_net_cash else 'net debt'} of {money(net['value'])} {_cite(net)} in {L}, with "
             f"cash and investments equal to {times(coverage['value'])} total debt {_cite(coverage)}.")
    evidence = [liquid["evidence_id"], debt["evidence_id"], net["evidence_id"], coverage["evidence_id"]]
    history_facts = f.series("cash_to_debt", f.years)
    values = [float(x["value"]) for x in history_facts] + [float(coverage["value"])]
    year_ago = f.fact("cash_to_debt", year_ago_label(L) or "")
    move = (float(coverage["value"]) - float(year_ago["value"])) if year_ago else None
    return Finding(
        key="net_position", family="solvency",
        title="Net cash position" if is_net_cash else "Net debt position",
        claim=claim, evidence=evidence, salience=0.0,
        topics=("liquidity", "capital return", "debt", "commercial paper", "term debt",
                "marketable securities", "cash requirements", "repatriation", "notes"),
        ask="what management says about liquidity, the cash needs it expects to fund, and how it "
            "views its debt",
        period_label=L, magnitude=_magnitude(move, values),
        history=_history(f, "cash_to_debt", mult, f.years)
        + _history(f, "total_debt", money, f.years[-2:]))


def _debt_coverage(f: _Facts, L: str) -> Finding | None:
    coverage, ocf = f.fact("ocf_to_debt", L), f.fact("operating_cash_flow_ttm", L)
    debt = f.fact("total_debt", L)
    if coverage is None or ocf is None or debt is None:
        return None
    claim = (f"Operating cash flow over the trailing four quarters was {money(ocf['value'])} "
             f"{_cite(ocf)}, {times(coverage['value'])} total debt {_cite(coverage)} at the end of {L}.")
    history = f.series("ocf_to_debt", f.years)
    values = [float(x["value"]) for x in history] + [float(coverage["value"])]
    prior = history[-1] if history else None
    move = (float(coverage["value"]) - float(prior["value"])) if prior else None
    return Finding(
        key="debt_coverage", family="solvency", title="Debt against a year of cash generation",
        claim=claim, evidence=[ocf["evidence_id"], coverage["evidence_id"]], salience=0.0,
        topics=("operating activities", "cash generated", "debt", "maturities", "repay",
                "term debt", "commercial paper", "liquidity"),
        ask="what management says about funding debt maturities and cash needs from operations",
        period_label=L, magnitude=_magnitude(move, values),
        history=_history(f, "ocf_to_debt", mult, f.years))


def _leverage(f: _Facts, L: str) -> Finding | None:
    now = f.fact("debt_to_equity", L)
    base = year_ago_label(L) or ""
    then = f.fact("debt_to_equity", base)
    if now is None:
        return None
    parts = []
    evidence = [now["evidence_id"]]
    if then is not None:
        parts.append(f"Debt to equity moved from {pct(then['value'])} in {base} {_cite(then)} to "
                     f"{pct(now['value'])} in {L} {_cite(now)}")
        evidence.insert(0, then["evidence_id"])
    else:
        parts.append(f"Debt to equity was {pct(now['value'])} in {L} {_cite(now)}")
    debt_growth, equity_growth = f.fact("total_debt_yoy", L), f.fact("stockholders_equity_yoy", L)
    parts[0] += "."
    if debt_growth is not None and equity_growth is not None:
        parts.append(f"Total debt {_grew(debt_growth['value'], 'rose', 'fell')} "
                     f"{pct(debt_growth['value'])} year over year in {L} {_cite(debt_growth)} while shareholders' "
                     f"equity {_grew(equity_growth['value'], 'rose', 'fell')} {pct(equity_growth['value'])} "
                     f"{_cite(equity_growth)}.")
        evidence += [debt_growth["evidence_id"], equity_growth["evidence_id"]]
    change = f.fact("equity_change", L)
    income, buybacks = f.fact("net_income_ttm", L), f.fact("share_repurchases_ttm", L)
    dividends, other = f.fact("dividends_paid_ttm", L), f.fact("equity_other_movements", L)
    if change is not None and income is not None and buybacks is not None and dividends is not None:
        parts.append(f"Shareholders' equity {_grew(change['value'], 'rose', 'fell')} "
                     f"{money(change['value'])} over the four quarters to {L} {_cite(change)}, as net income of "
                     f"{money(income['value'])} {_cite(income)} outweighed what went back to shareholders.")
        parts.append(f"Share repurchases over the four quarters to {L} were {money(buybacks['value'])} "
                     f"{_cite(buybacks)} and dividends paid {money(dividends['value'])} {_cite(dividends)}.")
        if other is not None:
            verb = "added" if float(other["value"]) >= 0 else "took"
            parts.append(f"Other movements in equity {verb} {money(other['value'])} {_cite(other)} over the "
                         f"four quarters to {L}.")
        evidence += [change["evidence_id"], income["evidence_id"], buybacks["evidence_id"],
                     dividends["evidence_id"]] + ([other["evidence_id"]] if other is not None else [])
    history = f.series("debt_to_equity", f.years)
    values = [float(x["value"]) for x in history] + [float(now["value"])]
    move = (float(now["value"]) - float(then["value"])) if then is not None else None
    return Finding(
        key="leverage", family="leverage", title="Leverage and what moved it",
        claim=" ".join(parts), evidence=evidence, salience=0.0,
        topics=("repurchase", "buyback", "dividend", "share repurchase program", "capital return",
                "term debt", "notes", "equity", "leverage", "debt"),
        ask="what management says about the capital return program and its borrowing",
        period_label=L, magnitude=_magnitude(move, values),
        history=_history(f, "debt_to_equity", pct, f.years)
        + _history(f, "debt_to_assets", pct, [L]))


def _liquidity(f: _Facts, L: str) -> Finding | None:
    ratio = f.fact("current_ratio", L)
    if ratio is None:
        return None
    capital = f.fact("working_capital", L)
    claim = (f"Current assets were {times(ratio['value'])} current liabilities at the end of {L} "
             f"{_cite(ratio)}" + (f", working capital of {money(capital['value'])} {_cite(capital)}"
                                  if capital is not None else "") + ".")
    history = f.series("current_ratio", f.years)
    values = [float(x["value"]) for x in history] + [float(ratio["value"])]
    year_ago = f.fact("current_ratio", year_ago_label(L) or "")
    move = (float(ratio["value"]) - float(year_ago["value"])) if year_ago else None
    return Finding(
        key="liquidity", family="liquidity", title="Near-term liquidity",
        claim=claim, evidence=[ratio["evidence_id"]] + ([capital["evidence_id"]] if capital else []),
        salience=0.0,
        topics=("liquidity", "working capital", "current liabilities", "payables", "cash requirements",
                "commercial paper", "purchase obligations"),
        ask="what management says about meeting obligations over the next twelve months",
        period_label=L, magnitude=_magnitude(move, values),
        history=_history(f, "current_ratio", mult, f.years))


def _cash_generation(f: _Facts, L: str) -> Finding | None:
    ocf = f.cell("operating_cash_flow", L) if f.grid.cell("operating_cash_flow", L) else None
    if ocf is None:
        return None
    fcf, conversion = f.fact("free_cash_flow", L), f.fact("cash_conversion", L)
    ocf_ttm, fcf_ttm = f.fact("operating_cash_flow_ttm", L), f.fact("free_cash_flow_ttm", L)
    parts = [f"Operating cash flow was {money(ocf['value'])} in {L} {_cite(ocf)}"]
    evidence = [ocf["evidence_id"]]
    if fcf is not None:
        parts[0] += f" and free cash flow {money(fcf['value'])} {_cite(fcf)}"
        evidence.append(fcf["evidence_id"])
    parts[0] += "."
    if conversion is not None:
        context = conversion.get('earnings_context') or {}
        parts.append(f"Operating cash flow ran at {times(conversion['value'])} {context.get('label') or 'net income'} in {L} "
                     f"{_cite(conversion)}.")
        if context.get('note'):
            parts.append(context['note'])
        evidence.append(conversion["evidence_id"])
    if ocf_ttm is not None and fcf_ttm is not None:
        parts.append(f"Over the four quarters to {L}, operating cash flow was {money(ocf_ttm['value'])} "
                     f"{_cite(ocf_ttm)} and free cash flow {money(fcf_ttm['value'])} {_cite(fcf_ttm)}.")
        evidence += [ocf_ttm["evidence_id"], fcf_ttm["evidence_id"]]
    growth = f.fact("operating_cash_flow_yoy", L)
    history = f.series("free_cash_flow", f.years)
    values = [float(x["value"]) for x in history]
    move = None
    if growth is not None:
        move = float(growth["value"])
        values = [float(x["value"]) for x in f.series("operating_cash_flow_yoy", f.years)] + [move]
    return Finding(
        key="cash_generation", family="cash", title="Cash generation",
        claim=" ".join(parts), evidence=evidence, salience=0.0,
        topics=("operating activities", "cash generated by operating activities", "working capital",
                "free cash flow", "capital expenditures", "cash flows"),
        ask="what management says drove cash from operations",
        period_label=L, magnitude=_magnitude(move, values),
        history=_history(f, "free_cash_flow", money, f.years) + _history(f, "cash_conversion", mult, f.years[-2:]))


def _capital_return(f: _Facts, L: str) -> Finding | None:
    returned = f.fact("capital_returned_ttm", L)
    buybacks, dividends = f.fact("share_repurchases_ttm", L), f.fact("dividends_paid_ttm", L)
    if returned is None or buybacks is None or dividends is None:
        return None
    share = f.fact("capital_returned_to_fcf", L)
    claim = (f"In the four quarters to {L} the company returned {money(returned['value'])} to "
             f"shareholders {_cite(returned)}"
             + (f", {pct(share['value'])} of free cash flow {_cite(share)}" if share is not None else "")
             + f". Share repurchases over the four quarters to {L} were {money(buybacks['value'])} "
             f"{_cite(buybacks)} and dividends paid {money(dividends['value'])} {_cite(dividends)}.")
    evidence = [returned["evidence_id"], buybacks["evidence_id"], dividends["evidence_id"]] + (
        [share["evidence_id"]] if share is not None else [])
    history = f.series("capital_returned_to_fcf", f.years)
    values = [float(x["value"]) for x in history] + ([float(share["value"])] if share else [])
    move = (float(share["value"]) - float(history[-1]["value"])) if share is not None and history else None
    return Finding(
        key="capital_return", family="capital_return", title="Capital returned to shareholders",
        claim=claim, evidence=evidence, salience=0.0,
        topics=("repurchase", "buyback", "dividend", "share repurchase program", "capital return",
                "returned to shareholders", "authorization"),
        ask="what management says about the repurchase program and dividend",
        period_label=L, magnitude=_magnitude(move, values),
        history=_history(f, "capital_returned", money, f.years) + _history(f, "capital_returned_to_fcf", pct, f.years))


def _investment(f: _Facts, L: str) -> Finding | None:
    capex = f.cell("capex", L) if f.grid.cell("capex", L) else None
    if capex is None:
        return None
    intensity, growth = f.fact("capex_to_revenue", L), f.fact("capex_yoy", L)
    claim = f"Capital expenditures were {money(capex['value'])} in {L} {_cite(capex)}"
    evidence = [capex["evidence_id"]]
    if intensity is not None:
        claim += f", a capex intensity of {pct(intensity['value'])} of revenue {_cite(intensity)}"
        evidence.append(intensity["evidence_id"])
    claim += "."
    if growth is not None:
        claim += (f" Capital expenditures were {_grew(growth['value'], 'up', 'down')} {pct(growth['value'])} "
                  f"from a year earlier in {L} {_cite(growth)}.")
        evidence.append(growth["evidence_id"])
    history = f.series("capex_to_revenue", f.years)
    values = [float(x["value"]) for x in history] + ([float(intensity["value"])] if intensity else [])
    move = float(growth["value"]) if growth is not None else None
    return Finding(
        key="investment", family="investment", title="Investment in the business",
        claim=claim, evidence=evidence, salience=0.0,
        topics=("capital expenditures", "property, plant and equipment", "data center", "investment",
                "acquisitions", "infrastructure"),
        ask="what management says it is spending on",
        period_label=L, magnitude=_magnitude(move, values, default=0.4),
        history=_history(f, "capex", money, f.years))


def _growth(f: _Facts, L: str) -> Finding | None:
    yoy = f.fact("revenue_yoy", L)
    if yoy is None:
        return None
    parts = [f"Revenue {_grew(yoy['value'])} {pct(yoy['value'])} year over year in {L} {_cite(yoy)}"]
    evidence = [yoy["evidence_id"]]
    streak = f.fact("revenue_streak", L)
    if streak is not None and int(round(float(streak["value"]))) >= 2:
        count = int(round(float(streak["value"])))
        word = "growth" if float(yoy["value"]) >= 0 else "decline"
        parts[0] += f", the {_ordinal(count)} consecutive quarter of year-over-year revenue {word} {_cite(streak)}"
        evidence.append(streak["evidence_id"])
    parts[0] += "."
    acceleration = f.fact("revenue_acceleration", L)
    if acceleration is not None:
        parts.append(f"Revenue growth {'accelerated' if float(acceleration['value']) >= 0 else 'decelerated'} by "
                     f"{points(acceleration['value'])} versus the prior quarter in {L} {_cite(acceleration)}.")
        evidence.append(acceleration["evidence_id"])
    cagr = f.fact("revenue_cagr", f.years[-1]) if f.years else None
    if cagr is not None:
        first, last = str(cagr.get("params", {}).get("from") or f.years[0]), f.years[-1]
        start, end = f.cell("revenue", first), f.cell("revenue", last)
        if start is not None and end is not None:
            parts.append(f"Revenue went from {money(start['value'])} in {first} {_cite(start)} to "
                         f"{money(end['value'])} in {last} {_cite(end)}.")
            parts.append(f"That is a compound annual growth rate of {pct(cagr['value'])} for revenue over "
                         f"{first} to {last} {_cite(cagr)}.")
            evidence += [start["evidence_id"], end["evidence_id"], cagr["evidence_id"]]
    inflection = f.fact("revenue_inflection", L)
    history = [float(x["value"]) for x in f.series("revenue_yoy", f.quarters)]
    return Finding(
        key="growth", family="growth", title="Revenue growth",
        claim=" ".join(parts), evidence=evidence, salience=0.0,
        topics=("net sales", "revenue", "increased", "decreased", "driven by", "demand", "units",
                "pricing", "volume", "growth"),
        ask="what management says drove the change in revenue",
        period_label=L, magnitude=_magnitude(float(yoy["value"]), history),
        history=_history(f, "revenue_yoy", signed_pct, f.quarters[-4:]) + _history(f, "revenue_yoy", signed_pct, f.years)
        + ([f"{inflection['period_label']} growth turned {'positive' if float(inflection['value']) >= 0 else 'negative'} {_cite(inflection)}"]
           if inflection is not None else []))


def _operating_leverage(f: _Facts, L: str) -> Finding | None:
    gross_gap = f.fact("gross_profit_vs_revenue_growth", L)
    operating_gap = f.fact("operating_income_vs_revenue_growth", L)
    opex_gap = f.fact("opex_vs_revenue_growth", L)
    if gross_gap is None and operating_gap is None:
        return None
    parts = []
    evidence = []
    if gross_gap is not None:
        parts.append(f"Gross profit grew {'faster' if float(gross_gap['value']) >= 0 else 'more slowly'} "
                     f"than revenue in {L}, by {points(gross_gap['value'])} {_cite(gross_gap)}")
        evidence.append(gross_gap["evidence_id"])
    if operating_gap is not None:
        joiner = ", and operating income grew" if parts else "Operating income grew"
        parts.append(f"{joiner} {'faster' if float(operating_gap['value']) >= 0 else 'more slowly'} "
                     f"than revenue by {points(operating_gap['value'])} {_cite(operating_gap)}")
        evidence.append(operating_gap["evidence_id"])
    claim = "".join(parts) + "."
    if opex_gap is not None:
        claim += (f" Operating expenses grew {'faster' if float(opex_gap['value']) >= 0 else 'more slowly'} "
                  f"than revenue in {L}, by {points(opex_gap['value'])} {_cite(opex_gap)}.")
        evidence.append(opex_gap["evidence_id"])
    margin_change = f.fact("operating_margin_change", L)
    history = [float(x["value"]) for x in f.series("operating_income_vs_revenue_growth", f.quarters)]
    move = float((operating_gap or gross_gap)["value"]) / 100
    return Finding(
        key="operating_leverage", family="profitability", title="Operating leverage",
        claim=claim, evidence=evidence, salience=0.0,
        topics=("gross margin", "cost of sales", "mix", "operating expenses", "leverage",
                "research and development", "selling, general and administrative", "headcount"),
        ask="what management says moved gross margin and operating expenses",
        period_label=L, magnitude=_magnitude(move, [v / 100 for v in history]),
        history=([f"{L} operating margin change {margin_change['value']:+.1f} pp {_cite(margin_change)}"]
                 if margin_change is not None else []))


def _profitability(f: _Facts, L: str) -> Finding | None:
    gross, operating, net = f.fact("gross_margin", L), f.fact("operating_margin", L), f.fact("net_margin", L)
    if gross is None and operating is None and net is None:
        return None
    parts, evidence = [], []
    for fact, key, name in ((gross, "gross_margin_change", "Gross margin"),
                            (operating, "operating_margin_change", "operating margin"),
                            (net, "net_margin_change", "net margin")):
        if fact is None:
            continue
        change = f.fact(key, L)
        piece = f"{name} was {pct(fact['value'])} in {L} {_cite(fact)}"
        evidence.append(fact["evidence_id"])
        if change is not None:
            piece += (f", {'up' if float(change['value']) >= 0 else 'down'} {points(change['value'])} "
                      f"from a year earlier {_cite(change)}")
            evidence.append(change["evidence_id"])
        parts.append(piece + ".")
    claim = " ".join(parts)
    first_last = []
    if len(f.years) >= 2:
        for key, name in (("gross_margin", "gross margin"), ("operating_margin", "operating margin")):
            start, end = f.fact(key, f.years[0]), f.fact(key, f.years[-1])
            if start is not None and end is not None:
                first_last.append(f"{name} {f.years[0]} {pct(start['value'])} {_cite(start)} -> "
                                  f"{f.years[-1]} {pct(end['value'])} {_cite(end)}")
    change = f.fact("gross_margin_change", L) or f.fact("operating_margin_change", L)
    history = [float(x["value"]) for x in f.series("gross_margin_change", f.quarters)]
    return Finding(
        key="profitability", family="profitability", title="Margins",
        claim=claim, evidence=evidence, salience=0.0,
        topics=("gross margin", "margin", "mix", "cost", "pricing", "tariff", "foreign currency",
                "leverage", "operating expenses"),
        ask="what management says moved the margins",
        period_label=L,
        magnitude=_magnitude(float(change["value"]) / 100 if change is not None else None,
                             [v / 100 for v in history]),
        history=first_last + _history(f, "net_margin", pct, f.years[-2:]))


def _cost_structure(f: _Facts, L: str) -> Finding | None:
    rnd, sga, opex = f.fact("rnd_to_revenue", L), f.fact("sga_to_revenue", L), f.fact("opex_to_revenue", L)
    if rnd is None and sga is None and opex is None:
        return None
    parts, evidence = [], []
    for fact, key in ((rnd, "rnd_to_revenue_change"), (sga, "sga_to_revenue_change"),
                      (opex, "opex_to_revenue_change")):
        if fact is None:
            continue
        change = f.fact(key, L)
        # The ratio's own label ("R&D as a share of revenue") names it the
        # way the verifier expects; the model may paraphrase.
        name = str(fact["label"])
        name = name[0].upper() + name[1:] if not parts else name
        piece = f"{name} was {pct(fact['value'])} in {L} {_cite(fact)}"
        evidence.append(fact["evidence_id"])
        if change is not None:
            piece += (f", {'up' if float(change['value']) >= 0 else 'down'} {points(change['value'])} "
                      f"from a year earlier {_cite(change)}")
            evidence.append(change["evidence_id"])
        parts.append(piece + ".")
    claim = " ".join(parts)
    rnd_growth = f.fact("rnd_yoy", L)
    if rnd_growth is not None:
        claim += (f" Research and development spending {_grew(rnd_growth['value'])} "
                  f"{pct(rnd_growth['value'])} year over year in {L} {_cite(rnd_growth)}.")
        evidence.append(rnd_growth["evidence_id"])
    change = f.fact("opex_to_revenue_change", L) or f.fact("rnd_to_revenue_change", L)
    history = [float(x["value"]) for x in f.series("opex_to_revenue_change", f.quarters)]
    return Finding(
        key="cost_structure", family="cost", title="Cost structure",
        claim=claim, evidence=evidence, salience=0.0,
        topics=("research and development", "selling, general and administrative", "headcount",
                "operating expenses", "infrastructure", "advertising", "compensation"),
        ask="what management says drove operating expenses",
        period_label=L,
        magnitude=_magnitude(float(change["value"]) / 100 if change is not None else None,
                             [v / 100 for v in history], default=0.4),
        history=_history(f, "opex_to_revenue", pct, f.years))


def _earnings_quality(f: _Facts, L: str) -> Finding | None:
    eps, income = f.fact("eps_diluted_yoy", L), f.fact("net_income_yoy", L)
    gap, shares = f.fact("eps_vs_net_income_growth", L), f.fact("shares_diluted_yoy", L)
    tax, tax_then = f.fact("effective_tax_rate", L), f.fact("effective_tax_rate", year_ago_label(L) or "")
    if eps is None and tax is None:
        return None
    parts, evidence = [], []
    if eps is not None and income is not None:
        basis = earnings.LABELS.get(income.get('earnings_scope'), 'net income')
        piece = (f"Diluted EPS {_grew(eps['value'])} {pct(eps['value'])} year over year in {L} {_cite(eps)} "
                 f"against {basis} growth of {signed_pct(income['value'])} {_cite(income)}")
        evidence += [eps["evidence_id"], income["evidence_id"]]
        parts.append(piece + ".")
        if gap is not None and shares is not None:
            parts.append(f"Per-share growth ran {'ahead of' if float(gap['value']) >= 0 else 'slower than'} "
                         f"{basis} by {points(gap['value'])} in {L} {_cite(gap)}; the diluted share "
                         f"count was {'up' if float(shares['value']) >= 0 else 'down'} {pct(shares['value'])} {_cite(shares)}.")
            parts.append('These observations do not establish a common earnings numerator or explain the growth gap by share count alone.')
            evidence += [gap["evidence_id"], shares["evidence_id"]]
    if tax is not None:
        piece = f"The effective tax rate was {pct(tax['value'])} in {L} {_cite(tax)}"
        evidence.append(tax["evidence_id"])
        if tax_then is not None:
            piece += f" versus {pct(tax_then['value'])} a year earlier {_cite(tax_then)}"
            evidence.append(tax_then["evidence_id"])
        parts.append(piece + ".")
    move = (float(tax["value"]) - float(tax_then["value"])) if tax is not None and tax_then is not None else None
    history = [float(x["value"]) for x in f.series("effective_tax_rate", f.quarters)]
    return Finding(
        key="earnings_quality", family="quality", title="Behind earnings per share",
        claim=" ".join(parts), evidence=evidence, salience=0.0,
        topics=("effective tax rate", "provision for income taxes", "share repurchase",
                "weighted-average shares", "diluted", "tax", "one-time", "foreign earnings"),
        ask="what management says about the tax rate and the share count",
        period_label=L, magnitude=_magnitude(move, history, default=0.4),
        history=_history(f, "eps_diluted_yoy", signed_pct, f.years) + _history(f, "shares_diluted_yoy", signed_pct, [L]))


def _seasonality(f: _Facts, L: str) -> Finding | None:
    shares = [fact for (key, _label), fact in f.derived.items() if key == "revenue_quarter_share"]
    if len(shares) != 4:
        return None
    shares.sort(key=lambda fact: parse_label(str(fact["period_label"]))[1] or 0)
    year = parse_label(str(shares[0]["period_label"]))[0]
    pieces = [f"{pct(fact['value'])} of revenue in {fact['period_label']} {_cite(fact)}" for fact in shares]
    claim = f"In fiscal {year} the quarters carried " + ", ".join(pieces[:-1]) + f" and {pieces[-1]}."
    values = [float(fact["value"]) for fact in shares]
    spread = max(values) - min(values)
    return Finding(
        key="seasonality", family="seasonality", title="Seasonality",
        claim=claim, evidence=[fact["evidence_id"] for fact in shares], salience=0.0,
        topics=("seasonal", "holiday", "first quarter", "product launch", "timing", "quarter"),
        ask="what management says about seasonal patterns and launch timing",
        period_label=shares[-1]["period_label"], magnitude=min(2.0, spread * 10))


def _bridge(f: _Facts, L: str) -> Finding | None:
    """Why a line moved between two periods: the change, the largest
    component swings, and what the components leave unexplained."""
    if not f.change:
        return None
    from fa import bridge as bridges
    line, earlier, later = f.change
    change = f.fact(f"{line}_change", later)
    if change is None:
        return None
    label = bridges.component_label(line).lower() if line in _LINE_KEYS_ALL else line.replace("_", " ")
    spec = bridges.BRIDGES.get(line) or {}
    components = [fact for (key, period), fact in f.derived.items()
                  if period == later and key.endswith("_bridge") and key != f"{line}_bridge_other"
                  and key[:-7] in {c for c, _s in spec.get("components", [])}]
    components.sort(key=lambda fact: abs(float(fact["value"])), reverse=True)
    other = f.fact(f"{line}_bridge_other", later)
    verb = "fell" if float(change["value"]) < 0 else "rose"
    parts = [f"{label[0].upper()}{label[1:]} {verb} {money(abs(float(change['value'])))} from {earlier} to "
             f"{later} {_cite(change)}."]
    evidence = [change["evidence_id"]]
    for fact in components[:4]:
        name = bridges.component_label(str(fact.get("line") or fact["key"][:-7])).lower()
        delta = float(fact["value"])
        parts.append(f"{name[0].upper()}{name[1:]} {'added' if delta >= 0 else 'took'} "
                     f"{money(abs(delta))} {'to' if delta >= 0 else 'from'} the change between {earlier} and {later} "
                     f"{_cite(fact)}.")
        evidence.append(fact["evidence_id"])
    if other is not None:
        residual = float(other["value"])
        parts.append(f"Other items {'added' if residual >= 0 else 'took'} {money(abs(residual))} "
                     f"{'to' if residual >= 0 else 'from'} the change between {earlier} and {later} "
                     f"{_cite(other)}.")
        evidence.append(other["evidence_id"])
    return Finding(
        key="bridge", family="bridge", title=f"What moved {label}",
        claim=" ".join(parts), evidence=evidence, salience=0.0,
        topics=tuple(spec.get("topics", ())) or (label,),
        ask=f"what management says drove the change in {label} between {earlier} and {later}",
        period_label=later, magnitude=2.0,
        history=[f"{later} value {money(float(f.any(line, later)['value']))} {_cite(f.any(line, later))}"
                 if f.any(line, later) else "",
                 f"{earlier} value {money(float(f.any(line, earlier)['value']))} {_cite(f.any(line, earlier))}"
                 if f.any(line, earlier) else ""])


def _signed_money(value: float) -> str:
    """"negative $4.6 billion" reads its sign from the word before the figure."""
    return f"negative {money(abs(value))}" if value < 0 else money(value)


def _signed_pct_words(value: float) -> str:
    return f"negative {pct(value)}" if value < 0 else pct(value)


def _articulation(f: _Facts, L: str) -> Finding | None:
    from fa import review as reviews
    gap = f.fact("balance_sheet_gap", L)
    eps_gap, implied = f.fact("eps_gap", L), f.fact("eps_implied_income", L)
    if gap is None and eps_gap is None and f.fact("cash_flow_gap", L) is None:
        return None
    assets = f.cell("total_assets", L) if f.grid.cell("total_assets", L) else None
    parts, evidence, gaps = [], [], 0
    tolerance = reviews.TIE_TOLERANCE * (float(assets["value"]) if assets else 1.0)
    if gap is not None:
        ties = abs(float(gap["value"])) <= tolerance
        parts.append(f"The balance sheet {'ties' if ties else 'does not tie'} at the end of {L}: total assets less "
                     f"liabilities and equity leave a gap of {_signed_money(float(gap['value']))} {_cite(gap)}.")
        evidence.append(gap["evidence_id"])
        gaps += 0 if ties else 1
    if eps_gap is not None and implied is not None:
        delta = float(eps_gap["value"])
        within = abs(delta) <= reviews.EPS_TOLERANCE * abs(float(implied["value"]))
        parts.append(f"Diluted EPS times diluted shares implies net income of {money(float(implied['value']))} "
                     f"in {L} {_cite(implied)}; reported net income is {'higher' if delta >= 0 else 'lower'} than "
                     f"that by {money(abs(delta))} {_cite(eps_gap)}, {'within' if within else 'beyond'} rounding.")
        evidence += [implied["evidence_id"], eps_gap["evidence_id"]]
        gaps += 0 if within else 1
    other = f.fact("retained_earnings_other", L)
    if other is not None:
        parts.append(f"Retained earnings moved by {_signed_money(float(other['value']))} more than net income less "
                     f"dividends over the four quarters to {L} {_cite(other)}, the part repurchases charged to "
                     f"retained earnings and other items explain.")
        evidence.append(other["evidence_id"])
    cash_gap = f.fact("cash_flow_gap", L)
    if cash_gap is not None:
        cash_ties = abs(float(cash_gap["value"])) <= tolerance
        parts.append(f"The cash flow statement {'ties' if cash_ties else 'does not tie'}: the reported change in "
                     f"cash differs from the sum of its sections by {_signed_money(float(cash_gap['value']))} in {L} "
                     f"{_cite(cash_gap)}.")
        evidence.append(cash_gap["evidence_id"])
        gaps += 0 if cash_ties else 1
    return Finding(key="articulation", family="tie", title="Tie-outs across the statements",
                   claim=" ".join(parts), evidence=evidence, salience=0.0,
                   topics=("noncontrolling", "restricted cash", "repurchase", "retained earnings", "rounding"),
                   ask="any note that explains a gap: non-controlling interests, restricted cash, repurchases",
                   period_label=L, magnitude=1.0 + gaps, reading=reviews.PLAYBOOK["articulation"])


def _cash_quality(f: _Facts, L: str) -> Finding | None:
    from fa import review as reviews
    ratio = f.fact("accruals_ratio", L)
    if ratio is None:
        return None
    parts = [f"The accruals ratio was {_signed_pct_words(float(ratio['value']))} of assets over the four quarters "
             f"to {L} {_cite(ratio)}, so {'cash ran ahead of earnings' if float(ratio['value']) <= 0 else 'earnings ran ahead of cash'}."]
    evidence = [ratio["evidence_id"]]
    prior = f.series("accruals_ratio", f.years[-2:])
    if prior:
        parts.append("On the fiscal years it was " + " and ".join(
            f"{_signed_pct_words(float(x['value']))} in {x['period_label']} {_cite(x)}" for x in prior) + ".")
        evidence += [x["evidence_id"] for x in prior]
    sbc = f.fact("sbc_to_revenue", L)
    if sbc is not None:
        parts.append(f"Share-based compensation took {pct(float(sbc['value']))} of revenue in {L} {_cite(sbc)}.")
        evidence.append(sbc["evidence_id"])
    history = [float(x["value"]) for x in f.series("accruals_ratio", f.years)]
    return Finding(key="cash_quality", family="quality", title="Earnings against cash",
                   claim=" ".join(parts), evidence=evidence, salience=0.0,
                   topics=("cash provided by operating", "accrued", "deferred", "stock-based compensation",
                           "receivables", "capitalized"),
                   ask="what management says about the gap between earnings and operating cash flow",
                   period_label=L, magnitude=_magnitude(float(ratio["value"]), history, default=0.8),
                   reading=reviews.PLAYBOOK["cash_quality"])


def _working_capital_cycle(f: _Facts, L: str) -> Finding | None:
    from fa import review as reviews
    dso = f.fact("dso", L)
    dpo = f.fact("dpo", L)
    if dso is None and dpo is None:
        return None
    base = year_ago_label(L) or ""
    parts, evidence = [], []
    for key, name in (("dso", "Receivables"), ("dio", "Inventory"), ("dpo", "Payables")):
        now, then = f.fact(key, L), f.fact(key, base)
        if now is None:
            continue
        noun = {"dso": "days of sales", "dio": "days of cost of revenue", "dpo": "days of cost of revenue"}[key]
        piece = f"{name} stood at {float(now['value']):.0f} {noun} in {L} {_cite(now)}"
        evidence.append(now["evidence_id"])
        if then is not None:
            piece += f", against {float(then['value']):.0f} days a year earlier {_cite(then)}"
            evidence.append(then["evidence_id"])
        parts.append(piece + ".")
    ccc = f.fact("cash_conversion_cycle", L)
    if ccc is not None:
        value = float(ccc["value"])
        parts.append(f"The cash conversion cycle was {'negative ' if value < 0 else ''}{abs(value):.0f} days in {L} "
                     f"{_cite(ccc)}.")
        evidence.append(ccc["evidence_id"])
    then_dso = f.fact("dso", base)
    move = (float(dso["value"]) - float(then_dso["value"])) / 30 if dso is not None and then_dso is not None else None
    history = [float(x["value"]) / 30 for x in f.series("dso", f.quarters)]
    return Finding(key="working_capital_cycle", family="cycle", title="The working-capital cycle",
                   claim=" ".join(parts), evidence=evidence, salience=0.0,
                   topics=("receivables", "inventory", "payables", "collection", "days", "working capital",
                           "vendor", "customer"),
                   ask="what management says about receivables, inventory, and payables",
                   period_label=L, magnitude=_magnitude(move, history, default=0.6),
                   reading=reviews.PLAYBOOK["working_capital_cycle"])


def _unusual_fluctuations(f: _Facts, L: str) -> Finding | None:
    from fa import review as reviews
    gaps = [f.fact(key, L) for key in ("receivables_vs_revenue_growth", "inventory_vs_revenue_growth",
                                       "deferred_revenue_vs_revenue_growth", "opex_vs_revenue_growth")]
    gaps = [g for g in gaps if g is not None]
    if not gaps:
        return None
    gaps.sort(key=lambda g: abs(float(g["value"])), reverse=True)
    parts, evidence = [], []
    for gap in gaps[:3]:
        name = (line_item(str(gap["line"])).label if gap.get("line") in _LINE_KEYS_ALL else "The line")
        value = float(gap["value"])
        parts.append(f"{name} grew {'faster' if value >= 0 else 'more slowly'} than revenue in {L}, by "
                     f"{points(value)} {_cite(gap)}.")
        evidence.append(gap["evidence_id"])
    largest = abs(float(gaps[0]["value"])) / 100
    return Finding(key="unusual_fluctuations", family="fluctuation", title="Balances against revenue",
                   claim=" ".join(parts), evidence=evidence, salience=0.0,
                   topics=("receivables", "inventory", "deferred revenue", "increased", "decreased",
                           "primarily due to", "timing"),
                   ask="the filing's explanation of the balance that moved out of step with revenue",
                   period_label=L, magnitude=min(2.0, largest * 5), reading=reviews.PLAYBOOK["unusual_fluctuations"])


def _manipulation_screen(f: _Facts, L: str) -> Finding | None:
    from fa import review as reviews
    year = f.years[-1] if f.years else None
    score = f.fact("m_score", year) if year else None
    if score is None:
        return None
    threshold = f.fact("m_score_threshold", year)
    value = float(score["value"])
    parts = [f"The Beneish M-score for {year} was {'negative ' if value < 0 else ''}{abs(value):.2f} {_cite(score)}"
             + (f", {'below' if value < float(threshold['value']) else 'above'} the screen's threshold of "
                f"negative {abs(float(threshold['value'])):.2f} {_cite(threshold)}." if threshold is not None else ".")]
    evidence = [score["evidence_id"]] + ([threshold["evidence_id"]] if threshold is not None else [])
    indices = [f.fact(key, year) for key in ("dsri", "gmi", "aqi", "sgi", "depi", "sgai", "tata", "lvgi")]
    indices = [x for x in indices if x is not None]
    indices.sort(key=lambda x: abs(float(x["value"]) - (0.0 if x["key"] == "tata" else 1.0)), reverse=True)
    for index in indices[:2]:
        parts.append(f"The {index['label']} was {float(index['value']):.2f} for {year} {_cite(index)}.")
        evidence.append(index["evidence_id"])
    prior = f.series("m_score", f.years[:-1])
    history = [f"{x['period_label']} {float(x['value']):.2f} {_cite(x)}" for x in prior]
    return Finding(key="manipulation_screen", family="screen", title="The Beneish screen",
                   claim=" ".join(parts), evidence=evidence, salience=0.0,
                   topics=("critical audit matter", "estimate", "revenue recognition", "allowance", "reserve"),
                   ask="the estimates the auditor or management single out",
                   period_label=year, magnitude=2.0 if (threshold is not None and value > float(threshold["value"])) else 0.6,
                   history=history, reading=reviews.PLAYBOOK["manipulation_screen"])


def _returns(f: _Facts, L: str) -> Finding | None:
    roe = f.fact("roe", L)
    if roe is None:
        return None
    parts = [f"Return on equity was {pct(float(roe['value']))} over the four quarters to {L} {_cite(roe)}."]
    evidence = [roe["evidence_id"]]
    roa, roic = f.fact("roa", L), f.fact("roic", L)
    if roa is not None and roic is not None:
        parts.append(f"Return on assets was {pct(float(roa['value']))} {_cite(roa)} and return on invested capital "
                     f"{pct(float(roic['value']))} in {L} {_cite(roic)}.")
        evidence += [roa["evidence_id"], roic["evidence_id"]]
    elif roa is not None:
        parts.append(f"Return on assets was {pct(float(roa['value']))} in {L} {_cite(roa)}.")
        evidence.append(roa["evidence_id"])
    margin, turnover, multiplier = f.fact("net_margin_period", L), f.fact("asset_turnover", L), f.fact("equity_multiplier", L)
    if margin is not None and turnover is not None and multiplier is not None:
        parts.append(f"Taken apart, the net margin was {pct(float(margin['value']))} {_cite(margin)} and asset "
                     f"turnover {times(float(turnover['value']))} revenue per dollar of assets in {L} {_cite(turnover)}.")
        parts.append(f"The equity multiplier of {times(float(multiplier['value']))} in {L} {_cite(multiplier)} is the "
                     f"balance-sheet leverage that lifts the return on equity above the return on assets.")
        evidence += [margin["evidence_id"], turnover["evidence_id"], multiplier["evidence_id"]]
    history = [float(x["value"]) for x in f.series("roe", f.years)]
    return Finding(key="returns", family="returns", title="Returns on capital",
                   claim=" ".join(parts), evidence=evidence, salience=0.0,
                   topics=("return on", "capital", "equity", "repurchase", "margin", "efficiency"),
                   ask="what management says about margins, capital returns, and the balance sheet",
                   period_label=L, magnitude=_magnitude(None, history, default=0.7),
                   history=_history(f, "roe", pct, f.years) + _history(f, "roic", pct, f.years[-2:]))


def _credit(f: _Facts, L: str) -> Finding | None:
    ebitda = f.fact("ebitda", L)
    if ebitda is None:
        return None
    parts = [f"EBITDA over the four quarters to {L} was {money(float(ebitda['value']))} {_cite(ebitda)}."]
    evidence = [ebitda["evidence_id"]]
    gross, net = f.fact("debt_to_ebitda", L), f.fact("net_debt_to_ebitda", L)
    if gross is not None:
        piece = f"Total debt stood at {times(float(gross['value']))} EBITDA in {L} {_cite(gross)}"
        evidence.append(gross["evidence_id"])
        if net is not None:
            piece += f", net debt at {times(float(net['value']))} EBITDA {_cite(net)}"
            evidence.append(net["evidence_id"])
        parts.append(piece + ".")
    elif f.fact("net_cash", L) is not None:
        net_cash = f.fact("net_cash", L)
        parts.append(f"With net cash of {money(float(net_cash['value']))} in {L} {_cite(net_cash)}, there is no net "
                     f"debt to measure against earnings.")
        evidence.append(net_cash["evidence_id"])
    coverage = f.fact("interest_coverage", L)
    if coverage is not None:
        parts.append(f"Operating income covered interest expense {times(float(coverage['value']))} over in {L} "
                     f"{_cite(coverage)}.")
        evidence.append(coverage["evidence_id"])
    history = [float(x["value"]) for x in f.series("debt_to_ebitda", f.years)]
    move = None
    if gross is not None and history:
        move = float(gross["value"]) - history[-1]
    return Finding(key="credit", family="credit", title="Debt against earnings",
                   claim=" ".join(parts), evidence=evidence, salience=0.0,
                   topics=("notes", "term debt", "interest expense", "credit rating", "covenant", "maturities",
                           "commercial paper"),
                   ask="what management says about debt capacity, ratings, maturities, and interest costs",
                   period_label=L, magnitude=_magnitude(move, history, default=0.6),
                   history=_history(f, "debt_to_ebitda", mult, f.years) + _history(f, "interest_coverage", mult, f.years[-2:]))


def _capital_allocation(f: _Facts, L: str) -> Finding | None:
    reinvest = f.fact("reinvestment_rate", L)
    share = f.fact("capex_to_ocf", L)
    if reinvest is None and share is None:
        return None
    parts, evidence = [], []
    if reinvest is not None:
        parts.append(f"Capital expenditures ran at {times(float(reinvest['value']))} depreciation over the four "
                     f"quarters to {L} {_cite(reinvest)}, so the company is "
                     f"{'growing' if float(reinvest['value']) > 1.1 else 'roughly maintaining' if float(reinvest['value']) >= 0.9 else 'running down'} "
                     f"its asset base.")
        evidence.append(reinvest["evidence_id"])
    if share is not None:
        parts.append(f"Capital expenditures took {pct(float(share['value']))} of operating cash flow in {L} {_cite(share)}.")
        evidence.append(share["evidence_id"])
    cover = f.fact("dividend_coverage", L)
    if cover is not None:
        parts.append(f"Free cash flow covered the dividend {times(float(cover['value']))} over in {L} {_cite(cover)}.")
        evidence.append(cover["evidence_id"])
    returned = f.fact("capital_returned_to_fcf", L)
    if returned is not None:
        parts.append(f"Buybacks and dividends together took {pct(float(returned['value']))} of free cash flow in {L} "
                     f"{_cite(returned)}.")
        evidence.append(returned["evidence_id"])
    history = [float(x["value"]) for x in f.series("reinvestment_rate", f.years)]
    move = (float(reinvest["value"]) - history[-1]) if reinvest is not None and history else None
    return Finding(key="capital_allocation", family="allocation", title="Reinvestment against returns to shareholders",
                   claim=" ".join(parts), evidence=evidence, salience=0.0,
                   topics=("capital expenditures", "repurchase", "dividend", "investment", "data center",
                           "capacity", "capital return"),
                   ask="what management says it is investing in and how it sets buybacks and dividends",
                   period_label=L, magnitude=_magnitude(move, history, default=0.6),
                   history=_history(f, "reinvestment_rate", mult, f.years) + _history(f, "capex_to_ocf", pct, f.years[-2:]))


def _bank_efficiency(f: _Facts, L: str) -> Finding | None:
    ratio = f.fact("efficiency_ratio", L)
    if ratio is None:
        return None
    parts = [f"The efficiency ratio was {pct(float(ratio['value']))} in {L} {_cite(ratio)}: that share of revenue went "
             f"to non-interest expense."]
    evidence = [ratio["evidence_id"]]
    provision = f.fact("provision_to_revenue", L)
    if provision is not None:
        parts.append(f"The provision for credit losses took {pct(float(provision['value']))} of revenue in {L} "
                     f"{_cite(provision)}.")
        evidence.append(provision["evidence_id"])
    history = [float(x["value"]) for x in f.series("efficiency_ratio", f.years)]
    move = (float(ratio["value"]) - history[-1]) if history else None
    return Finding(key="bank_efficiency", family="cost", title="Efficiency and credit costs",
                   claim=" ".join(parts), evidence=evidence, salience=0.0,
                   topics=("non-interest expense", "compensation", "provision for credit losses", "efficiency ratio",
                           "headcount"),
                   ask="what management says about expenses and credit costs",
                   period_label=L, magnitude=_magnitude(move, history, default=0.6),
                   history=_history(f, "efficiency_ratio", pct, f.years))


def _ordinal(count: int) -> str:
    words = {2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "eighth",
             9: "ninth", 10: "tenth", 11: "eleventh", 12: "twelfth"}
    return words.get(count, f"{count}th")


from fa.statements import LINE_ITEMS_BY_KEY as _LINE_ITEMS_BY_KEY

_LINE_KEYS_ALL = set(_LINE_ITEMS_BY_KEY)

BUILDERS = {
    "returns": _returns, "credit": _credit, "capital_allocation": _capital_allocation,
    "bank_efficiency": _bank_efficiency,
    "articulation": _articulation, "cash_quality": _cash_quality,
    "working_capital_cycle": _working_capital_cycle, "unusual_fluctuations": _unusual_fluctuations,
    "manipulation_screen": _manipulation_screen,
    "bridge": _bridge,
    "net_position": _net_position, "debt_coverage": _debt_coverage, "leverage": _leverage,
    "liquidity": _liquidity, "cash_generation": _cash_generation, "capital_return": _capital_return,
    "investment": _investment, "growth": _growth, "operating_leverage": _operating_leverage,
    "profitability": _profitability, "cost_structure": _cost_structure,
    "earnings_quality": _earnings_quality, "seasonality": _seasonality,
}


# --------------------------------------------------------------- entry --

@dataclass
class Report:
    frame: Frame
    findings: list[Finding]
    sections: list[dict]          # [{"heading": ..., "findings": [keys]}]

    def headings(self) -> list[str]:
        tail = ["What the filings flag", "Data notes"] if self.frame.flags else ["Data notes"]
        return ["Headline"] + [section["heading"] for section in self.sections] + tail

    def to_dict(self) -> dict:
        return {
            "frame": {"key": self.frame.key, "title": self.frame.title, "question": self.frame.question,
                      "words": list(self.frame.words), "flags": self.frame.flags,
                      "passage_notes": dict(self.frame.passage_notes)},
            "findings": [finding.to_dict() for finding in self.findings],
            "sections": self.sections,
            "headings": self.headings(),
        }


def build(tables: dict[str, dict], derived: list[dict], frame: Frame,
          focus_metrics: list[str] | None = None, demote: set[str] | None = None,
          change: tuple[str, str, str] | None = None) -> Report:
    """Every finding the statements support, scored against the frame,
    arranged under the frame's questions; at most MAX_FINDINGS in total.
    Findings the conversation already reported (`demote`) lose most of
    their salience, so a follow-up leads with what is new."""
    facts = _Facts(tables, derived, change)
    latest = facts.latest
    if not latest:
        return Report(frame, [], [])
    found: dict[str, Finding] = {}
    for key, builder in BUILDERS.items():
        try:
            finding = builder(facts, latest)
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            finding = None
        if finding is not None:
            finding.salience = frame.weights.get(finding.family, 0.3) * (1.0 + finding.magnitude)
            if focus_metrics and _touches_focus(finding, focus_metrics, facts):
                finding.salience += 1.0
            elif demote and key in demote:
                finding.salience *= 0.4
            found[key] = finding
    sections: list[dict] = []
    chosen: list[Finding] = []
    for heading, keys in frame.sections:
        if not keys:
            # A passage-only section: management's account, no findings.
            sections.append({"heading": heading, "findings": []})
            continue
        members = [found[key] for key in keys if key in found]
        if not members:
            continue
        members.sort(key=lambda finding: finding.salience, reverse=True)
        sections.append({"heading": heading, "findings": [finding.key for finding in members]})
        chosen.extend(members)
    leftovers = sorted((finding for key, finding in found.items() if finding not in chosen),
                       key=lambda finding: finding.salience, reverse=True)
    notable = [] if change is not None else [
        finding for finding in leftovers
        if focus_metrics and _touches_focus(finding, focus_metrics, facts)][:1]
    if notable:
        sections.append({"heading": "Also worth noting", "findings": [finding.key for finding in notable]})
        chosen.extend(notable)
    cap = max(MAX_FINDINGS, sum(1 for section in sections if section["findings"]))
    if len(chosen) > cap:
        # The frame's questions come first: keep each section's leading
        # finding, then fill the remaining places by salience, and drop any
        # section left empty.
        keep: set[str] = set()
        for section in sections:
            if section["findings"] and len(keep) < cap:
                keep.add(section["findings"][0])
        for finding in sorted(chosen, key=lambda f: f.salience, reverse=True):
            if len(keep) >= cap:
                break
            keep.add(finding.key)
        chosen = [finding for finding in chosen if finding.key in keep]
        sections = [{"heading": section["heading"],
                     "findings": [key for key in section["findings"] if key in keep]}
                    for section in sections]
        sections = [section for section in sections if section["findings"]]
    return Report(frame, chosen, sections)


def _touches_focus(finding: Finding, focus_metrics: list[str], facts: _Facts) -> bool:
    """Does the finding cite a fact whose key or line the user singled out?"""
    wanted = set(focus_metrics)
    for evidence_id in finding.evidence:
        for (key, _label), fact in facts.derived.items():
            if fact.get("evidence_id") == evidence_id and (key in wanted or str(fact.get("line")) in wanted):
                return True
        for (line, _label), cell in facts.grid.cells.items():
            if cell.get("evidence_id") == evidence_id and line in wanted:
                return True
    return False


def match_passages(findings: list[dict], blocks: list[dict], limit: int = 2) -> dict[str, list[int]]:
    """For each finding, the retrieved passages that most mention its
    topics: the blocks a paragraph should cite for management's account."""
    matched: dict[str, list[int]] = {}
    for finding in findings:
        topics = [str(topic).casefold() for topic in finding.get("topics") or []]
        scored = []
        for block in blocks:
            number = block.get("n")
            if number is None:
                continue
            text = str(block.get("text") or "").casefold()
            hits = sum(1 for topic in topics if topic and topic in text)
            if hits:
                scored.append((hits, -int(number), int(number)))
        scored.sort(reverse=True)
        matched[str(finding.get("key"))] = [number for _hits, _neg, number in scored[:limit]]
    return matched
