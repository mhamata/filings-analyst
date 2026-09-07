import type { DocumentOut } from "../documents/models";

export interface ReportedEarningsEvent {
  id: string;
  ticker: string;
  company: string;
  title: string;
  date: string;
  date_basis: "release_date" | "filing_date";
  release_date: string | null;
  filing_date: string;
  fiscal_period: string | null;
  release_time: string | null;
  source: DocumentOut["filing"];
  chunk_id: number;
  source_excerpt: string;
  date_note: string;
  can_read: boolean;
}

export interface ReportedEarningsOut {
  tickers: string[];
  events: ReportedEarningsEvent[];
  source: string;
  is_synthetic: boolean;
  availability: "healthy" | "degraded" | "unavailable";
  checked_at: string;
  coverage_note: string;
  message: string;
  missing_tickers: string[];
  more_available: boolean;
}
