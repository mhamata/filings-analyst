// Period columns for tables that put several server metric rows side by side
// (KPI, ERN). Values are matched to a column by the period they report, never
// by their position in a row's history, so a shorter or offset row can never
// put a value under another quarter. Columns run newest first (A12 check 2).
import type { CompanyMetricRow } from "../../features/company-metrics/models";

export type MetricPoint = CompanyMetricRow["history"][number];

export interface PeriodColumn {
  key: string;
  label: string | null;
  start: string | null;
  end: string | null;
}

/** The key a value is matched on: its period end, or its label when the end is missing. */
export function periodKey(point: MetricPoint): string | null {
  return point.period_end ?? point.period_label ?? null;
}

/** Every period any of the rows reports, newest period end first. */
export function periodColumns(rows: readonly Pick<CompanyMetricRow, "history">[]): PeriodColumn[] {
  const columns = new Map<string, PeriodColumn>();
  for (const row of rows) {
    for (const point of row.history) {
      const key = periodKey(point);
      if (!key) continue;
      const known = columns.get(key);
      if (!known) {
        columns.set(key, { key, label: point.period_label ?? null, start: point.period_start ?? null, end: point.period_end ?? null });
        continue;
      }
      known.label ??= point.period_label ?? null;
      known.start ??= point.period_start ?? null;
    }
  }
  // Undated columns (no period end) sort after dated ones, keeping their order.
  return [...columns.values()].sort((a, b) => (a.end && b.end ? b.end.localeCompare(a.end) : a.end ? -1 : b.end ? 1 : 0));
}

/** One row's points by period key. */
export function pointsByPeriod(row: Pick<CompanyMetricRow, "history">): Map<string, MetricPoint> {
  const points = new Map<string, MetricPoint>();
  for (const point of row.history) {
    const key = periodKey(point);
    if (key && !points.has(key)) points.set(key, point);
  }
  return points;
}
