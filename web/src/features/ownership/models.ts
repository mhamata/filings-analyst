import type { Citation } from "../../api/answers";
import type { EvidenceBundle } from "../../state/evidence";

export interface OwnershipMetric {
  id: string; label: string; value: number | null; display_value: string | null; unit: string;
  period_label: string | null; period_end: string | null; evidence_id: string | null; reason: string | null;
}
export interface OwnershipDisclosure {
  id: string; title: string; form: string; accession: string; filed: string; source_url: string | null;
  source_fetched_at: string; as_of_text: string; currency: string | null; rows: string[][]; colspans: number[][];
  rowspans: number[][]; header_cells: boolean[][]; context: string; footnotes: string; can_read: boolean; limited: boolean;
}
export interface DisclosedHolder {
  id: string; disclosure_id: string; row_index: number; holder_name_as_printed: string;
  share_class_as_printed: string | null; interest_label_as_printed: string; shares_as_printed: string | null;
  ownership_as_printed: string | null; footnote_markers: string[]; observation_text: string | null;
}
export interface OwnershipOut {
  ticker: string; company: string; cik: number | null; source: string; is_synthetic: boolean;
  availability: "healthy" | "degraded" | "unavailable"; message: string; checked_at: string;
  metrics: OwnershipMetric[]; disclosures: OwnershipDisclosure[]; citations: Citation[]; notes: string[];
  holders?: DisclosedHolder[]; holder_notes?: string[];
}

export function ownershipValue(metric: OwnershipMetric): string {
  if (metric.display_value !== null) return metric.display_value;
  if (metric.value === null || !Number.isFinite(metric.value)) return "Unavailable";
  if (metric.unit === "ratio") return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(metric.value * 100)}%`;
  if (metric.unit === "USD") return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", minimumFractionDigits: 0, maximumFractionDigits: 3 }).format(metric.value);
  return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 6 }).format(metric.value)} ${metric.unit}`;
}

export function ownershipBundle(data: OwnershipOut): EvidenceBundle {
  return { id: `ownership:${data.is_synthetic ? "demo" : "live"}:${data.ticker}:${data.checked_at}`, ticker: data.ticker,
    title: `${data.ticker} ownership and capital-return sources`, is_synthetic: data.is_synthetic, citations: data.citations };
}
