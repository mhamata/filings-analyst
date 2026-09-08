import type { CompanyDisclosuresOut, DisclosureNarrativeMetric } from "./models";
import { narrativeBelongsToResponse } from "./narrative";
import { hasMicrosoftContext, isMicrosoftMetric } from "./microsoft-narrative";

export const MAX_NARRATIVE_HISTORY_PERIODS = 8;
type HistoryBasis = Exclude<DisclosureNarrativeMetric["period_basis"], "unknown">;
const HISTORY_BASES: HistoryBasis[] = ["monthly_average", "quarterly_yoy", "annual_yoy", "quarterly_revenue", "annual_revenue", "instant"];
const MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"];
const QUARTERS = ["first", "second", "third", "fourth"];

export interface NarrativeHistoryPeriod { key: string; label: string; order: number }
export interface NarrativeHistoryRow {
  key: string; label: string; unit: string | null; observations: Map<string, DisclosureNarrativeMetric[]>;
}
export interface NarrativeHistoryGroup {
  basis: HistoryBasis; periods: NarrativeHistoryPeriod[]; rows: NarrativeHistoryRow[]; omittedPeriods: number;
}

/** Order only period words the source supplied. Do not derive dates from the
 * filing report date, convert annual rates into quarters, or fill missing labels. */
function periodOrder(metric: DisclosureNarrativeMetric): number | null {
  // Microsoft periods come from separately cited date context, never the
  // accession's filing date or the annual label alone.
  if (isMicrosoftMetric(metric)) return hasMicrosoftContext(metric) ? Date.parse(`${metric.period_end}T00:00:00Z`) : null;
  if (metric.period_basis === "monthly_average") {
    const match = /^([a-z]+) (\d{4})$/i.exec(metric.period_label);
    const month = match ? MONTHS.indexOf(match[1].toLowerCase()) : -1;
    return match && month >= 0 ? Number(match[2]) * 12 + month : null;
  }
  if (metric.period_basis === "quarterly_yoy") {
    const match = /^(first|second|third|fourth) quarter of (\d{4})$/i.exec(metric.period_label);
    return match ? Number(match[2]) * 12 + QUARTERS.indexOf(match[1].toLowerCase()) * 3 : null;
  }
  if (metric.period_basis === "annual_yoy" && /^\d{4}$/.test(metric.period_label)) return Number(metric.period_label) * 12;
  return null;
}

/** Identity belongs to the observation's source version, even if the metric,
 * printed amount and observed period are repeated in another filing. */
export function narrativeHistoryObservationKey(metric: DisclosureNarrativeMetric): string {
  return JSON.stringify([metric.filing.ticker, metric.filing.accession, metric.filing.document_id,
    metric.filing.filename, metric.id, metric.evidence_id, metric.period_basis, metric.period_label]);
}

export function buildNarrativeHistory(data: CompanyDisclosuresOut) {
  const metrics = (data.narrative_metrics ?? []).filter((metric) => narrativeBelongsToResponse(data, metric));
  const unaligned = metrics.filter((metric) => periodOrder(metric) === null);
  const groups: NarrativeHistoryGroup[] = [];
  for (const basis of HISTORY_BASES) {
    const observed = new Map<string, NarrativeHistoryPeriod>();
    const rows = new Map<string, NarrativeHistoryRow>();
    for (const metric of metrics) {
      if (metric.period_basis !== basis) continue;
      const order = periodOrder(metric);
      if (order === null) continue;
      // Preserve exact labels and units instead of assuming equivalence from a
      // shared end date or silently combining changed issuer wording.
      const periodKey = JSON.stringify([basis, metric.period_label]);
      observed.set(periodKey, { key: periodKey, label: metric.period_label, order });
      const rowKey = JSON.stringify([metric.metric_key, basis, metric.label, metric.unit]);
      if (!rows.has(rowKey)) rows.set(rowKey, { key: rowKey, label: metric.label, unit: metric.unit, observations: new Map() });
      const row = rows.get(rowKey)!;
      row.observations.set(periodKey, [...(row.observations.get(periodKey) ?? []), metric]);
    }
    if (!observed.size) continue;
    const periods = [...observed.values()].sort((left, right) => right.order - left.order || left.label.localeCompare(right.label))
      .slice(0, MAX_NARRATIVE_HISTORY_PERIODS);
    groups.push({ basis, periods, rows: [...rows.values()], omittedPeriods: observed.size - periods.length });
  }
  return { metrics, groups, unaligned };
}
