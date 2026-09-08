import type { Citation } from "../../api/answers";
import { citationInputs, conflictingCitationFields } from "../chat/printReferences";
import { earningsMeaning, type EarningsContext, type EarningsResolver } from "../financials/earningsMeaning";

const object = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));
const concept = (value: unknown) => typeof value === "string" && (!value.includes(":") || value.startsWith("us-gaap:")) ? value.replace(/^us-gaap:/, "") : "";
const dates = (row: Record<string, unknown>) => {
  const span = object(row.evidence_span) ? row.evidence_span : {};
  return { start: row.start_date ?? row.period_start ?? span.start_date, end: row.period_end ?? span.period_end };
};
const day = (value: unknown): value is string => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)
  && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;
const close = (value: number, expected: number) => Number.isFinite(expected) && Math.abs(value - expected) <= Math.max(1e-9, 1e-9 * Math.max(Math.abs(value), Math.abs(expected)));
const nextDay = (left: unknown, right: unknown) => day(left) && day(right) && Date.parse(left) + 86_400_000 === Date.parse(right);
export const earningsComparisonMetric = (key: string) => ["net_margin", "net_margin_period", "cash_conv", "cash_conversion", "roe"].includes(key);
export const SELECTED_EARNINGS_UNASSESSED = "Comparison unassessed: the selected company’s complete source-supported earnings basis is unavailable.";

/** Require the actual ordered graph, not a peer pool's labels, to authorize
 * sharing an earnings-based statistic. These checks do not refetch a source. */
export function comparableEarningsContext(key: string, value: unknown, resolve: EarningsResolver): EarningsContext | null {
  if (!earningsComparisonMetric(key) || !object(value)) return null;
  const root = typeof value.evidence_id === "string" ? resolve(value.evidence_id) : value;
  if (!object(root) || typeof root.value !== "number" || !Number.isFinite(root.value) || root.unit !== "ratio"
    || typeof root.ticker !== "string" || !root.ticker || typeof root.cik !== "number" || !Number.isSafeInteger(root.cik) || root.cik <= 0
    || typeof value.value !== "number" || value.value !== root.value || conflictingCitationFields(root as Citation)) return null;
  const meaning = earningsMeaning(value, resolve), context = meaning.context;
  const cash = key === "cash_conv" || key === "cash_conversion";
  if (!context || meaning.warnings.length || context.role !== (cash ? "denominator" : "numerator")) return null;
  const inputs = citationInputs(root as Citation), span = object(root.evidence_span) ? root.evidence_span : {};
  if ((root.op ?? span.op) !== (key === "roe" ? "ratio_to_avg" : "ratio") || inputs.length !== (key === "roe" ? 3 : 2)) return null;
  let visited = 0;
  const leaves = (id: string, seen = new Set<string>()): string[] | null => {
    const source = resolve(id);
    if (++visited > 512 || seen.has(id) || !object(source) || conflictingCitationFields(source as Citation)
      || typeof source.value !== "number" || !Number.isFinite(source.value) || source.unit !== "USD"
      || source.ticker !== root.ticker || source.cik !== root.cik) return null;
    const children = citationInputs(source as Citation), ownSpan = object(source.evidence_span) ? source.evidence_span : {};
    if ([source.taxonomy, ownSpan.taxonomy, source.namespace, ownSpan.namespace].some((name) => name != null && name !== "us-gaap")) return null;
    if (!children.length) {
      if (source.derived === true || ownSpan.kind === "derived_fact") return null;
      return [concept(source.concept ?? ownSpan.concept)];
    }
    const next = new Set(seen).add(id), concepts = children.map((child) => leaves(child, next));
    if (concepts.some((group) => group === null) || children.length < 2 || children.length > 4) return null;
    const parts = children.map((child) => resolve(child) as Record<string, unknown>), periods = parts.map(dates), own = dates(source);
    if (![own, ...periods].every((period) => day(period.start) && day(period.end) && period.start <= period.end)) return null;
    const operation = source.op ?? ownSpan.op, removed = periods.slice(1);
    const contiguous = (periods: ReturnType<typeof dates>[]) => periods.every((period, index) => !index || nextDay(periods[index - 1].end, period.start));
    // A numerically edited but structurally intact source graph must not gain
    // admission. Also prove the recorded sum or removed cumulative prefix.
    if (operation === "sum") {
      if (!contiguous(periods) || own.start !== periods[0].start || own.end !== periods.at(-1)!.end
        || !close(source.value, parts.reduce((sum, part) => sum + Number(part.value), 0))) return null;
    } else if (operation === "subtract" || operation === "diff") {
      if (!contiguous(removed) || removed[0].start !== periods[0].start || !nextDay(removed.at(-1)!.end, own.start)
        || own.end !== periods[0].end || !close(source.value, Number(parts[0].value) - parts.slice(1).reduce((sum, part) => sum + Number(part.value), 0))) return null;
    } else return null;
    return concepts.flat() as string[];
  };
  // Verify both original branches, including all inputs of a derived quarter.
  if (inputs.some((id) => leaves(id) === null)) return null;
  const other = resolve(inputs[cash ? 0 : 1]);
  if (!object(other)) return null;
  const allowed = cash ? ["NetCashProvidedByUsedInOperatingActivities"] : key === "roe"
    ? ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "CommonStockholdersEquity"]
    : ["RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "Revenues", "SalesRevenueNet", "RevenuesNetOfInterestExpense"];
  const otherConcepts = leaves(inputs[cash ? 0 : 1]);
  if (!otherConcepts?.length || otherConcepts.some((name) => !allowed.includes(name))) return null;
  const denominator = cash ? resolve(inputs[1]) : key === "roe" ? null : other;
  if (denominator && (!object(denominator) || typeof denominator.value !== "number" || denominator.value <= 0)) return null;
  const parts = inputs.map((id) => resolve(id) as Record<string, unknown>);
  const expected = Number(parts[0].value) / (key === "roe" ? (Number(parts[1].value) + Number(parts[2].value)) / 2 : Number(parts[1].value));
  if (!close(root.value, expected)) return null;
  return context;
}

export function earningsComparisonReason(selected: EarningsContext | null, peer: EarningsContext | null): string | null {
  if (!selected) return SELECTED_EARNINGS_UNASSESSED;
  if (!peer) return "Excluded: this observation’s complete source-supported earnings basis is unverified.";
  return selected.scope === peer.scope && selected.role === peer.role ? null
    : `Excluded: selected ${selected.role} uses ${selected.label}; this observation’s ${peer.role} uses ${peer.label}. Different earnings bases are not pooled.`;
}
