"""Peer comparison: two or more ingested companies read side by side.

"Compare Apple's and Microsoft's balance sheets" is neither one company's
report nor one metric's comparison. Each company's statements are built
and analysed on their own (disjoint F and D ids), and the peer findings put
the same measure for every company in one sentence each: growth, margins,
leverage and coverage, cash conversion, returns on capital. Every figure
names its company and its own period label, because filers close their
quarters on different calendars, and the verifier requires the company in
every fact sentence when a payload carries more than one.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from fa import findings as findings_module, earnings, peer_earnings
from fa.findings import Finding, Frame, money, pct, times

PEER_WORDS_RE = re.compile(
    r"\bcompar\w*\b|\bversus\b|\bvs\.?\b|\bagainst\b|\brelative\s+to\b|\bside[- ]by[- ]side\b|\bpeers?\b|"
    r"\bstack\s+up\b|\bbetter\s+than\b|\bstronger\s+than\b|\bweaker\s+than\b|\bwhich\s+(?:is|has|one)\b|"
    r"\bhead[- ]to[- ]head\b|\bboth\b|\band\b", re.IGNORECASE)
TOPIC_RE = re.compile(
    r"\bbalance\s+sheets?\b|\bmargins?\b|\bprofitab\w*|\bleverage\b|\bdebt\b|\bcash\b|\breturns?\b|"
    r"\bfinancials?\b|\bstatements?\b|\bfundamentals\b|\bgrowth\b|\bcapital\b|\befficien\w*|\bhealth\b|"
    r"\bstrength\b|\bquality\b|\bincome\s+statement\b|\bcash\s+flows?\b", re.IGNORECASE)

# (finding key, section heading, [(metric key, table label, sentence template, kind of value)]).
# The template is how a person says it; {v} is the figure, {L} the period.
PEER_SECTIONS = (
    ("peer_growth", "Who is growing faster?", (
        ("revenue_yoy", "revenue growth, year over year", "revenue grew {v} year over year in {L}", "pct"),
        ("net_income_yoy", "net income growth, year over year", "net income grew {v} year over year in {L}", "pct"))),
    ("peer_margins", "Who earns more on each dollar of sales?", (
        ("gross_margin", "gross margin", "gross margin was {v} in {L}", "pct"),
        ("operating_margin", "operating margin", "operating margin was {v} in {L}", "pct"),
        ("net_margin", "net margin", "net margin was {v} in {L}", "pct"))),
    ("peer_leverage", "Who carries more debt?", (
        ("debt_to_equity", "debt to equity", "debt to equity stood at {v} in {L}", "pct"),
        ("cash_to_debt", "cash and investments to total debt", "cash and investments covered total debt {v} in {L}", "times"))),
    ("peer_cash", "Who turns profit into cash?", (
        ("cash_conversion", "cash conversion", "operating cash flow ran at {v} net income in {L}", "times"),
        ("fcf_margin", "free cash flow margin", "free cash flow margin was {v} in {L}", "pct"))),
    ("peer_returns", "Who earns more on capital?", (
        ("roe", "return on equity", "return on equity was {v} over the four quarters to {L}", "pct"),
        ("roic", "return on invested capital", "return on invested capital was {v} over the four quarters to {L}", "pct"))),
)
FRAME = Frame(
    "peer_comparison", "Peer comparison", "How do these companies compare on the same measures?",
    tuple((heading, (key,)) for key, heading, _metrics in PEER_SECTIONS),
    {"peer": 1.0}, flags=False, words=(400, 650))


@dataclass
class Company:
    ticker: str
    name: str
    short_name: str
    latest_label: str
    derived: list[dict]
    cells: dict[tuple[str, str], dict]

    def fact(self, key: str) -> dict | None:
        return next((f for f in self.derived if f.get("key") == key and f.get("period_label") == self.latest_label),
                    None)

    def cell(self, line: str) -> dict | None:
        return self.cells.get((line, self.latest_label))

    def earnings_scope(self, metric: str, fact: dict) -> str:
        records = [*self.cells.values(), *self.derived]
        evidence = {}
        for record in records:
            identifier = record.get('evidence_id')
            if identifier in evidence and evidence[identifier] != record:
                return 'unknown'
            if identifier:
                evidence[identifier] = record
        return peer_earnings.comparison_scope(metric, fact, evidence)


def is_peer_question(question: str, known_named: int) -> bool:
    """Two or more known companies named, comparison language, and a
    statement topic rather than one metric's value."""
    text = question or ""
    if known_named < 2 or not PEER_WORDS_RE.search(text):
        return False
    if re.match(r"^\s*(?:what\s+(?:was|were|is|are)\s+(?:the\s+)?|how\s+much\b|how\s+many\b)", text, re.IGNORECASE):
        return False
    return bool(TOPIC_RE.search(text))


def _format(value: float, kind: str) -> str:
    # Peer prose is checked against each original amount. Retain enough
    # precision for small percentages instead of rounding a real value to zero.
    return f'{value * 100:.6g}%' if kind == "pct" else times(value)


def peer_findings(companies: list[Company]) -> tuple[list[Finding], list[dict], list[dict]]:
    """One finding per section, a table of every measure by company, and
    the sections list, over the companies that carry each measure."""
    findings: list[Finding] = []
    table: list[dict] = []
    sections: list[dict] = []
    for key, heading, metrics in PEER_SECTIONS:
        sentences: list[str] = []
        evidence: list[str] = []
        spreads: list[float] = []
        for metric, name, template, kind in metrics:
            values = [(c, c.fact(metric)) for c in companies]
            values = [(c, f) for c, f in values if f is not None]
            sensitive = metric in peer_earnings.SENSITIVE_METRICS
            # Retain a sole useful earnings observation when its peers lack
            # compatible inputs; the limitation belongs beside the value.
            if not values or len(values) < 2 and not sensitive:
                continue
            scopes = {c.ticker: c.earnings_scope(metric, f) for c, f in values} if sensitive else {}
            comparison = {}
            if sensitive:
                status, note = peer_earnings.comparison_note([(c.ticker, scopes.get(c.ticker, 'unknown')) for c in companies])
                comparison = {'comparison_status': status, 'comparison_note': note}
                sentences.append(note)
            table.append({"metric": metric, "label": name, "kind": kind, **comparison,
                          "values": [{"ticker": c.ticker, "company": c.name, "period_label": c.latest_label,
                                      "value": float(f["value"]), "unit": f.get("unit"), "display": f.get("display"),
                                      **{field: f[field] for field in ('earnings_scope', 'earnings_scope_basis', 'earnings_context') if f.get(field) is not None},
                                      "evidence_id": f["evidence_id"]} for c, f in values]})
            raw = [float(f["value"]) for _c, f in values]
            if not sensitive or comparison['comparison_status'] == 'comparable':
                spreads.append((max(raw) - min(raw)) / (abs(sum(raw) / len(raw)) or 1.0))
            # Two companies per sentence, each naming its company and period,
            # in the words a person uses rather than the measure's label.
            width = 1 if sensitive and comparison['comparison_status'] != 'comparable' else 2
            for start in range(0, len(values), width):
                pair = values[start:start + width]
                pieces = []
                for c, f in pair:
                    wording = template
                    if metric == 'net_income_yoy':
                        # An absolute loss denominator is not ordinary profit
                        # growth. Name the existing calculation in every case.
                        wording = 'the change in net income divided by the absolute prior-year earnings amount was {v} in {L}'
                    if sensitive:
                        basis = earnings.LABELS.get(scopes[c.ticker], earnings.LABELS['unknown'])
                        wording = wording.replace('net income', basis)
                        if 'net income' not in template:
                            wording += f" (earnings numerator: {basis})"
                    pieces.append(f"{c.short_name}'s " + wording.format(v=_format(float(f['value']), kind), L=c.latest_label)
                                  + f" {findings_module._cite(f)}")
                sentences.append(pieces[0][0].upper() + pieces[0][1:]
                                 + (f", while {pieces[1]}" if len(pieces) == 2 else "") + ".")
                evidence.extend(f["evidence_id"] for _c, f in pair)
        if not sentences:
            continue
        findings.append(Finding(
            key=key, family="peer", title=heading.rstrip("?"), claim=" ".join(sentences), evidence=evidence,
            salience=1.0 + (max(spreads) if spreads else 0.0),
            topics=tuple(name for _m, name, _t, _k in metrics) + ("compared", "peers"),
            ask="what each filing says drives the difference",
            period_label=companies[0].latest_label, magnitude=min(2.0, max(spreads) if spreads else 0.5)))
        sections.append({"heading": heading, "findings": [key]})
    return findings, table, sections
