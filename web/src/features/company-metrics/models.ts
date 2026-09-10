import type { components } from "../../api/types";
import { formatMultiple } from "../../lib/format";

export type CompanyMetricsOut = components["schemas"]["CompanyMetricsOut"];
export type CompanyMetricRow = components["schemas"]["CompanyMetricRow"];
export type MetricPoint = CompanyMetricRow["latest"];
export type MetricDisplay = CompanyMetricRow["display"];
export type ValuationPerformanceOut = components["schemas"]["ValuationPerformanceOut"];

export function metricReadTime(value: string | null | undefined): string {
  if (!value || !Number.isFinite(Date.parse(value))) return "time unavailable";
  return new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric", month: "short", day: "numeric",
    hour: "numeric", minute: "2-digit", second: "2-digit", timeZoneName: "short" }).format(new Date(value));
}

export function metricValue(value: number | null | undefined, display: MetricDisplay): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "Unavailable";
  const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: display === "shares" ? 3 : display === "amount" ? 2 : 6 });
  if (display === "percent") return `${number.format(value * 100)}%`;
  if (display === "multiple") return formatMultiple(value);
  if (display === "shares") return number.format(value);
  return `$${number.format(value)}`;
}

export function metricDates(point: MetricPoint): string {
  if (!point.period_end) return "Period unavailable";
  return point.period_start ? `${point.period_start} to ${point.period_end}` : `As of ${point.period_end}`;
}

// Missing quarters split the sparkline into separate paths. The adjacent
// accessible history table exposes every actual date, value and source.
export function sparkPaths(points: MetricPoint[]): string[] {
  const known = points.filter((point) => point.value !== null && point.value !== undefined && Number.isFinite(point.value));
  if (known.length < 2) return [];
  const low = Math.min(...known.map((point) => point.value!));
  const high = Math.max(...known.map((point) => point.value!));
  const paths: string[] = [];
  let path = "";
  points.forEach((point, index) => {
    if (point.value === null || point.value === undefined || !Number.isFinite(point.value)) {
      if (path) paths.push(path);
      path = "";
      return;
    }
    const x = 2 + index / Math.max(1, points.length - 1) * 86;
    const y = high === low ? 17 : 31 - (point.value - low) / (high - low) * 28;
    path += `${path ? " L" : "M"}${x.toFixed(2)},${y.toFixed(2)}`;
  });
  if (path) paths.push(path);
  return paths;
}
