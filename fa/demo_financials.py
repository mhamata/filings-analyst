"""Shared fictional statements for the offline demo, never a live-data fallback.

Calendar quarters deliberately match the original demo. Five calendar years
illustrate annual controls; these are not the issuers' real fiscal calendars.
The sample books reconcile, while industry-specific lines stay unsupported.
"""
from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

from fa import demo_data, statements

BILLION = Decimal(1_000_000_000)


def _amount(value: Decimal) -> Decimal:
    return value.quantize(Decimal("1"))


def _quarter_inputs(ticker: str) -> list[dict]:
    company = demo_data.COMPANIES[ticker]
    existing = {key: demo_data.series(ticker, key) for key in ("revenue", "net_income", "eps", "gross_margin")}
    quarters = []
    for year in range(2021, 2027):
        for quarter in range(1, 5):
            if (year, quarter) > (2026, 2):
                break
            label = f"Q{quarter} {year}"
            start = date(year, quarter * 3 - 2, 1)
            end = date(year, quarter * 3, calendar.monthrange(year, quarter * 3)[1])
            if label in demo_data.QUARTERS:
                index = demo_data.QUARTERS.index(label)
                values = {key: Decimal(str(series[index])) if series[index] is not None else None for key, series in existing.items()}
            else:
                distance = (2024 - year) * 4 + 3 - quarter
                factor = (Decimal(1) + Decimal(str(company.quarterly_growth))) ** distance
                values = {key: None if series[0] is None else Decimal(str(series[0])) / factor if key != "gross_margin" else Decimal(str(series[0]))
                          for key, series in existing.items()}
            quarters.append({"start": start, "end": end, "values": values})
    return quarters


def quarterly_books(ticker: str) -> list[dict]:
    """Return exact sample line values whose income, balances and cash reconcile."""
    if ticker not in demo_data.COMPANIES:
        raise LookupError(f"No synthetic financials are available for {ticker}.")
    quarters = _quarter_inputs(ticker)
    annual_revenue = sum(row["values"]["revenue"] * BILLION for row in quarters if row["start"].year == 2025)
    capex_annual = Decimal(str(demo_data.CAPEX_FY2025_B.get(ticker, float(annual_revenue / BILLION) * .08))) * BILLION
    capex_rate = capex_annual / annual_revenue
    first_revenue = quarters[0]["values"]["revenue"] * BILLION
    cash, ppe = _amount(first_revenue), _amount(first_revenue * 2)
    retained = Decimal(0)
    annual_capex_used = Decimal(0)
    previous = {key: Decimal(0) for key in ("securities", "receivables", "inventory", "payable", "debt")}
    books = []
    for row in quarters:
        values = row["values"]
        revenue, net = _amount(values["revenue"] * BILLION), _amount(values["net_income"] * BILLION)
        gross = _amount(revenue * values["gross_margin"]) if values["gross_margin"] is not None else None
        interest, tax = _amount(revenue * Decimal(".01")), _amount(net / 4)
        pretax = net + tax
        operating = pretax + interest
        expenses = (gross if gross is not None else revenue) - operating
        research = _amount(expenses * Decimal(".4"))
        administrative = expenses - research
        marketing = _amount(administrative * Decimal(".6"))
        depreciation = _amount(revenue * Decimal(".03"))
        compensation = _amount(revenue * Decimal(".015"))
        capex = _amount(revenue * capex_rate)
        if row["end"].year == 2025:
            # Allocate the dollar rounding remainder to Q4 so the annual
            # sample agrees exactly with the existing Ask capex comparison.
            if row["end"].month == 12:
                capex = capex_annual - annual_capex_used
            annual_capex_used += capex
        # Explicit cash-return inputs match the independent ownership examples.
        repurchases = Decimal(100_000_000 if row["end"].month == 9 else 120_000_000 if row["end"].month == 12 else 80_000_000 if row["end"].month == 3 else 140_000_000)
        dividends = Decimal(25_000_000 if row["end"].year <= 2025 else 30_000_000)
        securities, receivables, inventory = (_amount(revenue * ratio) for ratio in (Decimal(".2"), Decimal(".3"), Decimal(".1")))
        payable, current_debt, long_debt = (_amount(revenue * ratio) for ratio in (Decimal(".2"), Decimal(".1"), Decimal(".5")))
        balances = {"securities": securities, "receivables": receivables, "inventory": inventory,
                    "payable": payable, "debt": current_debt + long_debt}
        changes = {key: value - previous[key] for key, value in balances.items()}
        previous = balances
        # Changes in working capital, securities and debt close the cash-flow
        # bridge to the sample balance sheet, including equity compensation.
        cash_from_operations = net + depreciation + compensation - changes["receivables"] - changes["inventory"] + changes["payable"]
        investing = -capex - changes["securities"]
        financing = changes["debt"] - dividends - repurchases
        change = cash_from_operations + investing + financing
        cash += change
        ppe += capex - depreciation
        retained += net - dividends
        current_assets = cash + securities + receivables + inventory
        goodwill = _amount(first_revenue * Decimal(".1"))
        assets = current_assets + ppe + goodwill
        current_liabilities = payable + current_debt
        liabilities = current_liabilities + long_debt
        diluted_eps = values["eps"]
        basic_eps = diluted_eps * Decimal("1.02")
        # Fixture generation supplies a matching illustrative period-end count;
        # live common shares are always read separately from the filed source.
        common_shares = _amount(net / diluted_eps)
        lines = {
            "revenue": revenue,
            "rnd": research, "sga": administrative, "sales_and_marketing": marketing,
            "general_and_administrative": administrative - marketing, "total_operating_expenses": expenses,
            "operating_income": operating, "nonoperating_income": Decimal(0), "interest_expense": interest,
            "pretax_income": pretax, "income_tax": tax, "net_income": net,
            "eps_basic": basic_eps, "eps_diluted": diluted_eps,
            "shares_basic": net / basic_eps, "shares_diluted": net / diluted_eps,
            "cash": cash, "cash_and_restricted": cash, "marketable_securities": securities,
            "marketable_securities_noncurrent": Decimal(0), "receivables": receivables, "inventory": inventory,
            "total_current_assets": current_assets, "ppe_net": ppe, "goodwill": goodwill,
            "total_assets": assets, "accounts_payable": payable, "debt_current": current_debt,
            "commercial_paper": Decimal(0), "long_term_debt": long_debt,
            "total_current_liabilities": current_liabilities, "total_liabilities": liabilities,
            "stockholders_equity": assets - liabilities, "retained_earnings": retained,
            "liabilities_and_equity": assets, "shares_outstanding": common_shares,
            "operating_cash_flow": cash_from_operations, "depreciation_amortization": depreciation,
            "change_receivables": changes["receivables"], "change_inventories": changes["inventory"],
            "change_payables": changes["payable"], "debt_issued": max(Decimal(0), changes["debt"]),
            "debt_repaid": max(Decimal(0), -changes["debt"]),
            "share_based_compensation": compensation, "capex": capex,
            "investing_cash_flow": investing, "financing_cash_flow": financing,
            "dividends_paid": dividends, "share_repurchases": repurchases,
            "fx_effect": Decimal(0), "cash_change_total": change,
            "interest_paid": interest, "income_taxes_paid": tax,
        }
        if gross is not None:
            lines.update({"cost_of_revenue": revenue - gross, "gross_profit": gross})
        books.append({"start": row["start"], "end": row["end"], "values": lines,
            "dividends_per_share": dividends / common_shares})
    return books


def _raw_row(key: str, value: Decimal, start: date, end: date) -> dict:
    item = statements.line_item(key)
    return {"concept": item.concepts[0], "unit": item.unit, "val": value,
        "start_date": None if item.kind == "instant" else start, "end_date": end,
        "frame": None, "form": "SYNTHETIC", "filed": None, "accession": None, "primary_doc": None}


def raw_rows(ticker: str) -> list[dict]:
    """Source-shaped fixtures shared by tables and reports, with no filing IDs."""
    books = quarterly_books(ticker)
    rows = [_raw_row(key, value, book["start"], book["end"])
            for book in books for key, value in book["values"].items()]
    for year in range(2021, 2026):
        annual = [book for book in books if book["start"].year == year]
        days = sum((book["end"] - book["start"]).days + 1 for book in annual)
        values = {}
        for key in annual[0]["values"]:
            item = statements.line_item(key)
            if item.kind == "instant" or key.startswith("eps_"):
                continue
            if item.unit == "shares":
                values[key] = sum(book["values"][key] * ((book["end"] - book["start"]).days + 1) for book in annual) / days
            else:
                values[key] = sum(book["values"][key] for book in annual)
        # Direct annual sample EPS uses the annual sample weighted shares.
        # The production engine still never sums quarterly EPS or invents TTM EPS.
        for basis in ("basic", "diluted"):
            values[f"eps_{basis}"] = values["net_income"] / values[f"shares_{basis}"]
        rows.extend(_raw_row(key, value, date(year, 1, 1), date(year, 12, 31)) for key, value in values.items())
    return rows


def built_statements(ticker: str, horizon: statements.Horizon | None = None) -> dict:
    rows = raw_rows(ticker)
    company = demo_data.COMPANIES[ticker]
    return {kind: statements.build_from_rows(rows, kind, horizon or statements.Horizon(quarters=8, years=5),
        cik=company.cik, year_end_month=12) for kind in statements.STATEMENTS}
