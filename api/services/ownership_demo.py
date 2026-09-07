"""Coherent, explicitly fictional ownership examples; never a live-data fallback."""
from datetime import date, datetime, timezone

from api import runtime
from api.ownership_schemas import OwnershipDisclosure, OwnershipMetric, OwnershipOut
from api.services.ownership_holders import disclosed_holders
from fa import demo_financials
from fa.demo_data import COMPANIES

REFERENCE = datetime(2026, 9, 6, 12, tzinfo=timezone.utc)
# Cash returns and shares now use the shared statement fixtures, replacing the
# standalone examples so the same company agrees across the demo workspaces.
AUTHORIZATION_REMAINING = 3_000_000_000


def _disclosures(ticker: str, common_shares: int) -> list[OwnershipDisclosure]:
    def holding(ratio):
        return f"{round(common_shares * ratio):,}"
    rows = [["Name of Beneficial Owner", "Shares of Common Stock", "Percent of Common Stock"],
        ["Example Index Fund (1)", holding(.09), "9.0%"], ["Example Growth Partners (2)", holding(.055), "5.5%"],
        ["Alex Example (3)", holding(.0015), "<1%"], ["All directors and officers as a group", holding(.008), "0.8%"]]
    proxy = OwnershipDisclosure(id="DEMO-PROXY", title="Synthetic beneficial-ownership table", form="DEF 14A",
        accession=f"demo-ownership-{ticker}-proxy", filed=date(2026, 7, 15), source_url=None, source_fetched_at=REFERENCE,
        as_of_text="Synthetic table context: as of June 30, 2026; holder-specific dates differ.", currency="USD", rows=rows,
        colspans=[[1] * len(row) for row in rows], rowspans=[[1] * len(row) for row in rows],
        header_cells=[[index == 0] * len(row) for index, row in enumerate(rows)], can_read=False,
        context=f"Fictional holder names and amounts for the shared demonstration dataset. Common shares outstanding: {common_shares:,}. These are not the selected company's actual holders.",
        footnotes="(1) Example Index Fund holdings as of December 31, 2025. (2) Example Growth Partners holdings as of March 31, 2026. (3) Alex Example holdings as of June 30, 2026. <1% is a printed qualifier. Management-group ownership overlaps individual officers and is not added to other holders.")
    authorization = OwnershipDisclosure(id="DEMO-AUTHORIZATION", title="Synthetic remaining-authorization table", form="10-Q",
        accession=f"demo-ownership-{ticker}-authorization", filed=date(2026, 8, 3), source_url=None, source_fetched_at=REFERENCE,
        as_of_text="Synthetic program amount as of June 30, 2026", currency="USD",
        rows=[["Period", "Dollar value of shares that may yet be purchased (USD millions)"], ["Total", "3,000"]],
        colspans=[[1, 1], [1, 1]], rowspans=[[1, 1], [1, 1]], header_cells=[[True, True], [False, False]], can_read=False,
        context="Synthetic example of a directly printed remaining authorization; amounts are in USD millions.",
        footnotes="The illustrative remaining amount is stated directly, independently of historical repurchase spending. Authorization is not a commitment to purchase shares.")
    return [proxy, authorization]


def demo_ownership(ticker: str) -> OwnershipOut:
    company = COMPANIES.get(ticker)
    identity = {"ticker": ticker, "company": company.name if company else ticker, "cik": company.cik if company else None}
    if not company:
        return OwnershipOut(**identity, source="DEMO · SYNTHETIC", is_synthetic=True, availability=runtime.Availability.UNAVAILABLE,
            checked_at=REFERENCE, metrics=[], message="This company has no synthetic ownership example.")
    books = demo_financials.quarterly_books(ticker)
    quarters = books[-4:]
    periods = [(book["start"].isoformat(), book["end"].isoformat()) for book in quarters]
    repurchases = [float(book["values"]["share_repurchases"]) for book in quarters]
    dividends = [float(book["values"]["dividends_paid"]) for book in quarters]
    dividends_per_share = [float(book["dividends_per_share"]) for book in quarters]
    shares_current = int(books[-1]["values"]["shares_outstanding"])
    shares_prior = int(next(book["values"]["shares_outstanding"] for book in books if book["end"] == date(2024, 6, 30)))
    citations, metrics = [], []
    def fact(identifier, label, value, unit, period_start=None, period_end="2026-06-30"):
        citations.append({"n": identifier, **identity, "header": f"Synthetic example · {label}", "metric": label, "value": value, "unit": unit,
            "period_start": period_start, "period_end": period_end, "derived": False,
            "snippet": f"Fictional example input: {label} = {value} {unit}. This is not an SEC-filed figure.",
            "evidence_span": {"kind": "structured_fact", "value": value, "unit": unit, "start_date": period_start, "period_end": period_end}})
    def calculation(identifier, label, value, unit, inputs, formula):
        citations.append({"n": identifier, **identity, "header": f"Synthetic calculation · {label}", "metric": label, "value": value, "unit": unit,
            "period_end": "2026-06-30", "derived": True, "formula": formula, "inputs": inputs,
            "snippet": "Calculated only from the linked synthetic example inputs.",
            "evidence_span": {"kind": "derived_fact", "value": value, "unit": unit, "formula": formula, "inputs": inputs}})
    for prefix, key, label, values, unit in (("R", "share_repurchases_ttm", "Share repurchases", repurchases, "USD"),
            ("D", "dividends_paid_ttm", "Cash dividends paid", dividends, "USD"), ("P", "dps_ttm", "Cash dividends per share", dividends_per_share, "USD/shares")):
        inputs = []
        for index, (value, (start, end)) in enumerate(zip(values, periods), 1):
            identifier = f"DEMO-{prefix}{index}"; inputs.append(identifier)
            fact(identifier, f"{label}, quarter ended {end}", value, unit, start, end)
        total = sum(values)
        identifier = f"DEMO-{prefix}-TTM"
        calculation(identifier, label, total, unit, inputs, " + ".join(inputs))
        metrics.append(OwnershipMetric(id=key, label=f"{label} · trailing four quarters", value=total, unit=unit,
            period_label="Synthetic quarters: 2025-07-01 to 2026-06-30", period_end=date(2026, 6, 30), evidence_id=identifier))
    total = sum(repurchases) + sum(dividends)
    calculation("DEMO-RETURNED", "Total capital returned", total, "USD", ["DEMO-R-TTM", "DEMO-D-TTM"], "DEMO-R-TTM + DEMO-D-TTM")
    metrics.append(OwnershipMetric(id="capital_returned_ttm", label="Total capital returned · trailing four quarters", value=total,
        unit="USD", period_label="Synthetic quarters: 2025-07-01 to 2026-06-30", period_end=date(2026, 6, 30), evidence_id="DEMO-RETURNED"))
    fact("DEMO-SHARES-PRIOR", "Reported common-share balance", shares_prior, "shares", period_end="2024-06-30")
    fact("DEMO-SHARES-CURRENT", "Reported common-share balance", shares_current, "shares")
    share_change = shares_current / shares_prior - 1
    calculation("DEMO-SHARE-CHANGE", "Common shares, two-year change", share_change, "ratio", ["DEMO-SHARES-CURRENT", "DEMO-SHARES-PRIOR"], "(DEMO-SHARES-CURRENT − DEMO-SHARES-PRIOR) ÷ DEMO-SHARES-PRIOR")
    metrics.append(OwnershipMetric(id="shares_change_2y", label="Reported common shares · two-year change", value=share_change, unit="ratio",
        period_label="Synthetic balances: 2024-06-30 to 2026-06-30", period_end=date(2026, 6, 30), evidence_id="DEMO-SHARE-CHANGE"))
    tables = _disclosures(ticker, shares_current)
    for table in tables:
        text = table.context + "\n\n" + "\n".join(" | ".join(row) for row in table.rows) + "\n\n" + table.footnotes
        citations.append({"n": table.id, **identity, "header": table.title, "snippet": text,
            "evidence_span": {"kind": "filing_text", "text": text}})
    # The authorization metric points to its literal table, not a duplicate fact.
    metrics.extend([
        OwnershipMetric(id="authorization_remaining", label="Repurchase authorization remaining", value=AUTHORIZATION_REMAINING, unit="USD",
            period_label=tables[1].as_of_text, evidence_id="DEMO-AUTHORIZATION", reason="Directly printed synthetic program amount; not calculated from spending."),
        OwnershipMetric(id="management_ownership", label="Directors and officers · as printed", display_value="0.8%", unit="text",
            period_label=tables[0].as_of_text, evidence_id="DEMO-PROXY", reason="Illustrative management group; not an aggregate of every insider."),
        OwnershipMetric(id="institutional_ownership", label="Aggregate institutional ownership", unit="ratio",
            reason="The illustrative holder list is incomplete; no aggregate institutional percentage is supplied."),
    ])
    holders, notes = disclosed_holders(tables)
    return OwnershipOut(**identity, source="DEMO · SYNTHETIC OWNERSHIP", is_synthetic=True, availability=runtime.Availability.HEALTHY,
        checked_at=REFERENCE, metrics=metrics, disclosures=tables, citations=citations, holders=holders, holder_notes=notes,
        message="Fictional ownership and capital-return examples use the selected company's shared synthetic financial fixtures. None of these figures or holder names are actual company disclosures.",
        notes=["Fixed example reference: September 6, 2026. Source and measurement dates in these examples are fictional.",
               "Cash-return quarters, supplied per-share amounts and common-share balances match the shared synthetic statements. Remaining authorization is an independently printed example, not a spending multiplier."])
