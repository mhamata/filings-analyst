import type { PeerRow, PeerValue } from "../../api/answers";
import { comparableEarningsContext, earningsComparisonMetric } from "../company-metrics/earningsComparison";
import { earningsMeaning, type EarningsResolver } from "../financials/earningsMeaning";

export function peerValueEarningsText(value: PeerValue, resolve?: EarningsResolver, raw = false): string {
  const meaning = earningsMeaning(value, resolve);
  const recorded = raw ? ["earnings_scope", "earnings_scope_basis", "earnings_context"].flatMap((field) => {
    const annotation = (value as unknown as Record<string, unknown>)[field];
    return annotation == null ? [] : [`Recorded ${field}: ${JSON.stringify(annotation)}`];
  }) : [];
  return [meaning.text, ...recorded].filter(Boolean).join("\n");
}

/** A saved table annotation is a retained claim. Recheck its exact citations
 * before presenting a compatible basis; old tables gain no invented meaning. */
export function peerRowComparisonText(row: PeerRow, resolve?: EarningsResolver): string {
  const sensitive = earningsComparisonMetric(row.metric) || ["net_income", "net_income_yoy"].includes(row.metric);
  const status = row.comparison_status, note = row.comparison_note;
  const malformed = status != null && !["comparable", "not_comparable"].includes(status)
    || note != null && typeof note !== "string";
  if (!sensitive) return malformed ? "Recorded comparison qualification is unreadable; original values are retained."
    : [status === "not_comparable" ? "Not comparable." : "", note].filter(Boolean).join(" ");
  const signatures = row.values.map((value) => {
    if (!resolve) return null;
    if (earningsComparisonMetric(row.metric)) {
      const context = comparableEarningsContext(row.metric, value, resolve);
      return context ? `${context.scope}:${context.role}` : null;
    }
    const meaning = earningsMeaning(value, resolve);
    return meaning.scopeLabel && !meaning.warnings.length && meaning.scope && !["unknown", "mixed"].includes(meaning.scope) ? meaning.scope : null;
  });
  const supported = row.values.length >= 2 && signatures.every(Boolean) && new Set(signatures).size === 1;
  let conclusion = malformed ? "Comparison unassessed: the recorded qualification is malformed. Original observations remain available."
    : status === "not_comparable" ? "Not comparable: original observations are retained separately."
    : supported ? "Matching earnings scope and role in the retained source graphs. Fiscal periods and accounting presentations remain distinct; economic equivalence is not established."
    : "Comparison unassessed: differing or unverified earnings bases. Original observations remain available separately; no shared ranking or pooled comparison is supported.";
  // Retain a recorded claim without silently endorsing it after its source
  // graph was lost, changed, or found to contain conflicting annotations.
  if (typeof note === "string" && note.trim()) conclusion += `\nRecorded comparison note: ${note}`;
  if (status === "comparable" && !supported) conclusion += "\nRecorded comparable status is not established by the available source graph.";
  return conclusion;
}
