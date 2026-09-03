"""The analytical review: what an auditor's analytical procedures do with
filed statements, as recomputable facts.

An audit gives assurance over the books; nothing built on public filings
can. What is reproducible is the analytical review an auditor performs
before and after: tie the statements to each other, roll balances forward,
compute expectations and flag unusual fluctuations, screen for the patterns
associated with aggressive accounting, and read what the auditor and
management themselves disclosed. Every step here is arithmetic over the
statement cells, so every figure a report states binds to a fact and
recomputes, and the boundary is stated on every report: a review, not an
opinion; a screen indicator is a statistical flag, not evidence.

Facts (all D ids, all recomputable through fa.analytics.OPS):
- articulation: assets − (liabilities + equity); EPS × diluted shares − net
  income; retained earnings roll-forward residual; cash flow statement tie
  to the change in cash (the filer's own total when tagged, else the cash
  line, with the difference noted)
- cash quality: accruals ratio (net income − operating cash flow) ÷ total
  assets, on the fiscal year and the trailing four quarters; share-based
  compensation as a share of revenue
- working-capital cycle: days sales outstanding, days inventory outstanding,
  days payables outstanding, and the cash conversion cycle, per period
- unusual fluctuations: receivables, inventory, and deferred revenue growth
  minus revenue growth, in percentage points
- the Beneish screen: the eight indices and the M-score for the latest two
  fiscal years, with the published weights, when the lines exist

PLAYBOOK holds the reading notes the narrator receives with each finding:
what the indicator measures, how a reader should take it, the benign causes,
and the thresholds, in our own words.
"""
from __future__ import annotations

import re

from fa import analytics
from fa.analytics import DerivedFact, _Grid, _fact, year_ago_label
from fa.statements import line_item

TIE_TOLERANCE = 0.005          # half a percent of the larger side
EPS_TOLERANCE = 0.03           # rounding of per-share figures and share counts
_QUARTER_DAYS = 91.25
_YEAR_DAYS = 365.0
# Beneish (1999) weights, in index order: DSRI, GMI, AQI, SGI, DEPI, SGAI, TATA, LVGI.
BENEISH_INTERCEPT = -4.84
BENEISH_WEIGHTS = (0.920, 0.528, 0.404, 0.892, 0.115, -0.172, 4.679, -0.327)
BENEISH_THRESHOLD = -1.78

PLAYBOOK: dict[str, str] = {
    "articulation": (
        "Tie-outs check that the statements agree with each other: assets equal liabilities plus "
        "equity; diluted EPS times diluted shares approximates net income; retained earnings move by "
        "net income less dividends; and the cash flow statement's three sections plus the currency "
        "effect equal the change in cash. A gap is usually a definition difference (restricted cash, "
        "non-controlling interests, repurchases charged to retained earnings) and is named as such; a "
        "gap with no such explanation is what a reviewer would ask about."),
    "cash_quality": (
        "The accruals ratio is the part of earnings that did not arrive as cash, scaled by assets: "
        "near zero or negative means cash-backed earnings; a positive ratio that rises for several "
        "periods means profit is running ahead of cash, which can be growth in receivables or "
        "inventory, capitalised costs, or timing. Share-based compensation is a real cost that the "
        "cash flow statement adds back; its share of revenue shows how much of reported cash "
        "generation is paid in shares."),
    "working_capital_cycle": (
        "Days sales outstanding, days inventory outstanding, and days payables outstanding turn "
        "balances into time. Receivable days rising faster than sales can mean looser collection or "
        "channel stuffing; inventory days rising can mean slowing sell-through or a deliberate build; "
        "payable days stretching can mean supplier financing. The cash conversion cycle nets the "
        "three. Seasonal businesses swing by quarter, so compare against a year earlier."),
    "unusual_fluctuations": (
        "An analytical procedure sets an expectation and looks at what departs from it: receivables, "
        "inventory, and deferred revenue are expected to grow with revenue. Growth well ahead of "
        "revenue is a fluctuation the filing should explain; behind it, the reverse. Neither is "
        "wrong on its own."),
    "manipulation_screen": (
        "The earnings-quality screen is the Beneish M-score. It combines eight indices (receivables, gross margin, asset quality, sales "
        "growth, depreciation, SG&A, accruals, leverage) with published weights; scores above -1.78 "
        "were associated with a higher incidence of earnings manipulation in the original sample. It "
        "is a statistical screen calibrated on 1980s manufacturers, blind to business models such as "
        "brokerages and platforms, and it flags fast growers by construction. A high score is a "
        "reason to read the notes, not a finding."),
    "auditor_flags": (
        "Critical audit matters are the parts of the audit the auditor found hardest to judge, named "
        "in the auditor's report; material weaknesses are control failures management or the auditor "
        "reported; policy notes disclose the estimates and any changes in method. These are the "
        "filing's own review, in the auditor's and management's words."),
}


def _days_in(grid: _Grid, label: str) -> float:
    return _QUARTER_DAYS if label in grid.quarters else _YEAR_DAYS


def _lookup(grid: _Grid, index: dict, key: str, label: str):
    fact = index.get((key, label))
    if fact is not None:
        return fact.evidence_id, fact.value
    cell = grid.cell(key, label)
    if cell is not None:
        return cell["evidence_id"], float(cell["value"])
    return None, None


def articulation_facts(grid: _Grid, index: dict) -> list[DerivedFact]:
    out: list[DerivedFact] = []
    for label in grid.quarters + grid.years:
        assets_id, assets = _lookup(grid, index, "total_assets", label)
        liabilities_id, liabilities = _lookup(grid, index, "total_liabilities", label)
        equity_id, equity = _lookup(grid, index, "stockholders_equity", label)
        total_id, total_le = _lookup(grid, index, "liabilities_and_equity", label)
        aliases = ("balance sheet gap", "balance sheet ties", "assets equal liabilities and equity",
                   "the balance sheet balances", "tie-out", "ties out", "does not tie", "balances to within",
                   "total liabilities and equity")
        if assets_id and liabilities_id and equity_id:
            out.append(_fact(grid, "balance_sheet_gap", "balance sheet gap: total assets minus liabilities and equity",
                             "tie", assets - liabilities - equity, "USD",
                             "total assets − (total liabilities + shareholders' equity)", "residual_sum",
                             [assets_id, liabilities_id, equity_id], label, aliases=aliases))
        elif assets_id and total_id:
            # Amazon and others tag no liabilities total; the filer's own
            # "total liabilities and equity" line ties against assets instead.
            out.append(_fact(grid, "balance_sheet_gap", "balance sheet gap: total assets minus total liabilities and equity",
                             "tie", assets - total_le, "USD", "total assets − total liabilities and equity",
                             "residual_sum", [assets_id, total_id], label, aliases=aliases))
        eps_id, eps = _lookup(grid, index, "eps_diluted", label)
        shares_id, shares = _lookup(grid, index, "shares_diluted", label)
        income_id, income = _lookup(grid, index, "net_income", label)
        if eps_id and shares_id and income_id:
            implied = _fact(grid, "eps_implied_income", "net income implied by diluted EPS × diluted shares",
                            "tie", eps * shares, "USD", "diluted EPS × weighted average diluted shares", "product",
                            [eps_id, shares_id], label,
                            aliases=("implied net income", "eps times shares", "implied by eps",
                                     "eps × shares", "eps check"))
            out.append(implied)
            out.append(_fact(grid, "eps_gap", "EPS check gap: net income minus EPS × shares", "tie",
                             income - implied.value, "USD", "net income − (diluted EPS × diluted shares)",
                             "residual_sum", [income_id, implied.evidence_id], label,
                             aliases=("eps gap", "eps check", "per-share arithmetic", "eps reconciles",
                                      "eps ties")))
        base = year_ago_label(label)
        re_now_id, re_now = _lookup(grid, index, "retained_earnings", label)
        re_then_id, re_then = _lookup(grid, index, "retained_earnings", base) if base else (None, None)
        if re_now_id and re_then_id:
            if label in grid.quarters:
                ni_id, ni = _lookup(grid, index, "net_income_ttm", label)
                div_id, div = _lookup(grid, index, "dividends_paid_ttm", label)
            else:
                ni_id, ni = _lookup(grid, index, "net_income", label)
                div_id, div = _lookup(grid, index, "dividends_paid", label)
            if ni_id and div_id:
                out.append(_fact(grid, "retained_earnings_other",
                                 "retained earnings roll-forward: movements other than net income and dividends",
                                 "tie", (re_now - re_then) - (ni - div), "USD",
                                 "(retained earnings now − a year earlier) − (net income − dividends paid)",
                                 "rollforward", [re_now_id, re_then_id, ni_id, div_id], label,
                                 aliases=("retained earnings roll-forward", "retained earnings", "roll-forward",
                                          "other movements in retained earnings", "repurchases charged to retained earnings",
                                          "charged to retained earnings")))
        ocf_id, ocf = _lookup(grid, index, "operating_cash_flow", label)
        icf_id, icf = _lookup(grid, index, "investing_cash_flow", label)
        fcf_id, fcf = _lookup(grid, index, "financing_cash_flow", label)
        fx_id, fx = _lookup(grid, index, "fx_effect", label)
        total_id, total = _lookup(grid, index, "cash_change_total", label)
        if ocf_id and icf_id and fcf_id and total_id:
            parts = [ocf_id, icf_id, fcf_id] + ([fx_id] if fx_id else [])
            out.append(_fact(grid, "cash_flow_gap",
                             "cash flow statement gap: reported change in cash minus the three sections"
                             + (" and the currency effect" if fx_id else ""), "tie",
                             total - (ocf + icf + fcf + (fx or 0.0)), "USD",
                             "reported net change in cash − (operating + investing + financing"
                             + (" + exchange-rate effect)" if fx_id else ")"), "residual_sum",
                             [total_id] + parts, label,
                             aliases=("cash flow statement gap", "cash flow ties", "cash flow statement ties",
                                      "change in cash", "sections sum to", "reconciles to the change in cash",
                                      "cash flow tie-out")))
    return out


def cash_quality_facts(grid: _Grid, index: dict) -> list[DerivedFact]:
    out: list[DerivedFact] = []
    for label in grid.quarters + grid.years:
        assets_id, assets = _lookup(grid, index, "total_assets", label)
        if label in grid.quarters:
            ni_id, ni = _lookup(grid, index, "net_income_ttm", label)
            ocf_id, ocf = _lookup(grid, index, "operating_cash_flow_ttm", label)
            basis = "trailing four quarters"
        else:
            ni_id, ni = _lookup(grid, index, "net_income", label)
            ocf_id, ocf = _lookup(grid, index, "operating_cash_flow", label)
            basis = "fiscal year"
        if assets_id and ni_id and ocf_id and assets:
            out.append(_fact(grid, "accruals_ratio", "accruals ratio", "quality", (ni - ocf) / assets, "ratio",
                             f"(net income − operating cash flow) ÷ total assets, {basis}", "diff_over",
                             [ni_id, ocf_id, assets_id], label,
                             aliases=("accruals ratio", "accruals", "accrual ratio", "non-cash earnings",
                                      "earnings not backed by cash", "accrual component")))
        sbc_id, sbc = _lookup(grid, index, "share_based_compensation", label)
        rev_id, rev = _lookup(grid, index, "revenue", label)
        if sbc_id and rev_id and rev:
            out.append(_fact(grid, "sbc_to_revenue", "share-based compensation as a share of revenue", "quality",
                             sbc / rev, "ratio", "share-based compensation ÷ revenue", "ratio", [sbc_id, rev_id],
                             label, aliases=("share-based compensation as a share of revenue",
                                             "stock-based compensation as a share of revenue", "sbc as a share of revenue",
                                             "share-based compensation intensity", "paid in shares",
                                             "stock compensation relative to revenue")))
    return out


def working_capital_facts(grid: _Grid, index: dict) -> list[DerivedFact]:
    out: list[DerivedFact] = []
    for label in grid.quarters + grid.years:
        days = _days_in(grid, label)
        rev_id, rev = _lookup(grid, index, "revenue", label)
        cogs_id, cogs = _lookup(grid, index, "cost_of_revenue", label)
        rec_id, rec = _lookup(grid, index, "receivables", label)
        inv_id, inv = _lookup(grid, index, "inventory", label)
        pay_id, pay = _lookup(grid, index, "accounts_payable", label)
        dso = dio = dpo = None
        if rec_id and rev_id and rev:
            dso = _fact(grid, "dso", "days sales outstanding", "days", rec / rev * days, "days",
                        f"accounts receivable ÷ revenue × {days:g} days", "days", [rec_id, rev_id], label,
                        aliases=("days sales outstanding", "dso", "receivable days", "days of sales in receivables",
                                 "collection period"), params={"days": days})
            out.append(dso)
        if inv_id and cogs_id and cogs:
            dio = _fact(grid, "dio", "days inventory outstanding", "days", inv / cogs * days, "days",
                        f"inventories ÷ cost of revenue × {days:g} days", "days", [inv_id, cogs_id], label,
                        aliases=("days inventory outstanding", "dio", "inventory days", "days of inventory",
                                 "days of cost of revenue", "days of cost of sales", "cost of revenue"),
                        params={"days": days})
            out.append(dio)
        if pay_id and cogs_id and cogs:
            dpo = _fact(grid, "dpo", "days payables outstanding", "days", pay / cogs * days, "days",
                        f"accounts payable ÷ cost of revenue × {days:g} days", "days", [pay_id, cogs_id], label,
                        aliases=("days payables outstanding", "dpo", "payable days", "days of payables",
                                 "payment period", "days of cost of revenue", "days of cost of sales",
                                 "cost of revenue"), params={"days": days})
            out.append(dpo)
        if dso is not None and dpo is not None:
            inputs = [dso.evidence_id] + ([dio.evidence_id] if dio is not None else []) + [dpo.evidence_id]
            value = dso.value + (dio.value if dio is not None else 0.0) - dpo.value
            out.append(_fact(grid, "cash_conversion_cycle", "cash conversion cycle", "days", value, "days",
                             "days sales outstanding" + (" + days inventory outstanding" if dio is not None else "")
                             + " − days payables outstanding", "ccc", inputs, label,
                             aliases=("cash conversion cycle", "conversion cycle", "working capital cycle",
                                      "operating cycle"), params={"with_inventory": dio is not None}))
    return out


def fluctuation_facts(grid: _Grid, index: dict) -> list[DerivedFact]:
    """Balances expected to grow with revenue: their growth minus revenue's."""
    out: list[DerivedFact] = []
    for line, aliases in (("receivables", ("receivables", "accounts receivable")),
                          ("inventory", ("inventories", "inventory")),
                          ("deferred_revenue", ("deferred revenue", "contract liabilities"))):
        item = line_item(line)
        for label in grid.quarters + grid.years:
            base = year_ago_label(label)
            if not base:
                continue
            now_id, now = _lookup(grid, index, line, label)
            then_id, then = _lookup(grid, index, line, base)
            rev_g = index.get(("revenue_yoy", label))
            if not (now_id and then_id and then and rev_g is not None):
                continue
            growth = _fact(grid, f"{line}_yoy", f"{item.label} growth, year over year", "growth",
                           (now - then) / abs(then), "ratio",
                           f"({item.label} {label} − {item.label} {base}) ÷ |{item.label} {base}|", "growth",
                           [now_id, then_id], label, line=line, aliases=item.aliases)
            out.append(growth)
            out.append(_fact(grid, f"{line}_vs_revenue_growth",
                             f"{item.label} growth minus revenue growth, year over year", "change",
                             (growth.value - rev_g.value) * 100, "pp",
                             f"({item.label} growth {label} − revenue growth {label}) × 100", "pp_change",
                             [growth.evidence_id, rev_g.evidence_id], label, line=line,
                             aliases=item.aliases + aliases + ("faster than revenue", "slower than revenue",
                                                              "ahead of revenue", "behind revenue", "than revenue",
                                                              "points faster", "points slower", "outpaced", "lagged")))
    return out


def beneish_facts(grid: _Grid, index: dict) -> list[DerivedFact]:
    """The eight indices and the M-score for each fiscal year with a prior
    year in the columns, when every line exists."""
    out: list[DerivedFact] = []
    for label in grid.years:
        base = year_ago_label(label)
        if not base or base not in grid.periods:
            continue
        g = lambda key, l: _lookup(grid, index, key, l)  # noqa: E731
        (rec1, rec1v), (rec0, rec0v) = g("receivables", label), g("receivables", base)
        (rev1, rev1v), (rev0, rev0v) = g("revenue", label), g("revenue", base)
        (gp1, gp1v), (gp0, gp0v) = g("gross_profit", label), g("gross_profit", base)
        (ca1, ca1v), (ca0, ca0v) = g("total_current_assets", label), g("total_current_assets", base)
        (ppe1, ppe1v), (ppe0, ppe0v) = g("ppe_net", label), g("ppe_net", base)
        (ta1, ta1v), (ta0, ta0v) = g("total_assets", label), g("total_assets", base)
        (dep1, dep1v), (dep0, dep0v) = g("depreciation_amortization", label), g("depreciation_amortization", base)
        (sga1, sga1v), (sga0, sga0v) = g("sga", label), g("sga", base)
        (ni1, ni1v) = g("net_income", label)
        (ocf1, ocf1v) = g("operating_cash_flow", label)
        (ltd1, ltd1v), (ltd0, ltd0v) = g("long_term_debt", label), g("long_term_debt", base)
        (cl1, cl1v), (cl0, cl0v) = g("total_current_liabilities", label), g("total_current_liabilities", base)
        needed = [rec1, rec0, rev1, rev0, gp1, gp0, ca1, ca0, ppe1, ppe0, ta1, ta0, dep1, dep0, sga1, sga0,
                  ni1, ocf1, ltd1, ltd0, cl1, cl0]
        if not all(needed) or not all([rec0v, rev0v, rev1v, gp1v, gp0v, ta1v, ta0v, dep1v, dep0v, sga0v]):
            continue
        indices: list[DerivedFact] = []
        indices.append(_fact(grid, "dsri", "days sales in receivables index", "screen",
                             (rec1v / rev1v) / (rec0v / rev0v), "index",
                             f"(receivables ÷ revenue) {label} ÷ (receivables ÷ revenue) {base}", "ratio_of_ratios",
                             [rec1, rev1, rec0, rev0], label, aliases=("days sales in receivables index", "dsri",
                                                                      "receivables index")))
        indices.append(_fact(grid, "gmi", "gross margin index", "screen",
                             (gp0v / rev0v) / (gp1v / rev1v), "index",
                             f"gross margin {base} ÷ gross margin {label}", "ratio_of_ratios",
                             [gp0, rev0, gp1, rev1], label, aliases=("gross margin index", "gmi")))
        indices.append(_fact(grid, "aqi", "asset quality index", "screen",
                             (1 - (ca1v + ppe1v) / ta1v) / (1 - (ca0v + ppe0v) / ta0v), "index",
                             f"(1 − (current assets + PP&E) ÷ total assets) {label} ÷ the same {base}", "aqi",
                             [ca1, ppe1, ta1, ca0, ppe0, ta0], label, aliases=("asset quality index", "aqi")))
        indices.append(_fact(grid, "sgi", "sales growth index", "screen", rev1v / rev0v, "index",
                             f"revenue {label} ÷ revenue {base}", "ratio", [rev1, rev0], label,
                             aliases=("sales growth index", "sgi")))
        indices.append(_fact(grid, "depi", "depreciation index", "screen",
                             (dep0v / (dep0v + ppe0v)) / (dep1v / (dep1v + ppe1v)), "index",
                             f"depreciation rate {base} ÷ depreciation rate {label}", "depi",
                             [dep0, ppe0, dep1, ppe1], label, aliases=("depreciation index", "depi")))
        indices.append(_fact(grid, "sgai", "SG&A index", "screen",
                             (sga1v / rev1v) / (sga0v / rev0v), "index",
                             f"(SG&A ÷ revenue) {label} ÷ (SG&A ÷ revenue) {base}", "ratio_of_ratios",
                             [sga1, rev1, sga0, rev0], label, aliases=("sg&a index", "sgai", "sga index")))
        indices.append(_fact(grid, "tata", "total accruals to total assets", "screen",
                             (ni1v - ocf1v) / ta1v, "index",
                             f"(net income − operating cash flow) ÷ total assets {label}", "diff_over",
                             [ni1, ocf1, ta1], label, aliases=("total accruals to total assets", "tata",
                                                              "accruals to assets")))
        indices.append(_fact(grid, "lvgi", "leverage index", "screen",
                             ((ltd1v + cl1v) / ta1v) / ((ltd0v + cl0v) / ta0v), "index",
                             f"((long-term debt + current liabilities) ÷ total assets) {label} ÷ the same {base}",
                             "lvgi", [ltd1, cl1, ta1, ltd0, cl0, ta0], label, aliases=("leverage index", "lvgi")))
        out.extend(indices)
        if not any(f.key == "m_score_threshold" for f in out):
            out.append(_fact(grid, "m_score_threshold", "Beneish M-score threshold", "screen",
                             BENEISH_THRESHOLD, "score", "the published cut-off: −1.78", "constant", [],
                             label, aliases=("threshold", "cut-off", "cutoff", "the screen's threshold",
                                             "published threshold"), params={"value": BENEISH_THRESHOLD}))
        score = BENEISH_INTERCEPT + sum(w * f.value for w, f in zip(BENEISH_WEIGHTS, indices))
        out.append(_fact(grid, "m_score", "Beneish M-score", "screen", score, "score",
                         "−4.84 + 0.920·DSRI + 0.528·GMI + 0.404·AQI + 0.892·SGI + 0.115·DEPI − 0.172·SGAI "
                         "+ 4.679·TATA − 0.327·LVGI", "beneish", [f.evidence_id for f in indices], label,
                         aliases=("m-score", "m score", "beneish", "manipulation score", "the screen", "screen score",
                                  "earnings-quality screen", "earnings quality screen", "the earnings-quality screen"),
                         params={"intercept": BENEISH_INTERCEPT, "weights": list(BENEISH_WEIGHTS)}))
    return out


def review_facts(grid: _Grid, index: dict) -> list[DerivedFact]:
    facts: list[DerivedFact] = []
    facts += articulation_facts(grid, index)
    facts += cash_quality_facts(grid, index)
    facts += working_capital_facts(grid, index)
    for fact in facts:
        index[(fact.key, fact.period_label)] = fact
    facts += fluctuation_facts(grid, index)
    facts += beneish_facts(grid, index)
    return facts


REVIEW_RE = re.compile(
    r"\baudit(?:or|ors|ed|ing)?\b|\banalytical\s+review\b|\bquality\s+of\s+(?:\S+\s+){0,3}?earnings\b|"
    r"\bearnings\s+quality\b|\bred\s+flags?\b|\baccounting\s+quality\b|\btie[- ]?outs?\b|"
    r"\btie\s+out\b|\breconcile\s+the\s+(?:statements|numbers|financials)\b|\bnumbers\s+add\s+up\b|"
    r"\badd\s+up\b|\bmanipulat\w*|\brestatements?\b|\bintegrity\s+of\b|\bsanity[- ]check\b|"
    r"\bbeneish\b|\baccruals?\b|\bcritical\s+audit\s+matters?\b|\bmaterial\s+weakness\b|"
    r"\bworking\s+capital\b.{0,40}\b(?:trend|review|normal|unusual)|\breview\s+(?:the\s+)?"
    r"(?:numbers|statements|financials|accounts)\b|\blike\s+an\s+auditor\b|\bforensic\b",
    re.IGNORECASE)


def is_review_question(question: str) -> bool:
    """Does the question ask for an analytical review: tie-outs, earnings
    quality, red flags, what the auditor flagged?"""
    return bool(REVIEW_RE.search(question or ""))


DISCLAIMER = ("Analytical review of filed statements, not an audit: it gives no assurance, and a screen "
              "indicator is a statistical flag, not evidence.")
SEARCH_QUERIES = (
    # The auditor's boilerplate mentions "critical audit matter" more often
    # than the matter's own description does; the query names the
    # description's headings (EY, PwC, Deloitte, KPMG wordings).
    "{company} critical audit matters: description of the matter, how we addressed the matter in our audit, "
    "procedures performed",
    "{company} material weakness internal control over financial reporting changes in accounting "
    "policies and estimates",
    "{company} restatement related party transactions commitments and contingencies",
)


# The passage that describes a critical audit matter, as the four large
# firms head it; the boilerplate before it only says one exists.
CAM_DESCRIPTION_RE = re.compile(
    r"description of the matter|how we addressed the matter|how our audit addressed|"
    r"how the critical audit matter was addressed|procedures we performed to address|"
    r"primary procedures we performed|addressing the matter", re.IGNORECASE)


SCREEN_LINES = ("receivables", "revenue", "gross_profit", "total_current_assets", "ppe_net", "total_assets",
                "depreciation_amortization", "sga", "net_income", "operating_cash_flow", "long_term_debt",
                "total_current_liabilities")


def screen_note(tables: dict[str, dict]) -> str | None:
    """Why the Beneish screen is absent, when it is: the lines the filer
    does not tag, named so the reader knows the screen was not skipped."""
    tagged = {line["key"] for table in tables.values() for line in table["lines"] if line["tagged"]}
    missing = [line_item(key).label.lower() for key in SCREEN_LINES if key not in tagged]
    if not missing:
        return None
    return ("The earnings-quality screen (Beneish M-score) was not computed: it needs " + ", ".join(missing)
            + ", which the filer does not tag under the standard concepts.")
