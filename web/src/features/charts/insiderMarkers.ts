import type { ActivityOut, InsiderTransaction } from "../activity/models";
import { safeSource, type ChartMarker, type ChartOut } from "./models";

export interface ChartEvent extends Omit<ChartMarker, "label"> {
  label: ChartMarker["label"] | "P" | "S";
  transaction?: InsiderTransaction;
}

export const eventDate = (event: ChartEvent): string => event.transaction?.transaction_date ?? event.filing_date;

function validDate(value: string | null | undefined): value is string {
  return Boolean(value && /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value);
}

/** Plot separately reported P/S rows, without netting amendments or joint owners. */
export function insiderMarkers(chart: ChartOut, activity: ActivityOut): ChartEvent[] {
  if (activity.ticker !== chart.ticker || activity.kind !== "insiders" || activity.is_synthetic !== chart.is_synthetic || activity.availability === "unavailable") return [];
  const start = chart.bars[0]?.session_date;
  const end = chart.price_window_end ?? chart.bars.at(-1)?.session_date;
  if (!validDate(start) || !validDate(end)) return [];
  const seen = new Set<string>();
  return activity.transactions.filter((row) => {
    if (seen.has(row.id) || !row.id || !row.accession || !["4", "4/A"].includes(row.form) || row.security_type !== "non_derivative") return false;
    if (row.code !== "P" && row.code !== "S") return false;
    if (row.acquired_disposed !== (row.code === "P" ? "A" : "D")) return false;
    if (!validDate(row.transaction_date) || !validDate(row.filing_date) || row.transaction_date > row.filing_date || row.transaction_date < start || row.transaction_date > end) return false;
    if (!chart.is_synthetic) {
      const source = safeSource(row.source_url);
      if (!source || !["www.sec.gov", "sec.gov"].includes(new URL(source).hostname)) return false;
    }
    seen.add(row.id);
    return true;
  }).map((row) => ({
    id: `transaction:${row.id}`, accession: row.accession, filing_date: row.filing_date, form: row.form,
    label: row.code as "P" | "S", title: `${chart.is_synthetic ? "Synthetic " : ""}${row.code === "P" ? "Purchase" : "Sale"} · ${row.owners.map((owner) => owner.name).join("; ") || "Reporting owner"}${row.form === "4/A" ? " · amended filing" : ""}`,
    source_url: row.source_url, can_read: false, transaction: row,
  }));
}
