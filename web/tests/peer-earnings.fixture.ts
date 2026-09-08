import type { CompanyMetricsOut } from "../src/features/company-metrics/models";
import type { EarningsContext, EarningsScope } from "../src/features/financials/earningsMeaning";
import { metricBatch } from "./metric-comparison.fixture";

const labels: Record<string, string> = { parent: "net income attributable to parent", consolidated: "consolidated net income including noncontrolling interests", common_stockholders: "net income available to common stockholders" };
export function peerContext(scope: EarningsScope, cash = false): EarningsContext {
  return { scope, role: cash ? "denominator" : "numerator", label: labels[scope], note: cash
    ? "Operating cash flow covers the consolidated entity; the earnings denominator retains its own attribution. No ownership adjustment is inferred."
    : "The earnings numerator follows its recorded US GAAP attribution concept; the issuer’s original row label remains separate." };
}

/** Deliberately generated, source-complete synthetic observations. Their small
 * values exercise membership and retention, not actual company performance. */
export function earningsBatch(scope: EarningsScope = "parent", peers: { ticker: string; cik: number; value: number; scope: EarningsScope }[] = [], key = "net_margin"): CompanyMetricsOut {
  const data = metricBatch(peers), cash = key === "cash_conv", row = data.rows[0];
  row.key = key; row.label = cash ? "Cash conversion" : "Net margin";
  row.definition = "Synthetic source-complete earnings comparison."; row.display = cash ? "multiple" : "percent";
  const qualify = (bundle: CompanyMetricsOut["bundle"], basis: EarningsScope) => {
    const context = peerContext(basis, cash), sources = bundle.citations, root = sources[0];
    for (const source of sources) {
      source.start_date = "2026-04-01";
      source.evidence_span = { ...source.evidence_span, start_date: source.start_date, period_end: source.period_end };
    }
    root.formula = cash ? "Operating cash flow ÷ earnings" : "Earnings ÷ revenue";
    root.earnings_context = context;
    root.evidence_span = { ...root.evidence_span, kind: "derived_fact", op: "ratio", earnings_context: context };
    const income = sources[cash ? 2 : 1], other = sources[cash ? 1 : 2];
    income.earnings_scope = basis; income.earnings_scope_basis = "us_gaap_concept";
    income.evidence_span = { ...income.evidence_span, concept: basis === "parent" ? "NetIncomeLoss" : basis === "consolidated" ? "ProfitLoss" : "NetIncomeLossAvailableToCommonStockholdersBasic" };
    other.evidence_span = { ...other.evidence_span, concept: cash ? "NetCashProvidedByUsedInOperatingActivities" : "Revenues" };
    return context;
  };
  row.latest.earnings_context = qualify(data.bundle, scope);
  row.latest.period_start = "2026-04-01";
  row.median!.earnings_context = row.latest.earnings_context;
  for (const member of row.median!.members) member.earnings_context = qualify(member.bundle, peers.find((peer) => peer.ticker === member.ticker)!.scope);
  return data;
}
