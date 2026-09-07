"""Deterministic sample data for the explicit synthetic demo mode.

Every figure here is synthetic — generated from a base value plus growth and a
sine wobble, shaped to look plausible for each company but NOT real financials.
The UI shows a DEMO DATA badge whenever this module is the source, and demo
citations link to the company's real EDGAR filing index rather than claiming a
specific document.

The `answer()` function mirrors the live `fa.pipeline.answer()` return contract
(see PRD Section 11.2), allowing the UI to switch modes without changing its
rendering contract:

    {"answer": str, "route": str, "tier": int | None,
     "citations": [{"n", "header", "snippet", "url"}], "latency_ms": int}
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

QUARTERS = ["Q3 2024", "Q4 2024", "Q1 2025", "Q2 2025",
            "Q3 2025", "Q4 2025", "Q1 2026", "Q2 2026"]

METRICS = {
    "revenue": ("Revenue", "US$ billions"),
    "net_income": ("Net income", "US$ billions"),
    "eps": ("Diluted EPS", "US$"),
    "gross_margin": ("Gross margin", "%"),
}


@dataclass(frozen=True)
class Company:
    ticker: str
    name: str
    cik: int
    revenue_latest_b: float   # latest-quarter revenue, US$ billions (synthetic)
    quarterly_growth: float   # average quarter-over-quarter growth
    net_margin: float
    gross_margin: float | None
    eps_latest: float
    profile: str              # short descriptor used in generic narrative answers


COMPANIES: dict[str, Company] = {
    "AAPL": Company("AAPL", "Apple Inc.", 320193, 94.2, 0.012, 0.26, 0.465, 1.65,
                    "consumer hardware, services, and a global supply chain"),
    "MSFT": Company("MSFT", "Microsoft Corporation", 789019, 76.4, 0.035, 0.36, 0.69, 3.72,
                    "cloud infrastructure, productivity software, and AI services"),
    "NVDA": Company("NVDA", "NVIDIA Corporation", 1045810, 52.6, 0.09, 0.52, 0.73, 1.08,
                    "data center GPUs, accelerated computing, and AI platforms"),
    "GOOGL": Company("GOOGL", "Alphabet Inc.", 1652044, 99.1, 0.030, 0.29, 0.585, 2.44,
                     "search advertising, cloud, and AI research"),
    "AMZN": Company("AMZN", "Amazon.com, Inc.", 1018724, 172.3, 0.028, 0.11, 0.49, 1.71,
                    "e-commerce, logistics, and cloud computing"),
    "META": Company("META", "Meta Platforms, Inc.", 1326801, 49.5, 0.045, 0.37, 0.815, 6.92,
                    "social platforms, advertising, and AI infrastructure"),
    "TSLA": Company("TSLA", "Tesla, Inc.", 1318605, 24.1, 0.006, 0.06, 0.17, 0.44,
                    "electric vehicles, energy storage, and autonomy software"),
    "NFLX": Company("NFLX", "Netflix, Inc.", 1065280, 11.6, 0.035, 0.24, 0.47, 6.41,
                    "streaming entertainment and advertising"),
    # The calendar's remaining symbols also receive explicitly fictional books.
    # Names and CIKs match the saved prototype; these magnitudes are sample inputs.
    "F": Company("F", "Ford Motor Company", 37996, 45.0, 0.005, 0.025, 0.085, 0.28,
                 "automotive manufacturing, commercial vehicles, and vehicle financing"),
    "MU": Company("MU", "Micron Technology, Inc.", 723125, 8.7, 0.06, 0.21, 0.372, 1.55,
                  "memory semiconductors, manufacturing capacity, and data center demand"),
    "HOOD": Company("HOOD", "Robinhood Markets, Inc.", 1783879, 0.88, 0.06, 0.40, None, 0.38,
                    "brokerage services, transaction activity, and interest income"),
}

# FY2025 capital expenditures, US$ billions (synthetic sample values).
CAPEX_FY2025_B = {"MSFT": 88.2, "GOOGL": 85.0, "AMZN": 78.9, "META": 64.5,
                  "AAPL": 11.1, "TSLA": 8.9, "NVDA": 3.4, "NFLX": 1.5,
                  "F": 8.8, "MU": 2.7, "HOOD": 0.072}

RISK_THEMES = {
    "TSLA": [
        "Demand and competition in electric vehicles, including pricing pressure in key markets",
        "Dependence on the CEO and on scaling autonomy features that face regulatory scrutiny",
        "Supply chain concentration for battery cells and raw materials such as lithium",
    ],
    "AAPL": [
        "Concentration of manufacturing in a small number of outsourcing partners, largely in Asia",
        "Reliance on App Store economics that are under regulatory challenge in several jurisdictions",
        "Exposure to trade tensions and tariffs affecting hardware supply and demand",
    ],
    "NVDA": [
        "Customer concentration among a small number of cloud providers buying data center GPUs",
        "Export controls restricting sales of advanced accelerators to certain markets",
        "Rapid product transitions that create inventory and supply commitment risk",
    ],
}


def _seed(ticker: str) -> float:
    return float(sum(ord(ch) for ch in ticker) % 17)


def series(ticker: str, metric: str) -> list[float | None]:
    """Eight quarters of synthetic values, oldest first."""
    company = COMPANIES[ticker]
    seed = _seed(ticker)
    revenue = []
    for i in range(8):
        base = company.revenue_latest_b / (1 + company.quarterly_growth) ** (7 - i)
        wobble = 1 + 0.035 * math.sin(seed + i * 1.7)
        revenue.append(base * wobble)
    if metric == "revenue":
        return [round(v, 1) for v in revenue]
    if metric == "net_income":
        return [round(v * company.net_margin * (1 + 0.05 * math.sin(seed + i * 2.3)), 1)
                for i, v in enumerate(revenue)]
    if metric == "eps":
        scale = company.eps_latest / revenue[-1]
        return [round(v * scale * (1 + 0.04 * math.sin(seed + i * 2.0)), 2)
                for i, v in enumerate(revenue)]
    if metric == "gross_margin":
        if company.gross_margin is None:
            return [None] * len(QUARTERS)
        return [round(company.gross_margin + 0.008 * math.sin(seed + i * 1.3), 3)
                for i in range(8)]
    raise KeyError(metric)


def overview(ticker: str) -> dict:
    """Latest-quarter snapshot with year-over-year deltas, all from series()."""
    revenue = series(ticker, "revenue")
    net_income = series(ticker, "net_income")
    eps = series(ticker, "eps")
    margin = series(ticker, "gross_margin")
    company = COMPANIES[ticker]

    def yoy(values: list[float]) -> float:
        return values[-1] / values[-5] - 1 if values[-5] else 0.0

    return {
        "ticker": ticker,
        "name": company.name,
        "cik": company.cik,
        "period": QUARTERS[-1],
        "revenue_b": revenue[-1], "revenue_yoy": yoy(revenue),
        "net_income_b": net_income[-1], "net_income_yoy": yoy(net_income),
        "eps": eps[-1], "eps_yoy": yoy(eps),
        "gross_margin": margin[-1], "gross_margin_pp": ((margin[-1] - margin[-5]) * 100
            if margin[-1] is not None and margin[-5] is not None else None),
    }


def edgar_url(cik: int, form: str = "") -> str:
    base = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"
            f"&CIK={cik:010d}&type={form}&dateb=&owner=include&count=10")
    return base


def filings_for(ticker: str) -> list[dict]:
    company = COMPANIES[ticker]
    day = int(_seed(ticker)) % 8
    return [
        {"form": "10-Q", "title": "Quarterly report (Q2 2026)", "date": f"Aug {1 + day}, 2026",
         "url": edgar_url(company.cik, "10-Q")},
        {"form": "8-K", "title": "Earnings release (Item 2.02)", "date": f"Jul {24 + day}, 2026",
         "url": edgar_url(company.cik, "8-K")},
        {"form": "10-Q", "title": "Quarterly report (Q1 2026)", "date": f"May {2 + day}, 2026",
         "url": edgar_url(company.cik, "10-Q")},
        {"form": "10-K", "title": "Annual report (FY2025)", "date": f"Feb {3 + day}, 2026",
         "url": edgar_url(company.cik, "10-K")},
    ]


def recent_filings() -> list[dict]:
    """Global what's-new feed (synthetic, dated near 'today')."""
    return [
        {"ticker": "NVDA", "form": "8-K", "what": "Earnings release", "when": "Aug 26"},
        {"ticker": "AAPL", "form": "10-Q", "what": "Quarterly report", "when": "Aug 1"},
        {"ticker": "AMZN", "form": "10-Q", "what": "Quarterly report", "when": "Aug 1"},
        {"ticker": "META", "form": "10-Q", "what": "Quarterly report", "when": "Jul 31"},
        {"ticker": "MSFT", "form": "10-K", "what": "Annual report (FY Jun)", "when": "Jul 30"},
        {"ticker": "TSLA", "form": "10-Q", "what": "Quarterly report", "when": "Jul 24"},
    ]


EXAMPLE_QUESTIONS = [
    "What was NVIDIA's revenue in the most recent quarter?",
    "What are the main risk factors Tesla lists in its latest 10-K?",
    "What is Meta's diluted EPS trend over the last eight quarters?",
    "Compare Microsoft's and Alphabet's capital expenditures for the last fiscal year.",
    "What did Nvidia's latest earnings press release say about data center revenue?",
    "Should I buy Apple before earnings?",
]

# ---------------------------------------------------------------- answering --

_ADVICE_RE = re.compile(
    r"\b(should i (buy|sell|hold)|buy|sell|invest in|price target|forecast|predict|"
    r"going (up|down)|good investment|undervalued|overvalued)\b")
_METRIC_PATTERNS = [
    ("eps", re.compile(r"\beps\b|earnings per share")),
    ("revenue", re.compile(r"revenue|sales|top line")),
    ("net_income", re.compile(r"net income|profit\b|bottom line")),
    ("gross_margin", re.compile(r"margin")),
]

REFUSAL = ("Filings Analyst explains what companies file with the SEC. It does not give "
           "investment advice, price targets, or predictions. Ask about revenue, risk "
           "factors, segments, or guidance language in a 10-K, 10-Q, or 8-K instead.")


def find_tickers(question: str) -> list[str]:
    lowered = question.lower()
    found = []
    for ticker, company in COMPANIES.items():
        first_word = company.name.split()[0].lower().rstrip(".,")
        aliases = {ticker.lower(), first_word}
        if ticker == "GOOGL":
            aliases |= {"google", "alphabet"}
        if ticker == "META":
            aliases |= {"facebook"}
        if any(re.search(rf"\b{re.escape(alias)}\b", lowered) for alias in aliases):
            found.append(ticker)
    return found


def _fmt_b(value: float) -> str:
    return f"${value:,.1f}B"


def _cite(n: int, company: Company, form: str, note: str, snippet: str) -> dict:
    section = f"Modeled on {form} · {note}"
    return {"n": n,
            "ticker": company.ticker,
            "company": company.name,
            "form": "SYNTHETIC FIXTURE",
            "section": section,
            "header": f"{company.name} | SYNTHETIC FIXTURE | {section}",
            "snippet": f"Illustrative fixture — {snippet}",
            "url": edgar_url(company.cik)}


def _latency(question: str) -> int:
    return 700 + (sum(ord(ch) for ch in question) % 900)


_ANALYSIS_RE = re.compile(
    r"\banaly[sz]|\banalyst\b|\btrends?\b|\bover time\b|\bbalance sheet strength\b|"
    r"\bcash generation\b|\bcost structure\b|\bhow has\b|\bprofitability\b|\bbalance\s+sheet\b",
    re.IGNORECASE)


# The former income-only report is replaced by the shared statement books.
# Its current/prior cells and formulas now have complete synthetic evidence.
_REPORT_SCOPES = {
    "income": {"title": "Income statement", "frame": "income_statement",
        "keys": ("revenue", "gross_margin", "operating_income", "net_income", "eps_diluted"),
        "charts": ("income", "margins")},
    "balance": {"title": "Balance sheet", "frame": "balance_sheet",
        "keys": ("cash_and_securities", "total_debt", "net_cash", "net_debt", "stockholders_equity"),
        "charts": ("balance",)},
    "cash_flow": {"title": "Cash flow statement", "frame": "cash_flow",
        "keys": ("operating_cash_flow", "capex", "free_cash_flow", "capital_returned"),
        "charts": ("cash_flow",)},
}
_REPORT_NOTE = ("Synthetic demo fixture: every figure comes from fictional calendar-quarter books, "
    "not a company filing. The eight-quarter window and fiscal labels are illustrative. "
    "Calculations use the linked sample inputs; no management explanation or investment conclusion is inferred.")


def _report_statement(question: str) -> str:
    if re.search(r"\bbalance\s+sheet\b", question, re.I):
        return "balance"
    if re.search(r"\bcash[ -]+flow|\bcash generation\b", question, re.I):
        return "cash_flow"
    return "income"


def _report_source(company: Company, entry: dict) -> dict:
    cell, period = entry["cell"], entry["period"]
    return {"evidence_id": cell["evidence_id"], "key": entry["line"], "label": entry["label"],
        "statement": entry["statement"], "period_label": period["label"], "period_key": period["key"],
        "value": cell["value"], "unit": entry["unit"], "concept": cell["concept"],
        "start": cell["start"] or None, "end": cell["end"], "derived": False,
        "form": "SYNTHETIC", "filed": None, "accession": None, "url": None,
        "ticker": company.ticker, "company": company.name, "is_synthetic": True}


def _report_rows(scope: dict, index: dict, latest: str, prior: str, derived: list[dict]) -> list[dict]:
    rows = []
    for key in scope["keys"]:
        current, previous = index.get((key, latest)), index.get((key, prior))
        if current is None:
            continue
        def summary(source):
            return {name: source[name] for name in ("value", "unit", "period_label", "evidence_id")} if source else None
        change = None
        if previous is not None and (previous["value"] != 0 or current["unit"] == "ratio"):
            points = current["unit"] == "ratio"
            value = ((current["value"] - previous["value"]) * 100 if points
                else (current["value"] - previous["value"]) / abs(previous["value"]))
            identifier = f"D{max((int(fact['evidence_id'][1:]) for fact in derived), default=0) + 1}"
            inputs = [current["evidence_id"], previous["evidence_id"]]
            formula = f"({inputs[0]} − {inputs[1]}) × 100" if points else f"({inputs[0]} − {inputs[1]}) ÷ abs({inputs[1]})"
            change = {"value": value, "unit": "pp" if points else "ratio", "evidence_id": identifier}
            derived.append({**change, "key": key + "_report_change", "label": current["label"] + " year-over-year change",
                "period_label": latest, "period_key": current["period_key"], "end": current["end"],
                "start": current.get("start"), "derived": True, "op": "pp_change" if points else "growth",
                "inputs": inputs, "formula": formula, "params": {}})
        rows.append({"key": key, "label": current["label"].capitalize() if current["label"].islower() else current["label"],
            "latest": summary(current), "prior": summary(previous), "change": change})
    return rows


def _report_citations(company: Company, evidence: dict[str, dict], roots: set[str]) -> tuple[list[dict], list[dict]]:
    # Keep every transitive input, including prior periods and intermediate
    # calculations. Unused analytical facts do not inflate the demo response.
    required = set()
    def include(identifier):
        if identifier in required:
            return
        node = evidence[identifier]
        required.add(identifier)
        for child in node.get("inputs", []):
            include(child)
    for root in roots:
        include(root)
    citations, sources = [], []
    for identifier, node in evidence.items():
        if identifier not in required:
            continue
        derived = node.get("derived", False)
        span = {"kind": "derived_fact" if derived else "structured_fact", "value": node["value"], "unit": node["unit"],
            "period_start": node.get("start"), "period_end": node["end"],
            "start_date": node.get("start"), "end_date": node["end"]}
        if derived:
            span.update({"formula": node["formula"], "inputs": node["inputs"], "op": node["op"], "params": node.get("params", {})})
        else:
            span["concept"] = node["concept"]
            sources.append(node)
        citations.append({**node, "n": identifier, "ticker": company.ticker, "company": company.name,
            "metric": node["label"],
            "is_synthetic": True, "url": None, "source_url": None, "accession": None, "form": "SYNTHETIC",
            "header": f"Synthetic {'calculation' if derived else 'input'} · {node['label']} · {node['period_label']}",
            "snippet": f"Synthetic example: {node['label']} = {node['value']} {node['unit']} for {node['period_label']}. Not an SEC-filed figure.",
            "period_start": node.get("start"), "period_end": node["end"], "evidence_span": span})
    return citations, sources


def _report_text(company: Company, scope: dict, rows: list[dict]) -> str:
    from fa.present.report_text import format_value
    lines = [scope["title"] + ":", f"Synthetic {scope['title'].lower()} example for {company.name.rstrip('.')}.", "", "Year-over-year comparison:"]
    for row in rows:
        current, prior, change = row["latest"], row["prior"], row["change"]
        line = f"{row['label']}: {format_value(current['value'], current['unit'])} in {current['period_label']} [{current['evidence_id']}]"
        if prior:
            line += f", compared with {format_value(prior['value'], prior['unit'])} in {prior['period_label']} [{prior['evidence_id']}]"
        line += "."
        if change:
            magnitude = abs(change["value"]) * (100 if change["unit"] == "ratio" else 1)
            unit = "%" if change["unit"] == "ratio" else " percentage points"
            direction = "increase" if change["value"] > 0 else "decrease" if change["value"] < 0 else "change"
            line += f" Year-over-year {direction}: {magnitude:.1f}{unit} [{change['evidence_id']}]."
        lines.append(line)
    return "\n".join(lines + ["", "Data notes:", _REPORT_NOTE])


def _analysis_report(company: Company, question: str) -> tuple[str, dict, list[dict]]:
    """Statement-specific synthetic reports using the same books as Financials."""
    from fa import analytics, demo_financials, statements
    statement = _report_statement(question)
    scope = _REPORT_SCOPES[statement]
    horizon = statements.Horizon(quarters=8, years=0)
    tables = demo_financials.built_statements(company.ticker, horizon)
    sources = [_report_source(company, entry) for entry in statements.number_cells(tables)]
    computed = analytics.analyze(tables)
    evidence = {source["evidence_id"]: source for source in sources}
    evidence.update({fact["evidence_id"]: fact for fact in computed.derived})
    index = {(source["key"], source["period_label"]): source for source in evidence.values()}
    periods = [period["label"] for period in tables[statement]["periods"]]
    latest, prior = periods[-1], analytics.year_ago_label(periods[-1])
    rows = _report_rows(scope, index, latest, prior, computed.derived)
    evidence.update({fact["evidence_id"]: fact for fact in computed.derived})
    roots = {cell["evidence_id"] for row in rows for cell in (row["latest"], row["prior"], row["change"]) if cell}
    charts = {key: computed.series[key] for key in scope["charts"] if key in computed.series}
    for chart in charts.values():
        for line in chart["lines"]:
            identifiers = [index.get((line["key"], period), {}).get("evidence_id") for period in chart["periods"]]
            line["evidence_ids"] = identifiers
            roots.update(identifier for identifier in identifiers if identifier)
    citations, retained_sources = _report_citations(company, evidence, roots)
    report = {"company": company.name, "ticker": company.ticker, "statements": [statement], "is_synthetic": True,
        "horizon": {"quarters": 8, "years": 0}, "periods": periods, "latest_label": latest, "headline": rows,
        "series": charts, "frame": {"key": scope["frame"], "title": scope["title"], "question": question},
        "headings": [scope["title"], "Year-over-year comparison", "Data notes"], "notes": [_REPORT_NOTE],
        "sources": retained_sources, "fact_count": len(retained_sources), "filing_count": 0}
    text = _report_text(company, scope, rows)
    if statement == "income" and company.gross_margin is None:
        note = "Gross margin is unavailable: this synthetic book does not supply gross profit or cost of revenue."
        report["notes"].append(note)
        text += "\n" + note
    return text, report, citations


def answer(question: str) -> dict:
    """Route a question the way the real analyzer will, on canned + synthetic data."""
    lowered = question.lower()
    tickers = find_tickers(question)
    metric = next((key for key, pattern in _METRIC_PATTERNS if pattern.search(lowered)), None)
    result = {"route": "narrative", "tier": None, "citations": [],
              "latency_ms": _latency(question)}

    if _ADVICE_RE.search(lowered):
        return {**result, "route": "refusal", "answer": REFUSAL}

    if tickers and _ANALYSIS_RE.search(lowered):
        company = COMPANIES[tickers[0]]
        text, report, citations = _analysis_report(company, question)
        return {**result, "route": "analysis", "tier": 1, "citations": citations,
                "answer": text, "report": report, "is_synthetic": True}

    if not tickers:
        return {**result, "route": "out_of_scope", "answer": (
            "That question does not match a company in this synthetic demo. The demo set is "
            f"{', '.join(COMPANIES)}. Live mode can expose additional SEC filers after their "
            "filings are ingested. Try a sample question, or name a company in the demo set.")}

    company = COMPANIES[tickers[0]]

    # Tier-2 showcase: press-release question about NVIDIA's data center revenue.
    if "data center" in lowered and "NVDA" in tickers:
        data_center = round(series("NVDA", "revenue")[-1] * 0.87, 1)
        return {**result, "route": "recent", "tier": 2, "citations": [
            _cite(1, company, "8-K (EX-99.1)", "Q2 2026 press release",
                  f"Data Center revenue of {_fmt_b(data_center)}, up 41% from a year ago.")],
            "answer": (
                f"This illustrative NVIDIA fixture uses Data Center revenue of "
                f"{_fmt_b(data_center)} for the quarter, up 41% year over year [1]. It models "
                "the kind of claim an earnings-release answer could explain, but the value and "
                "management commentary are not company-reported and are not SEC-sourced.")}

    # Capex comparison (canned FY2025 values).
    if "capital expenditure" in lowered or "capex" in lowered:
        pair = tickers[:2] if len(tickers) >= 2 else [tickers[0]]
        cites = [_cite(i + 1, COMPANIES[t], "10-K", "FY2025 | Cash flow statement",
                       f"PaymentsToAcquirePropertyPlantAndEquipment = {_fmt_b(CAPEX_FY2025_B[t])}")
                 for i, t in enumerate(pair)]
        if len(pair) == 2:
            first, second = pair
            delta = CAPEX_FY2025_B[first] - CAPEX_FY2025_B[second]
            body = (
                f"In this illustrative FY2025 comparison, {COMPANIES[first].name} is assigned "
                f"capital expenditures of {_fmt_b(CAPEX_FY2025_B[first])} [1] versus "
                f"{_fmt_b(CAPEX_FY2025_B[second])} for {COMPANIES[second].name} [2], a difference "
                f"of {_fmt_b(abs(delta))}. The values demonstrate a comparable cash-flow metric; "
                "they are synthetic and not taken from either company's filing.")
        else:
            only = pair[0]
            body = (f"This illustrative fixture assigns {COMPANIES[only].name} FY2025 capital "
                    f"expenditures of {_fmt_b(CAPEX_FY2025_B[only])} [1]. The value is synthetic, "
                    "not taken from the company's filing.")
        return {**result, "route": "comparison" if len(pair) == 2 else "numeric",
                "citations": cites, "answer": body}

    # Risk factors narrative.
    if "risk" in lowered:
        themes = RISK_THEMES.get(company.ticker, [
            f"Competition across {company.profile}",
            "Macroeconomic conditions affecting customer demand and input costs",
            "Regulatory and legal developments in its major markets",
        ])
        bullet_lines = "\n".join(f"• {theme} [{i + 1}]" for i, theme in enumerate(themes))
        cites = [_cite(i + 1, company, "10-K", "Item 1A Risk Factors",
                       theme[:90] + "…") for i, theme in enumerate(themes)]
        return {**result, "route": "narrative", "citations": cites, "answer": (
            f"This demo fixture models three possible risk themes for {company.name}:\n\n"
            f"{bullet_lines}\n\n"
            "These themes demonstrate how an Item 1A answer is structured. They were not "
            "extracted from the company's filing; live mode must retrieve the real passages.")}

    # EPS trend across eight quarters.
    if metric == "eps" and ("trend" in lowered or "eight" in lowered or "8 " in lowered):
        eps = series(company.ticker, "eps")
        rows = "  ·  ".join(f"{q.replace(' 20', ' ’')} ${v:.2f}" for q, v in zip(QUARTERS, eps))
        direction = "risen" if eps[-1] > eps[0] else "declined"
        return {**result, "route": "numeric", "citations": [
            _cite(1, company, "10-Q / 10-K", "XBRL: EarningsPerShareDiluted",
                  "Eight most recent quarterly values, deduplicated by period")],
            "answer": (
                f"The illustrative eight-quarter diluted EPS series for {company.name} is [1]:"
                f"\n\n{rows}\n\nIn this synthetic series, EPS has {direction} roughly "
                f"{abs(eps[-1] / eps[0] - 1) * 100:.0f}% over the period, ending at "
                f"${eps[-1]:.2f} in {QUARTERS[-1]}. These are not company-reported values.")}

    # Plain numeric lookup.
    if metric:
        values = series(company.ticker, metric)
        label, _unit = METRICS[metric]
        if values[-1] is None or values[-5] is None:
            return {**result, "route": "out_of_scope", "is_synthetic": True, "answer": (
                f"{label} is unavailable in the synthetic demo for {company.name}. "
                "The example does not supply the required inputs; no zero or estimated value is substituted.")}
        yoy = values[-1] / values[-5] - 1
        if metric == "gross_margin":
            value_text = f"{values[-1] * 100:.1f}%"
            yoy_text = f"{(values[-1] - values[-5]) * 100:+.1f} points"
        elif metric == "eps":
            value_text = f"${values[-1]:.2f}"
            yoy_text = f"{yoy:+.1%}"
        else:
            value_text = _fmt_b(values[-1])
            yoy_text = f"{yoy:+.1%}"
        concept = {"revenue": "us-gaap:Revenues", "net_income": "us-gaap:NetIncomeLoss",
                   "eps": "us-gaap:EarningsPerShareDiluted",
                   "gross_margin": "us-gaap:GrossProfit / Revenues"}[metric]
        return {**result, "route": "numeric", "tier": 1, "citations": [
            _cite(1, company, "10-Q", f"{QUARTERS[-1]} | XBRL companyfacts",
                  f"{concept} = {value_text} for the three months ended {QUARTERS[-1]}")],
            "answer": (
                f"The illustrative fixture for {company.name} uses {label.lower()} of "
                f"{value_text} for {QUARTERS[-1]} [1], {yoy_text} versus the same quarter last "
                "year. The value and comparison are synthetic; no SEC XBRL fact supports them.")}

    # Anything else: honest demo fallback.
    return {**result, "route": "narrative", "citations": [], "answer": (
            f"Full-text retrieval is not wired up in demo mode, so {company.name}'s filing "
            "text cannot be searched here. In live mode, after an operator ingests the "
            "company, this question routes to hybrid search over its actual 10-K and 10-Q "
            "sections with pinpoint citations. The demo supports synthetic revenue, EPS, "
            "net income, and margin examples plus the sample questions.")}
