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
}
export interface CompanyDisclosuresOut {
  ticker: string; company: string; versions: DisclosureVersion[]; tables: DisclosureTable[];
  coverage: "indexed_passages" | "synthetic"; source: string; is_synthetic: boolean;
  availability: "healthy" | "degraded" | "unavailable"; message: string; notes: string[];
}
export type DisclosureView = "printed" | "share" | "growth";

export function calculatedValue(calculation: DisclosureCalculation): string {
  if (calculation.value === null || !Number.isFinite(calculation.value)) return "Unavailable";
  return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(calculation.value)}${calculation.unit === "pp" ? " pp" : "%"}`;
}
