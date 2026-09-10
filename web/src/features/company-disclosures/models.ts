import type { EvidenceBundle } from "../../state/evidence";
import type { components } from "../../api/types";

type FilingIdentity = components["schemas"]["FilingIdentity"];

export interface DisclosurePeriod {
  header: string; end: string | null; months: number | null;
  kind: "duration" | "instant" | "unknown"; reason: string | null;
}
export interface DisclosureCalculation {
  value: number | null; unit: "percent" | "pp"; evidence_id: string | null; reason: string | null;
}
export interface DisclosureCell {
  printed: string | null; value: number | null; unit: string | null; evidence_id: string; reason: string | null;
  period_kind?: "duration" | "instant" | "unknown";
  share: DisclosureCalculation; growth: DisclosureCalculation;
}
export interface DisclosureRow {
  label: string; definition: string | null; definition_evidence_id: string | null; cells: DisclosureCell[];
}
export interface DisclosureTable {
  id: string; title: string; category: "segments" | "operating_metrics"; filing: FilingIdentity;
  periods: DisclosurePeriod[]; unit_text: string | null; context: string; layout_verified: boolean; raw_text: string; rows: DisclosureRow[];
  evidence_id: string; bundle: EvidenceBundle; notes: string[];
}
export interface DisclosureVersion {
  accession: string; form: string; filing_date: string; report_date: string | null; tables: number; message: string;
  narrative_metrics?: number;
}
export interface DisclosureNarrativeMetric {
  id: string; metric_key: "meta_dap" | "meta_ad_impressions_yoy" | "meta_average_price_per_ad_yoy"
    | "msft_cloud_revenue" | "msft_azure_revenue_yoy" | "msft_commercial_rpo";
  label: string; filing: FilingIdentity; printed: string; value: number | null; unit: string | null;
  period_label: string; period_basis: "monthly_average" | "quarterly_yoy" | "annual_yoy" | "quarterly_revenue" | "annual_revenue" | "instant" | "unknown";
  period_end?: string | null; currency?: "USD" | null; scale?: number | null; printed_precision?: number | null;
  supporting_evidence?: { role: "period" | "unit" | "definition"; evidence_id: string }[];
  status: "available" | "unavailable"; reason: string | null; source_quote: string;
  evidence_id: string; bundle: EvidenceBundle; notes: string[];
}
export interface CompanyDisclosuresOut {
  ticker: string; company: string; versions: DisclosureVersion[]; tables: DisclosureTable[];
  narrative_metrics?: DisclosureNarrativeMetric[];
  coverage: "indexed_passages" | "synthetic"; source: string; is_synthetic: boolean;
  availability: "healthy" | "degraded" | "unavailable"; message: string; notes: string[];
}
export type DisclosureView = "printed" | "share" | "growth";

export function calculatedValue(calculation: DisclosureCalculation): string {
  if (calculation.value === null || !Number.isFinite(calculation.value)) return "Unavailable";
  return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(calculation.value)}${calculation.unit === "pp" ? " pp" : "%"}`;
}
