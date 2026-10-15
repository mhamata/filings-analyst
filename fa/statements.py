"""Statement builder: a curated line-item catalog over the XBRL facts table.

`facts.py` answers "what was X in period Y" for fifteen metrics. Statement
analysis needs the whole statement: every line a reader expects on an income
statement, balance sheet, or cash flow statement, across a horizon of periods,
each cell carrying the identity of the filing it came from. This module is
that table. It reuses the period logic that already works (`pick_canonical`,
`derive_q4`) and keeps its own period logic in pure functions so the shape of
a statement is testable from a fixture of raw fact rows.

Shape of a built statement (JSON-friendly, travels through graph state):

    {"statement": "income", "label": "Income statement", "cik": 320193,
     "year_end_month": 9,
     "periods": [{"key": "Q:2026-06-27", "kind": "quarter", "end": ..., "start": ...,
                  "label": "Q3 2026"}, ..., {"key": "FY:2025-09-27", "kind": "annual", ...}],
     "lines": [{"key": "revenue", "label": "Revenue", "unit": "USD", "kind": "duration",
                "flow": "inflow", "tagged": True,
                "cells": {"Q:2026-06-27": {"value": 109417000000.0, "concept": ...,
                                            "accession": ..., "filed": ..., "frame": ...,
                                            "form": ..., "start": ..., "end": ...,
                                            "derived": False, ...}, ...}}, ...],
     "flags": {"not_tagged": [...], "missing_quarters": [...], "restatements": [...],
               "unit_changes": [...], "derived_quarters": [...],
               "filed_after_columns": [...]}}   # only when not empty

Design notes:
- The columns of a statement come from one "spine" line (revenue, total
  assets, operating cash flow): the last N quarter ends and the last M fiscal
  year ends it reports. Every other line fills by matching period end, so a
  line the filer does not tag shows as "not tagged" instead of shifting the
  columns.
- A line may name a fallback concept tier (revenue: a utility's
  RegulatedAndUnregulatedOperatingRevenue). It is read only for a company
  with no row of the line's primary concepts, and then for every column;
  each cell keeps the concept it was filed under.
- Period labels follow the filer's own fiscal calendar (`fa/fiscal.py`), the
  way the verifier reads them: "Q3 2026" for Apple's quarter ended June 27,
  2026, "FY2025" for the year ended September 27, 2025.
- Cash flow statements in 10-Qs report year-to-date amounts (three, six,
  nine months). Quarters two and three are derived as differences of the
  year-to-date rows, then Q4 as the fiscal year minus the three quarters;
  each derived cell keeps the rows it was computed from.
- Data-quality flags are computed from the raw rows before canonical
  selection: a later filing that restates a value, a concept tagged in more
  than one unit, and a quarter missing from an otherwise tagged line.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any

import psycopg

from fa import fiscal, fiscal_identity, earnings
from fa.facts import (METRICS, PERIOD_BUCKET_DAYS, candidate_form_sql, derive_q4, keep_issuer_rows,
                      original_annual, period_bucket, pick_canonical, q4_restatement_conflict,
                      restated_q4_note)

STATEMENTS = ("income", "balance", "cash_flow")
STATEMENT_LABELS = {
    "income": "Income statement",
    "balance": "Balance sheet",
    "cash_flow": "Cash flow statement",
}
# The duration buckets moved to facts.PERIOD_BUCKET_DAYS (S4.9) so the 8-K
# admission test reads the same bounds; these names remain for readers.
_QUARTER_DAYS, _HALF_DAYS, _NINE_MONTH_DAYS, _ANNUAL_DAYS = (
    bounds for _name, bounds in PERIOD_BUCKET_DAYS)
# How far back raw rows are read. Five fiscal years of columns need the
# comparatives that older filings carry; seven years covers every filer here.
_LOOKBACK_DAYS = 7 * 366


@dataclass(frozen=True)
class LineItem:
    key: str
    statement: str
    label: str
    concepts: tuple[str, ...]
    kind: str = "duration"       # duration | instant
    unit: str = "USD"
    # How a positive value reads: an inflow adds cash or income, an outflow
    # (capex, buybacks, dividends, repayments) is filed positive but spends,
    # an expense reduces income. Analytics use it for sign conventions.
    flow: str = "neutral"
    # Prose names a sentence may use for this line; the verifier binds a
    # figure to the line only when one of them precedes it.
    aliases: tuple[str, ...] = ()
    spine: bool = False
    # Optional lines (bank and broker items) are not expected of every
    # filer; their absence is flagged but never reported as a gap.
    optional: bool = False
    # How the line enters a change bridge for operating cash flow: an
    # "addback" is a non-cash charge added to net income; an "asset_change"
    # is filed as the increase in the asset (cash effect is its negative);
    # a "liability_change" is filed as the increase in the liability (cash
    # effect is itself). Empty for lines outside the reconciliation.
    bridge: str = ""
    # A second concept tier, read for a company only when the rows read hold
    # no row at all (any unit, duration or date) of the primary `concepts`.
    # The choice is made once per company, so one tier supplies every column
    # and a line never mixes the two tiers across its periods.
    fallback_concepts: tuple[str, ...] = ()


# These income lines identify financial activity whose costs may be reported
# outside the ordinary cost-of-revenue subtotal. An absent GrossProfit tag
# cannot safely be reconstructed across those scopes from only two amounts.
GROSS_PROFIT_SCOPE_LINES = ("net_interest_income", "noninterest_expense", "provision_for_credit_losses")
GROSS_PROFIT_SCOPE_REASON = (
    "A comparable gross-profit subtotal is not established: financial activity is reported "
    "separately from the available revenue and cost lines."
)


def _item(key, statement, label, concepts, *, kind="duration", unit="USD",
          flow="neutral", aliases=(), spine=False, optional=False, bridge="",
          fallback=()) -> LineItem:
    return LineItem(key, statement, label, tuple(concepts), kind, unit, flow,
                    tuple(aliases), spine, optional, bridge, tuple(fallback))



@dataclass(frozen=True)
class Horizon:
    quarters: int = 8
    years: int = 5


LINE_ITEMS: tuple[LineItem, ...] = (
    # ------------------------------------------------------ income statement --
    # Utilities (DTE, XEL) file total operating revenue only as
    # RegulatedAndUnregulatedOperatingRevenue. It is read only for a company
    # that files no standard revenue concept in the rows read, and then for
    # every period: a utility that files both (AWK) keeps the standard
    # concepts, whose values differ slightly. Lease income
    # (OperatingLeaseLeaseIncome) is deliberately not a fallback: for a bank
    # (FITB) it is a lease sub-component, not revenue (PENDING-APPROVALS Q4).
    # Statements only: facts.METRICS, which the Q&A path reads, is unchanged.
    _item("revenue", "income", "Revenue", METRICS["revenue"], flow="inflow", spine=True,
          aliases=("revenue", "revenues", "net sales", "total net sales", "sales",
                   "net revenues", "total revenue", "total revenues"),
          fallback=["RegulatedAndUnregulatedOperatingRevenue"]),
    _item("cost_of_revenue", "income", "Cost of revenue",
          ["CostOfRevenue", "CostOfGoodsAndServicesSold"], flow="expense",
          aliases=("cost of revenue", "cost of revenues", "cost of sales",
                   "cost of goods sold", "cost of goods and services sold")),
    _item("gross_profit", "income", "Gross profit", ["GrossProfit"], flow="inflow",
          aliases=("gross profit", "gross margin dollars")),
    _item("rnd", "income", "Research and development",
          ["ResearchAndDevelopmentExpense"], flow="expense",
          aliases=("research and development", "r&d", "r&d expense", "r&d expenses",
                   "research and development expense", "research and development expenses")),
    _item("sga", "income", "Selling, general and administrative",
          ["SellingGeneralAndAdministrativeExpense"], flow="expense",
          aliases=("selling, general and administrative", "selling, general, and administrative",
                   "selling general and administrative", "sg&a", "sg&a expense",
                   "sg&a expenses")),
    # Filers with no sales force (brokers, marketplaces) tag the line as plain
    # MarketingExpense; keep the combined tag first when both exist.
    _item("sales_and_marketing", "income", "Sales and marketing",
          ["SellingAndMarketingExpense", "MarketingExpense"], flow="expense",
          aliases=("sales and marketing", "sales and marketing expense",
                   "selling and marketing", "marketing", "marketing expense")),
    _item("general_and_administrative", "income", "General and administrative",
          ["GeneralAndAdministrativeExpense"], flow="expense",
          aliases=("general and administrative", "g&a", "g&a expense")),
    _item("total_operating_expenses", "income", "Total operating expenses",
          ["OperatingExpenses", "CostsAndExpenses"], flow="expense",
          aliases=("total operating expenses", "operating expenses", "opex",
                   "total costs and expenses", "costs and expenses")),
    _item("operating_income", "income", "Operating income", ["OperatingIncomeLoss"],
          flow="inflow",
          aliases=("operating income", "operating loss", "income from operations",
                   "loss from operations", "operating profit")),
    _item("nonoperating_income", "income", "Other income (expense), net",
          ["NonoperatingIncomeExpense", "OtherNonoperatingIncomeExpense"],
          aliases=("other income", "other income (expense)", "other income/(expense)",
                   "non-operating income", "nonoperating income", "other expense",
                   "other income, net", "other income (expense), net")),
    _item("interest_expense", "income", "Interest expense",
          ["InterestExpense", "InterestExpenseNonoperating"], flow="expense",
          aliases=("interest expense",)),
    _item("pretax_income", "income", "Income before taxes",
          ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
           "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
          flow="inflow",
          aliases=("income before taxes", "pre-tax income", "pretax income",
                   "income before income taxes", "income before provision for income taxes",
                   "pre-tax earnings", "loss before taxes", "loss before income taxes")),
    _item("income_tax", "income", "Income tax expense", ["IncomeTaxExpenseBenefit"],
          flow="expense",
          aliases=("income tax expense", "provision for income taxes", "income taxes",
                   "tax expense", "income tax provision", "tax provision")),
    _item("net_income", "income", "Net income", ["NetIncomeLoss", "ProfitLoss"],
          flow="inflow",
          aliases=("net income", "net loss", "net earnings", "net profit",
                   "net income (loss)")),
    _item("eps_basic", "income", "Basic EPS", ["EarningsPerShareBasic"],
          unit="USD/shares", flow="inflow",
          aliases=("basic eps", "basic earnings per share", "basic loss per share",
                   "earnings per basic share", "earnings per share, basic")),
    _item("eps_diluted", "income", "Diluted EPS", ["EarningsPerShareDiluted"],
          unit="USD/shares", flow="inflow",
          aliases=("diluted eps", "diluted earnings per share", "diluted loss per share",
                   "earnings per diluted share", "earnings per share, diluted",
                   "diluted net income per share", "eps")),
    _item("shares_basic", "income", "Weighted average basic shares",
          ["WeightedAverageNumberOfSharesOutstandingBasic"], unit="shares",
          aliases=("basic shares", "weighted average basic shares",
                   "weighted-average basic shares", "basic weighted average shares")),
    _item("shares_diluted", "income", "Weighted average diluted shares",
          ["WeightedAverageNumberOfDilutedSharesOutstanding"], unit="shares",
          aliases=("diluted shares", "weighted average diluted shares",
                   "weighted-average diluted shares", "diluted weighted average shares",
                   "diluted share count", "share count")),
    # Banks and brokers report these instead of gross profit lines.
    _item("net_interest_income", "income", "Net interest income",
          ["InterestIncomeExpenseNet"], flow="inflow", optional=True,
          aliases=("net interest income", "net interest revenue")),
    _item("noninterest_expense", "income", "Non-interest expense",
          ["NoninterestExpense"], flow="expense", optional=True,
          aliases=("non-interest expense", "noninterest expense", "operating expenses")),
    _item("provision_for_credit_losses", "income", "Provision for credit losses",
          ["ProvisionForLoanLeaseAndOtherLosses", "ProvisionForCreditLosses"],
          flow="expense", optional=True,
          aliases=("provision for credit losses", "credit loss provision",
                   "provision for loan losses")),
    # --------------------------------------------------------- balance sheet --
    _item("cash", "balance", "Cash and cash equivalents",
          ["CashAndCashEquivalentsAtCarryingValue"], kind="instant", flow="inflow",
          aliases=("cash and cash equivalents", "cash and equivalents", "cash",
                   "cash balance")),
    _item("marketable_securities", "balance", "Marketable securities (current)",
          ["MarketableSecuritiesCurrent", "ShortTermInvestments",
           "AvailableForSaleSecuritiesDebtSecuritiesCurrent"], kind="instant",
          flow="inflow",
          aliases=("marketable securities", "current marketable securities",
                   "short-term investments", "short term investments")),
    # Apple, Alphabet, and Microsoft hold most of their securities beyond one
    # year; a cash pile read from the current line alone understates what
    # covers the debt. The two lines are summed by analytics when both exist.
    _item("marketable_securities_noncurrent", "balance", "Marketable securities (non-current)",
          ["MarketableSecuritiesNoncurrent", "LongTermInvestments",
           "AvailableForSaleSecuritiesDebtSecuritiesNoncurrent"], kind="instant",
          flow="inflow", optional=True,
          aliases=("non-current marketable securities", "noncurrent marketable securities",
                   "long-term marketable securities", "long-term investments",
                   "marketable securities (non-current)")),
    _item("receivables", "balance", "Accounts receivable",
          ["AccountsReceivableNetCurrent"], kind="instant",
          aliases=("accounts receivable", "receivables", "trade receivables")),
    _item("inventory", "balance", "Inventories", ["InventoryNet"], kind="instant",
          aliases=("inventories", "inventory")),
    _item("total_current_assets", "balance", "Total current assets", ["AssetsCurrent"],
          kind="instant", flow="inflow",
          aliases=("total current assets", "current assets")),
    _item("ppe_net", "balance", "Property, plant and equipment, net",
          ["PropertyPlantAndEquipmentNet"], kind="instant",
          aliases=("property, plant and equipment", "property and equipment",
                   "pp&e", "net pp&e", "property, plant and equipment, net")),
    _item("goodwill", "balance", "Goodwill", ["Goodwill"], kind="instant",
          aliases=("goodwill",)),
    _item("total_assets", "balance", "Total assets", ["Assets"], kind="instant",
          flow="inflow", spine=True, aliases=("total assets", "assets")),
    _item("accounts_payable", "balance", "Accounts payable", ["AccountsPayableCurrent"],
          kind="instant", aliases=("accounts payable", "payables")),
    _item("total_current_liabilities", "balance", "Total current liabilities",
          ["LiabilitiesCurrent"], kind="instant",
          aliases=("total current liabilities", "current liabilities")),
    _item("debt_current", "balance", "Current portion of debt",
          ["LongTermDebtCurrent", "DebtCurrent", "ShortTermBorrowings"], kind="instant",
          aliases=("current portion of debt", "current debt", "short-term debt",
                   "short-term borrowings", "current portion of long-term debt",
                   "current portion of term debt")),
    _item("commercial_paper", "balance", "Commercial paper", ["CommercialPaper"],
          kind="instant", aliases=("commercial paper",)),
    _item("long_term_debt", "balance", "Long-term debt",
          ["LongTermDebtNoncurrent", "LongTermDebt"], kind="instant",
          aliases=("long-term debt", "long term debt", "noncurrent debt",
                   "non-current debt", "term debt", "long-term borrowings")),
    _item("total_liabilities", "balance", "Total liabilities", ["Liabilities"],
          kind="instant", aliases=("total liabilities", "liabilities")),
    _item("stockholders_equity", "balance", "Shareholders' equity",
          ["StockholdersEquity",
           "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
          kind="instant", flow="inflow",
          aliases=("shareholders' equity", "shareholders’ equity", "stockholders' equity",
                   "stockholders’ equity", "shareholders equity", "stockholders equity",
                   "total equity", "equity", "book value")),
    _item("retained_earnings", "balance", "Retained earnings (accumulated deficit)",
          ["RetainedEarningsAccumulatedDeficit"], kind="instant",
          aliases=("retained earnings", "accumulated deficit")),
    # ---- lines the analytical review ties against; all optional.
    _item("liabilities_and_equity", "balance", "Total liabilities and equity",
          ["LiabilitiesAndStockholdersEquity"], kind="instant", optional=True,
          aliases=("total liabilities and equity", "liabilities and equity",
                   "total liabilities and shareholders' equity", "total liabilities and stockholders' equity")),
    _item("cash_and_restricted", "balance", "Cash, equivalents and restricted cash",
          ["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"], kind="instant", optional=True,
          aliases=("cash, cash equivalents and restricted cash", "cash and restricted cash",
                   "cash including restricted cash")),
    _item("deferred_revenue", "balance", "Deferred revenue (current)",
          ["ContractWithCustomerLiabilityCurrent", "DeferredRevenueCurrent"], kind="instant", optional=True,
          aliases=("deferred revenue", "contract liabilities", "unearned revenue", "customer deposits")),
    _item("intangibles", "balance", "Intangible assets, net",
          ["IntangibleAssetsNetExcludingGoodwill"], kind="instant", optional=True,
          aliases=("intangible assets", "intangibles", "acquired intangibles")),
    _item("lease_liabilities_noncurrent", "balance", "Operating lease liabilities (non-current)",
          ["OperatingLeaseLiabilityNoncurrent"], kind="instant", optional=True,
          aliases=("operating lease liabilities", "lease liabilities", "lease obligations")),
    _item("shares_outstanding", "balance", "Shares outstanding", ["CommonStockSharesOutstanding"],
          kind="instant", unit="shares", optional=True,
          aliases=("shares outstanding", "common shares outstanding", "share count outstanding")),
    # ----------------------------------------------------------- cash flow --
    _item("operating_cash_flow", "cash_flow", "Net cash from operating activities",
          ["NetCashProvidedByUsedInOperatingActivities"], flow="inflow", spine=True,
          aliases=("operating cash flow", "cash from operations",
                   "cash flow from operations", "net cash from operating activities",
                   "net cash provided by operating activities",
                   "cash flows from operating activities", "cash generated by operating activities",
                   "cash from operating activities", "operating cash flows")),
    _item("depreciation_amortization", "cash_flow", "Depreciation and amortization",
          ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization"],
          aliases=("depreciation and amortization", "d&a", "depreciation"), bridge="addback"),
    _item("share_based_compensation", "cash_flow", "Share-based compensation",
          ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
          flow="expense", bridge="addback",
          aliases=("share-based compensation", "stock-based compensation",
                   "share based compensation", "stock based compensation", "sbc")),
    # ---- operating cash flow reconciliation: the lines that explain why cash
    # from operations differs from net income and why it moved. Filed as the
    # change in the asset or liability; the bridge turns them into cash
    # effects. Optional: no filer tags every one.
    _item("deferred_taxes", "cash_flow", "Deferred income taxes",
          ["DeferredIncomeTaxExpenseBenefit", "DeferredIncomeTaxesAndTaxCredits"],
          optional=True, bridge="addback",
          aliases=("deferred income taxes", "deferred taxes", "deferred tax")),
    _item("other_noncash", "cash_flow", "Other non-cash items",
          ["OtherNoncashIncomeExpense", "OtherNoncashExpense", "OtherNoncashIncome"],
          optional=True, bridge="addback",
          aliases=("other non-cash items", "other noncash items", "other non-cash")),
    _item("provision_credit_losses", "cash_flow", "Provision for credit losses",
          ["ProvisionForDoubtfulAccounts", "ProvisionForLoanLossesExpensed",
           "ProvisionForLoanLeaseAndOtherLosses"], optional=True, bridge="addback",
          aliases=("provision for credit losses", "provision for doubtful accounts",
                   "credit loss provision", "loan loss provision")),
    _item("change_receivables", "cash_flow", "Change in receivables",
          ["IncreaseDecreaseInAccountsReceivable",
           "IncreaseDecreaseInAccountsReceivableAndOtherOperatingAssets",
           "IncreaseDecreaseInReceivables", "IncreaseDecreaseInOtherReceivables"],
          optional=True, bridge="asset_change",
          aliases=("change in receivables", "receivables", "accounts receivable",
                   "receivables timing", "collections")),
    _item("change_brokerage_receivables", "cash_flow", "Change in brokerage receivables",
          ["IncreaseDecreaseInBrokerageReceivables", "IncreaseDecreaseInReceivablesFromBrokersDealersAndClearingOrganizations"],
          optional=True, bridge="asset_change",
          aliases=("brokerage receivables", "receivables from users", "receivables from brokers",
                   "receivables from brokers, dealers and clearing organizations")),
    _item("change_inventories", "cash_flow", "Change in inventories",
          ["IncreaseDecreaseInInventories"], optional=True, bridge="asset_change",
          aliases=("change in inventories", "inventories", "inventory build", "inventory")),
    _item("change_securities_borrowed", "cash_flow", "Change in securities borrowed",
          ["IncreaseDecreaseInSecuritiesBorrowed"], optional=True, bridge="asset_change",
          aliases=("securities borrowed", "change in securities borrowed")),
    _item("change_other_operating_assets", "cash_flow", "Change in other operating assets",
          ["IncreaseDecreaseInOtherOperatingAssets", "IncreaseDecreaseInOtherCurrentAssets",
           "IncreaseDecreaseInPrepaidExpense", "IncreaseDecreaseInDepositOtherAssets",
           "IncreaseDecreaseInOtherNoncurrentAssets", "IncreaseDecreaseInPrepaidDeferredExpenseAndOtherAssets"],
          optional=True, bridge="asset_change",
          aliases=("other operating assets", "other current assets", "prepaid expenses",
                   "other assets")),
    _item("change_payables", "cash_flow", "Change in accounts payable",
          ["IncreaseDecreaseInAccountsPayable", "IncreaseDecreaseInAccountsPayableAndAccruedLiabilities"],
          optional=True, bridge="liability_change",
          aliases=("accounts payable", "change in accounts payable", "payables")),
    _item("change_payables_to_customers", "cash_flow", "Change in payables to customers",
          ["IncreaseDecreaseInPayablesToCustomers", "IncreaseDecreaseInPayablesToBrokerDealersAndClearingOrganizations"],
          optional=True, bridge="liability_change",
          aliases=("payables to customers", "payables to users", "customer payables",
                   "payables to brokers")),
    _item("change_securities_loaned", "cash_flow", "Change in securities loaned",
          ["IncreaseDecreaseInSecuritiesLoanedTransactions", "IncreaseDecreaseInSecuritiesLoaned"],
          optional=True, bridge="liability_change",
          aliases=("securities loaned", "change in securities loaned", "securities lending")),
    _item("change_accrued_liabilities", "cash_flow", "Change in accrued liabilities",
          ["IncreaseDecreaseInAccruedLiabilities",
           "IncreaseDecreaseInAccruedLiabilitiesAndOtherOperatingLiabilities",
           "IncreaseDecreaseInAccruedIncomeTaxesPayable"],
          optional=True, bridge="liability_change",
          aliases=("accrued liabilities", "accrued expenses", "accrued income taxes")),
    _item("change_other_operating_liabilities", "cash_flow", "Change in other operating liabilities",
          ["IncreaseDecreaseInOtherOperatingLiabilities", "IncreaseDecreaseInOtherCurrentLiabilities",
           "IncreaseDecreaseInOtherNoncurrentLiabilities"],
          optional=True, bridge="liability_change",
          aliases=("other operating liabilities", "other current liabilities", "other liabilities")),
    _item("change_deferred_revenue", "cash_flow", "Change in deferred revenue",
          ["IncreaseDecreaseInDeferredRevenue", "IncreaseDecreaseInContractWithCustomerLiability"],
          optional=True, bridge="liability_change",
          aliases=("deferred revenue", "contract liabilities", "unearned revenue")),
    _item("change_securities_lending_collateral", "cash_flow", "Change in securities lending collateral",
          ["IncreaseDecreaseInCollateralHeldUnderSecuritiesLending"], optional=True,
          bridge="liability_change",
          aliases=("securities lending collateral", "collateral held under securities lending")),
    _item("capex", "cash_flow", "Capital expenditures",
          ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
          flow="outflow",
          aliases=("capital expenditures", "capex", "capital expenditure", "capital spending",
                   "purchases of property, plant and equipment",
                   "purchases of property and equipment",
                   "payments to acquire property, plant and equipment",
                   "payments for acquisition of property, plant and equipment")),
    _item("acquisitions", "cash_flow", "Acquisitions, net of cash acquired",
          ["PaymentsToAcquireBusinessesNetOfCashAcquired"], flow="outflow",
          aliases=("acquisitions", "payments for acquisitions",
                   "acquisitions, net of cash acquired", "business acquisitions")),
    _item("investing_cash_flow", "cash_flow", "Net cash from investing activities",
          ["NetCashProvidedByUsedInInvestingActivities"],
          aliases=("investing cash flow", "net cash from investing activities",
                   "net cash used in investing activities", "cash used in investing activities",
                   "cash flows from investing activities", "investing activities")),
    _item("debt_issued", "cash_flow", "Proceeds from debt issuance",
          ["ProceedsFromIssuanceOfLongTermDebt"], flow="inflow",
          aliases=("proceeds from debt", "debt issuance", "proceeds from issuance of debt",
                   "proceeds from issuance of long-term debt", "debt issued")),
    _item("debt_repaid", "cash_flow", "Repayments of debt", ["RepaymentsOfLongTermDebt"],
          flow="outflow",
          aliases=("repayments of debt", "debt repayments", "repayments of long-term debt",
                   "debt repaid", "repayment of term debt")),
    _item("dividends_paid", "cash_flow", "Dividends paid",
          ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"], flow="outflow",
          aliases=("dividends paid", "dividends", "payments of dividends",
                   "dividend payments", "cash dividends")),
    _item("share_repurchases", "cash_flow", "Share repurchases",
          ["PaymentsForRepurchaseOfCommonStock"], flow="outflow",
          aliases=("share repurchases", "buybacks", "repurchases of common stock",
                   "stock repurchases", "share buybacks", "repurchases", "buyback")),
    _item("fx_effect", "cash_flow", "Effect of exchange rates on cash",
          ["EffectOfExchangeRateOnCashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
           "EffectOfExchangeRateOnCashAndCashEquivalents"], optional=True,
          aliases=("effect of exchange rates", "exchange rate effect", "currency effect on cash",
                   "fx effect")),
    _item("cash_change_total", "cash_flow", "Net change in cash, equivalents and restricted cash",
          ["CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsPeriodIncreaseDecreaseIncludingExchangeRateEffect",
           "CashAndCashEquivalentsPeriodIncreaseDecrease"], optional=True,
          aliases=("net change in cash", "change in cash", "net increase in cash", "net decrease in cash",
                   "cash increased", "cash decreased")),
    _item("interest_paid", "cash_flow", "Interest paid", ["InterestPaidNet", "InterestPaid"],
          flow="outflow", optional=True, aliases=("interest paid", "cash interest")),
    _item("income_taxes_paid", "cash_flow", "Income taxes paid", ["IncomeTaxesPaidNet", "IncomeTaxesPaid"],
          flow="outflow", optional=True, aliases=("income taxes paid", "cash taxes", "taxes paid")),
    _item("financing_cash_flow", "cash_flow", "Net cash from financing activities",
          ["NetCashProvidedByUsedInFinancingActivities"],
          aliases=("financing cash flow", "net cash from financing activities",
                   "net cash used in financing activities", "cash used in financing activities",
                   "cash flows from financing activities", "financing activities")),
)
LINE_ITEMS_BY_KEY: dict[str, LineItem] = {item.key: item for item in LINE_ITEMS}


def line_item(key: str) -> LineItem:
    return LINE_ITEMS_BY_KEY[key]


def items_for(statement: str) -> list[LineItem]:
    return [item for item in LINE_ITEMS if item.statement == statement]


def statements_for(scope: str | list[str] | None) -> list[str]:
    """Resolve "all", one statement, or a list to the canonical order."""
    if not scope or scope == "all" or scope == ["all"]:
        return list(STATEMENTS)
    wanted = {scope} if isinstance(scope, str) else set(scope)
    return [statement for statement in STATEMENTS if statement in wanted] or list(STATEMENTS)


def line_concepts(item: LineItem) -> tuple[str, ...]:
    """Every concept a cell of this line may carry: the primary tier, then the
    fallback tier."""
    return item.concepts + item.fallback_concepts


def _scoped_items(statements: list[str]) -> list[LineItem]:
    # Revenue is always read: it names the fiscal year for every statement.
    return [item for item in LINE_ITEMS if item.statement in statements or item.key == "revenue"]


def statement_concepts(statements: list[str]) -> list[str]:
    """The primary concepts to read for these statements."""
    return sorted({concept for item in _scoped_items(statements) for concept in item.concepts})


def fallback_concepts_for(statements: list[str], rows: list[dict]) -> list[str]:
    """The fallback concepts to read next: those of every line in scope whose
    primary concepts have no row among `rows` (see `resolve_line`)."""
    return sorted({concept for item in _scoped_items(statements)
                   if resolve_line(item, rows) is not item
                   for concept in item.fallback_concepts})


# --------------------------------------------------------------- pure logic --

def period_key(kind: str, end: date) -> str:
    return f"{'Q' if kind == 'quarter' else 'FY'}:{end.isoformat()}"


def period_label(kind: str, end: date, year_end_month: int) -> str:
    """Legacy/synthetic year-ending label; live names require fiscal identity."""
    fiscal_year, quarter = fiscal.fiscal_label(end, year_end_month)
    return f"FY{fiscal_year}" if kind == "annual" else f"Q{quarter} {fiscal_year}"


def _days(row: dict) -> int | None:
    if row.get("start_date") is None:
        return None
    return (row["end_date"] - row["start_date"]).days


def _bucket(row: dict) -> str | None:
    """quarter, half, nine, annual, or instant; None for other durations.

    The bounds are facts.PERIOD_BUCKET_DAYS, which the 8-K admission test
    (facts.admitted_restatements) also reads, so both agree on a period."""
    return period_bucket(row.get("start_date"), row["end_date"])


def resolve_line(item: LineItem, rows: list[dict]) -> LineItem:
    """The line as this company's rows are read: its primary concepts, or its
    fallback concepts alone when no row of any primary concept exists.

    The test is company-level, over every row read (any unit, duration or
    date), never per period, so one tier supplies all of the line's columns."""
    if not item.fallback_concepts:
        return item
    if any(row["concept"] in item.concepts for row in rows):
        return item
    return replace(item, concepts=item.fallback_concepts)


def _rows_for(item: LineItem, rows: list[dict]) -> dict[str, list[dict]]:
    """Split one line item's raw rows by period bucket, in its unit."""
    mine = [row for row in rows
            if row["concept"] in item.concepts and row["unit"] == item.unit]
    buckets: dict[str, list[dict]] = {"quarter": [], "half": [], "nine": [],
                                      "annual": [], "instant": []}
    for row in mine:
        bucket = _bucket(row)
        if bucket:
            buckets[bucket].append(row)
    return buckets


def _difference(longer: dict, shorter: dict) -> dict | None:
    """The quarter between two nested year-to-date rows, as a derived row."""
    if earnings.is_earnings(longer) or earnings.is_earnings(shorter):
        if not earnings.compatible_earnings([longer, shorter]):
            return None
    return {"concept": longer["concept"], "val": longer["val"] - shorter["val"],
            "start_date": shorter["end_date"] + timedelta(days=1),
            "end_date": longer["end_date"], "frame": None,
            "form": longer.get("form"), "filed": longer.get("filed"),
            "accession": longer.get("accession"), "primary_doc": longer.get("primary_doc"),
            "derivation_sources": [
                {"concept": source.get("concept"), "value": source.get("val"),
                 "start": str(source.get("start_date") or ""),
                 "end": str(source.get("end_date") or ""), "form": source.get("form"),
                 "filed": source.get("filed"), "accession": source.get("accession"),
                 "primary_doc": source.get("primary_doc")}
                for source in (longer, shorter)],
            "derived": True, "derived_from": "year_to_date"}


def derive_ytd_quarters(quarters: list[dict], halves: list[dict],
                        nines: list[dict]) -> list[dict]:
    """Q2 = six months − Q1 and Q3 = nine months − six months, for rows
    that start on the same day (the same fiscal year). Cash flow statements
    in 10-Qs report only year-to-date amounts, so without this a cash flow
    line has one quarter per year."""
    out = list(quarters)
    known_ends = {row["end_date"] for row in out}
    for half in halves:
        first = next((q for q in out if q.get("start_date") == half["start_date"]
                      and q["end_date"] < half["end_date"]), None)
        if first is None or half["end_date"] in known_ends:
            continue
        quarter = _difference(half, first)
        # Valid aggregate buckets do not guarantee a valid residual quarter.
        if quarter is None or _bucket(quarter) != "quarter":
            continue
        out.append(quarter)
        known_ends.add(half["end_date"])
    for nine in nines:
        half = next((h for h in halves if h.get("start_date") == nine["start_date"]
                     and h["end_date"] < nine["end_date"]), None)
        if half is None or nine["end_date"] in known_ends:
            continue
        quarter = _difference(nine, half)
        if quarter is None or _bucket(quarter) != "quarter":
            continue
        out.append(quarter)
        known_ends.add(nine["end_date"])
    out.sort(key=lambda row: row["end_date"], reverse=True)
    return out


def canonical_series(item: LineItem, rows: list[dict]) -> dict[str, list[dict]]:
    """Canonical rows per bucket, newest first, with the quarters a filer
    never reports as quarters derived from year-to-date and annual rows.

    ``withheld`` lists the fourth quarters derive_q4 withholds because the
    year was restated after its quarters were filed (each with its end, start,
    the annual and original rows and the three quarters). They are not
    recovered from another derivation; the statement keeps their column and
    explains the empty cell."""
    if item.key == 'net_income' and len(item.concepts) > 1:
        # Derive each reported attribution independently before preserving the
        # established alias preference for directly filed or valid derived levels.
        from dataclasses import replace
        variants = [canonical_series(replace(item, concepts=(name,)), rows) for name in item.concepts]
        merged = {period: pick_canonical([row for series in variants for row in series[period]], list(item.concepts))
                  for period in ('quarter', 'annual')}
        ends = {row["end_date"] for row in merged["quarter"]}
        withheld: dict = {}
        for series in variants:
            for entry in series["withheld"]:
                if entry["end_date"] not in ends:
                    withheld.setdefault(entry["end_date"], entry)
        return {**merged, "withheld": list(withheld.values())}
    buckets = _rows_for(item, rows)
    concepts = list(item.concepts)
    if item.kind == "instant":
        return {"quarter": pick_canonical(buckets["instant"], concepts), "annual": [], "withheld": []}
    # EPS and weighted-average shares are not additive across periods. The
    # former blanket subtraction produced negative Q4 share counts and EPS
    # with the wrong denominator. Keep only directly filed values for them.
    if item.unit != "USD":
        return {"quarter": pick_canonical(buckets["quarter"], concepts),
                "annual": pick_canonical(buckets["annual"], concepts), "withheld": []}
    quarters = derive_ytd_quarters(
        pick_canonical(buckets["quarter"], concepts),
        pick_canonical(buckets["half"], concepts),
        pick_canonical(buckets["nine"], concepts))
    annuals = pick_canonical(buckets["annual"], concepts)
    known_ends = {row["end_date"] for row in quarters}
    restated: list[dict] = []
    for annual in annuals:
        original = original_annual(annual, buckets["annual"])
        q4 = derive_q4(annual, quarters, original)
        if q4 is None and annual["end_date"] not in known_ends:
            conflict = q4_restatement_conflict(annual, quarters, original)
            if conflict is not None:
                restated.append({"end_date": annual["end_date"], "start_date": conflict[1],
                                 "annual": annual, "original": original, "quarters": conflict[0]})
                continue
        if q4 is None and item.key == 'net_income':
            nine = next((row for row in pick_canonical(buckets['nine'], concepts)
                         if row['start_date'] == annual['start_date'] and row['end_date'] < annual['end_date']), None)
            residual = _difference(annual, nine) if nine is not None else None
            if residual is not None and _bucket(residual) == 'quarter':
                q4 = residual
        if q4 and q4["end_date"] not in known_ends:
            quarters.append(q4)
            known_ends.add(q4["end_date"])
    quarters.sort(key=lambda row: row["end_date"], reverse=True)
    return {"quarter": quarters, "annual": annuals, "withheld": restated}


def infer_year_end_month(annual_rows: list[dict], fallback: int = 12) -> int:
    """The month a filer's fiscal year ends, read from its annual periods."""
    months = Counter(fiscal.nominal_year_month(row["end_date"])[1] for row in annual_rows)
    return months.most_common(1)[0][0] if months else fallback


def spine_periods(series: dict[str, list[dict]], kind: str, horizon: Horizon,
                  year_end_month: int, fiscal_identities: dict | None = None) -> list[dict]:
    """The statement's columns: last N quarter ends, then last M year ends,
    each oldest to newest. For instant lines the year ends are the quarter
    ends that close a fiscal year."""
    # A fourth quarter withheld for a restated year keeps its column, so the
    # statement shows the period and explains the empty cell rather than
    # shifting every line's columns by a quarter.
    quarter_rows = sorted([*series["quarter"], *series.get("withheld", [])],
                          key=lambda row: row["end_date"], reverse=True)[:horizon.quarters]
    if kind == "instant" and fiscal_identities is not None:
        # An instant has no annual duration. Only a proven annual filing end
        # promotes it to the annual spine; today's calendar cannot name history.
        annual_rows = [row for row in series["quarter"]
                       if fiscal_identities.get(row["end_date"].isoformat(), {}).get(
                           "period_kind") == "annual"][:horizon.years]
    elif kind == "instant":
        # Preserve the explicit legacy/synthetic fixture convention.
        annual_rows = [row for row in series["quarter"]
                       if fiscal.fiscal_label(row["end_date"], year_end_month)[1] == 4
                       ][:horizon.years]
    else:
        annual_rows = series["annual"][:horizon.years]
    periods = []
    for period_kind, chosen in (("quarter", quarter_rows), ("annual", annual_rows)):
        for row in sorted(chosen, key=lambda r: r["end_date"]):
            periods.append({
                "key": period_key(period_kind, row["end_date"]),
                "kind": period_kind,
                "end": row["end_date"].isoformat(),
                "start": row["start_date"].isoformat() if row.get("start_date") else None,
                "label": (period_label(period_kind, row["end_date"], year_end_month)
                          if fiscal_identities is None else fiscal_identity.label(
                              period_kind, row["end_date"], fiscal_identities)),
            })
            identity = (fiscal_identities or {}).get(row["end_date"].isoformat())
            if identity and (period_kind == "quarter" or identity["period_kind"] == "annual"):
                periods[-1]["fiscal_identity"] = identity
    return periods


def _cell(row: dict, unit: str) -> dict | None:
    if row.get('derived') and earnings.is_earnings(row) and earnings.source_earnings_scope(row) not in earnings.KNOWN:
        return None
    return {
        **earnings.earnings_metadata(row),
        "value": float(row["val"]),
        "unit": unit,
        "concept": row.get("concept"),
        "start": row["start_date"].isoformat() if row.get("start_date") else "",
        "end": row["end_date"].isoformat(),
        "frame": row.get("frame"),
        "form": row.get("form"),
        "filed": row["filed"].isoformat() if row.get("filed") else "",
        "accession": row.get("accession"),
        "primary_doc": row.get("primary_doc"),
        "derived": bool(row.get("derived")),
        "derived_from": (row.get("derived_from") or "annual") if row.get("derived") else None,
        # Source rows keep dates as ISO strings so a cell survives JSON
        # serialization into graph state and the query log unchanged.
        "derivation_sources": [
            {key: (value.isoformat() if hasattr(value, "isoformat") else value)
             for key, value in source.items()}
            for source in row.get("derivation_sources", [])],
    }


def fill_line(item: LineItem, series: dict[str, list[dict]], periods: list[dict]) -> dict:
    """One statement line: a cell per column, None where nothing is tagged."""
    by_bucket = {
        "quarter": {row["end_date"].isoformat(): row for row in series["quarter"]},
        "annual": {row["end_date"].isoformat(): row for row in series["annual"]},
    }
    cells: dict[str, dict | None] = {}
    for period in periods:
        if item.kind == "instant":
            row = by_bucket["quarter"].get(period["end"])
        else:
            row = by_bucket[period["kind"]].get(period["end"])
        cells[period["key"]] = _cell(row, item.unit) if row else None
    reasons = ({period['key']: 'No directly filed or same-attribution earnings derivation is available for this period.'
                for period in periods if cells[period['key']] is None} if item.key == 'net_income' else {})
    withheld = {entry["end_date"].isoformat(): entry for entry in series.get("withheld", [])}
    for period in periods:
        entry = withheld.get(period["end"]) if period["kind"] == "quarter" else None
        if entry is not None and cells[period["key"]] is None:
            reasons[period["key"]] = restated_q4_note(item.label, period["label"], entry["annual"],
                                                      entry["original"], entry["quarters"], item.unit)
    return {"key": item.key, "label": item.label, "unit": item.unit,
            "kind": item.kind, "flow": item.flow,
            "tagged": any(cell is not None for cell in cells.values()),
            "cells": cells,
            **({'missing_reasons': reasons} if reasons or item.key == 'net_income' else {})}


def restatements(item: LineItem, rows: list[dict], periods: list[dict],
                 tolerance: float = 0.005) -> list[dict]:
    """Periods where later filings carry a materially different value."""
    buckets = _rows_for(item, rows)
    wanted = {period["end"]: period["key"] for period in periods}
    flags = []
    pool = buckets["instant"] if item.kind == "instant" else buckets["quarter"] + buckets["annual"]
    # A restatement is the same concept carrying a different value in a
    # later filing. Two alias concepts with different values on the same day
    # (NonoperatingIncomeExpense beside OtherNonoperatingIncomeExpense) are
    # two disclosures, not a restatement.
    by_end: dict[tuple[str, str | None, str], list[dict]] = {}
    for row in pool:
        key = (row["end_date"].isoformat(), _bucket(row), str(row.get("concept")))
        by_end.setdefault(key, []).append(row)
    for (end, bucket, _concept), group in by_end.items():
        if end not in wanted:
            continue
        if item.kind != "instant" and (
                (bucket == "quarter") != wanted[end].startswith("Q:")):
            continue
        values = sorted({float(row["val"]) for row in group})
        filed_dates = {row.get("filed") for row in group}
        if len(values) < 2 or len(filed_dates) < 2:
            continue
        spread = max(abs(values[-1] - values[0]), 0.0)
        if spread <= tolerance * max(abs(values[-1]), 1.0):
            continue
        flags.append({
            "line": item.key, "period": wanted[end],
            "values": sorted(({"value": float(row["val"]),
                               "filed": row["filed"].isoformat() if row.get("filed") else "",
                               "accession": row.get("accession")} for row in group),
                             key=lambda entry: entry["filed"]),
        })
    return flags


def unit_changes(item: LineItem, rows: list[dict]) -> list[str]:
    units = sorted({row["unit"] for row in rows if row["concept"] in item.concepts})
    return [unit for unit in units if unit != item.unit]


def filed_after(item: LineItem, rows: list[dict], last_end: str | None) -> bool:
    """Whether the filer reports this line, in its unit, for a period that ends
    after the statement's latest column (for any period when there is none).

    Such a line is not shown because the spine has no column there, not
    because the filer leaves it untagged."""
    buckets = _rows_for(item, rows)
    pool = (buckets["instant"] if item.kind == "instant"
            else buckets["quarter"] + buckets["half"] + buckets["nine"] + buckets["annual"])
    return any(last_end is None or row["end_date"].isoformat() > last_end for row in pool)


def quality_flags(statement: str, lines: list[dict], periods: list[dict],
                  items: list[LineItem], rows: list[dict], withheld: list[dict] = ()) -> dict:
    """``withheld`` (withheld_quarter_flags) are filed quarters whose derived
    fourth quarter is withheld; they are not reported as missing."""
    quarter_keys = [period["key"] for period in periods if period["kind"] == "quarter"]
    withheld_keys = {(entry["line"], entry["period"]) for entry in withheld}
    flags: dict[str, list] = {"not_tagged": [], "missing_quarters": [],
                              "restatements": [], "unit_changes": [], "derived_quarters": []}
    by_key = {item.key: item for item in items}
    last_end = max((period["end"] for period in periods), default=None)
    unshown: list[str] = []
    for line in lines:
        item = by_key[line["key"]]
        if not line["tagged"]:
            flags["not_tagged"].append(line["key"])
            if filed_after(item, rows, last_end):
                unshown.append(line["key"])
            continue
        missing = [key for key in quarter_keys if line["cells"].get(key) is None
                   and (line["key"], key) not in withheld_keys]
        if missing and len(missing) < len(quarter_keys):
            flags["missing_quarters"].append({"line": line["key"], "periods": missing})
        for key, cell in line["cells"].items():
            if cell and cell.get("derived"):
                flags["derived_quarters"].append(
                    {"line": line["key"], "period": key, "from": cell.get("derived_from")})
        flags["restatements"].extend(restatements(item, rows, periods))
        other_units = unit_changes(item, rows)
        if other_units:
            flags["unit_changes"].append({"line": line["key"], "units": other_units})
    # A subset of not_tagged: lines the filer does report, for periods the
    # columns do not reach. The key is present only when the list is not
    # empty, so a statement whose spine covers the filer's periods keeps the
    # shape recorded in the calculation goldens.
    if unshown:
        flags["filed_after_columns"] = unshown
    return flags


def build_from_rows(rows: list[dict], statement: str, horizon: Horizon = Horizon(),
                    *, cik: int | None = None, year_end_month: int | None = None,
                    fiscal_identities: dict | None = None) -> dict:
    """Build a statement without I/O. None retains legacy/synthetic labels;
    an explicit identity map (including empty) requires proven live names."""
    items = [resolve_line(item, rows) for item in items_for(statement)]
    spine = next(item for item in items if item.spine)
    spine_series = canonical_series(spine, rows)
    if year_end_month is None:
        income_spine = canonical_series(resolve_line(line_item("revenue"), rows), rows)
        year_end_month = infer_year_end_month(
            income_spine["annual"] or spine_series["annual"])
    periods = spine_periods(spine_series, spine.kind, horizon, year_end_month,
                           fiscal_identities)
    lines = []
    withheld: list[dict] = []
    for item in items:
        series = spine_series if item is spine else canonical_series(item, rows)
        lines.append(fill_line(item, series, periods))
        withheld.extend(withheld_quarter_flags(item, series, periods, lines[-1]))
    flags = quality_flags(statement, lines, periods, items, rows, withheld)
    # Present only when a column's fourth quarter is withheld, so statements
    # without one keep the shape recorded in the calculation goldens.
    if withheld:
        flags["withheld_quarters"] = withheld
    return {
        "statement": statement,
        "label": STATEMENT_LABELS[statement],
        "cik": cik,
        "year_end_month": year_end_month,
        "fiscal_identities": fiscal_identities,
        "periods": periods,
        "lines": lines,
        "flags": flags,
    }


def withheld_quarter_flags(item: LineItem, series: dict[str, list[dict]], periods: list[dict],
                           line: dict) -> list[dict]:
    """The line's columns whose fourth quarter is withheld because the year
    was restated after its quarters, with the year's, the original's and the
    quarters' filings."""
    def source(row: dict) -> dict:
        filed = row.get("filed")
        return {"value": float(row["val"]), "accession": row.get("accession"), "form": row.get("form"),
                "filed": filed.isoformat() if hasattr(filed, "isoformat") else (filed or "")}
    entries = {entry["end_date"].isoformat(): entry for entry in series.get("withheld", [])}
    return [{"line": item.key, "period": period["key"],
             "annual": source(entries[period["end"]]["annual"]),
             "original": source(entries[period["end"]]["original"]),
             "quarters": [source(quarter) for quarter in entries[period["end"]]["quarters"]],
             "note": line["missing_reasons"][period["key"]]}
            for period in periods
            if period["kind"] == "quarter" and period["end"] in entries
            and line["cells"].get(period["key"]) is None]


def number_cells(tables: dict[str, dict], start: int = 1) -> list[dict]:
    """Assign evidence ids (F1, F2, ...) to every tagged cell in a stable
    order (statement, line, oldest period first) and return them flat."""
    numbered = []
    counter = start
    for statement in STATEMENTS:
        table = tables.get(statement)
        if not table:
            continue
        for line in table["lines"]:
            for period in table["periods"]:
                cell = line["cells"].get(period["key"])
                if cell is None:
                    continue
                cell["evidence_id"] = f"F{counter}"
                counter += 1
                numbered.append({"statement": statement, "line": line["key"],
                                 "label": line["label"], "unit": line["unit"],
                                 "period": period, "cell": cell})
    return numbered


# ------------------------------------------------------------------ queries --

def fetch_rows(conn: psycopg.Connection, cik: int, concepts: list[str],
               *, end_before: date | None = None, since: date | None = None,
               memo: dict | None = None) -> list[dict]:
    """Every us-gaap row for the concepts, all units and durations, so the
    builder can pick canonical values and still see restatements. Only rows
    filed in a periodic report, and 8-K rows that restate a period the
    issuer's periodic reports cover (facts.keep_issuer_rows), are read: a
    proxy statement's tags, or another entity's statements in an 8-K, never
    become a cell, a restatement, a year-end inference or a reason to switch
    a line's concept tier."""
    since = since or (date.today() - timedelta(days=_LOOKBACK_DAYS))
    params: list[Any] = [cik, concepts, since]
    clause = ""
    if end_before:
        clause = " and f.end_date <= %s"
        params.append(end_before)
    with conn.cursor() as cursor:
        cursor.execute(
            f"""select f.concept, f.unit, f.val, f.start_date, f.end_date, f.frame,
                       f.form, f.filed, f.accession, fi.primary_doc
                from facts f
                left join filings fi on fi.accession = f.accession
                where f.cik = %s and f.taxonomy = 'us-gaap'
                  and f.concept = any(%s) and f.end_date >= %s {clause}
                  and {candidate_form_sql("f")}
                order by f.end_date desc, f.filed desc nulls last""", params)
        columns = [column.name for column in cursor.description]
        rows = keep_issuer_rows(conn, cik, [dict(zip(columns, row)) for row in cursor.fetchall()], memo=memo)
    for row in rows:
        row["val"] = float(row["val"])
    return rows


def fetch_statement_rows(conn: psycopg.Connection, cik: int, statements: list[str],
                         *, end_before: date | None = None, since: date | None = None) -> list[dict]:
    """The rows the builder reads. The primary concepts come in one query; a
    line's fallback concepts are read in a second query only when the first
    holds no row of that line's primary concepts. The first query does not
    depend on the fallback tier, so a company that files a primary concept
    reads exactly the rows, in the same order, it read before the tier existed."""
    memo: dict = {}
    rows = fetch_rows(conn, cik, statement_concepts(statements), end_before=end_before, since=since, memo=memo)
    fallback = fallback_concepts_for(statements, rows)
    if fallback:
        rows += fetch_rows(conn, cik, fallback, end_before=end_before, since=since, memo=memo)
    return rows


def build_statements(conn: psycopg.Connection, cik: int, statements: list[str],
                     horizon: Horizon = Horizon(), *, year_end_month: int | None = None,
                     end_before: date | None = None) -> dict[str, dict]:
    """Build statements with one values query (two when a line falls back to
    its second concept tier) and one bounded identity query."""
    wanted = statements_for(statements)
    rows = fetch_statement_rows(conn, cik, wanted, end_before=end_before)
    identities = fiscal_identity.load_identities(conn, cik, end_before=end_before)
    return {statement: build_from_rows(rows, statement, horizon, cik=cik,
                                       year_end_month=year_end_month,
                                       fiscal_identities=identities)
            for statement in wanted}


def build_statement(conn: psycopg.Connection, cik: int, statement: str,
                    horizon: Horizon = Horizon(), *, year_end_month: int | None = None,
                    end_before: date | None = None) -> dict:
    return build_statements(conn, cik, [statement], horizon,
                            year_end_month=year_end_month, end_before=end_before)[statement]
