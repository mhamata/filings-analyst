import type { CompanyDisclosuresOut, DisclosureNarrativeMetric } from "./models";
import { narrativeDisclosureCsv } from "./narrative-export";
import { narrativeBelongsToResponse } from "./narrative";

/** Reuse the complete single-filing export for every source version. Retain
 * all records without joining values or deduplicating conflicting citations. */
export function narrativeHistoryCsv(data: CompanyDisclosuresOut, metrics: DisclosureNarrativeMetric[]): string {
  if (!metrics.length || metrics.some((metric) => !narrativeBelongsToResponse(data, metric))) {
    throw new Error("Choose history observations from this company and data mode.");
  }
  const versions = new Map<string, DisclosureNarrativeMetric[]>();
  for (const metric of metrics) versions.set(metric.filing.accession, [...(versions.get(metric.filing.accession) ?? []), metric]);
  return [...versions.values()].map((observations, index) => {
    const csv = narrativeDisclosureCsv(data, observations);
    return index === 0 ? csv : csv.slice(csv.indexOf("\r\n") + 2);
  }).join("");
}

export function downloadNarrativeHistory(data: CompanyDisclosuresOut, metrics: DisclosureNarrativeMetric[]): void {
  const csv = narrativeHistoryCsv(data, metrics);
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  const identity = `${data.ticker}${data.is_synthetic ? "-demo" : ""}`.replace(/[^A-Za-z0-9_.-]/g, "_");
  link.download = `${identity}-full-reported-metric-history.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
