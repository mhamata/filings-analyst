// Hand-written mirrors of api/schemas.py for the first slice. `make types`
// generates the full OpenAPI types into src/api/types.ts; these stay the
// narrow, stable shapes the components depend on.

export interface IngestionPolicy {
  policy_id: string;
  lookback_years: 5;
  since_date: string;
  supported_forms: string[];
  earnings_8k_only: true;
  requires_user_key: true;
  embedding_model: string;
  max_input_tokens: number;
  max_usd: string;
  input_usd_per_million: string;
  filing_limit: number | null;
  scope: "embedding_input_only";
  sdk_retries: 0;
}

export interface RuntimeOut {
  mode: "demo" | "live" | "auto";
  requested_mode: string;
  availability: "healthy" | "degraded" | "unavailable";
  label: string;
  detail: string;
  is_synthetic: boolean;
  live_ready: boolean;
  require_user_key: boolean;
  question_limit: number;
  can_ingest: boolean;
  ingest_unavailable_reason?: string | null;
  ingestion_policy?: IngestionPolicy | null;
  web_enrich_default: boolean;
  watcher_enabled: boolean;
  filing_scope_supported?: boolean;
}

export interface CoverageOut {
  filings: number;
  oldest: string;
  newest: string;
  years: number;
}

export interface CompanyOut {
  ticker: string;
  name: string;
  cik: number | null;
  ingested: boolean;
  indexed: boolean;
  coverage: CoverageOut | null;
  examples: string[];
  placeholder: string;
  example_note: string | null;
  can_ingest: boolean;
  ingest_unavailable_reason?: string | null;
  is_synthetic: boolean;
  error: string | null;
}

export interface MetricProvenance {
  source?: string;
  form?: string;
  filed_date?: string | null;
  accession?: string;
  period_end?: string;
  url?: string | null;
  formula?: string | null;
}

export interface OverviewOut {
  metric_comparisons?: Partial<Record<"revenue" | "net_income" | "eps", import("../features/console/headlineComparison").HeadlineComparison>> | null;
  statement_coverage?: import("../features/financials/statementCoverage").StatementCoverage | null;
  cik?: number | null;
  ticker: string;
  name: string;
  source: string;
  is_synthetic: boolean;
  period: string;
  filed_date: string | null;
  revenue_b: number | null;
  revenue_yoy: number | null;
  net_income_b: number | null;
  net_income_yoy: number | null;
  eps: number | null;
  eps_yoy: number | null;
  gross_margin: number | null;
  gross_margin_pp: number | null;
  metric_provenance?: Record<string, MetricProvenance | null>;
  metric_unavailable_reasons?: Record<string, string>;
}

export interface MetricPoint {
  period: string;
  value: number;
}

export interface MetricSeriesOut {
  ticker: string;
  metric: string;
  points: MetricPoint[];
  source: string;
  is_synthetic: boolean;
}

export interface FilingRow {
  form: string;
  title?: string;
  date?: string;
  filed?: string;
  accession?: string;
  url?: string | null;
  ticker?: string;
  what?: string;
  when?: string;
  freshness_state?: string;
  freshness?: string;
}

export interface FilingsOut {
  filings: FilingRow[];
  source: string;
  availability: "healthy" | "degraded" | "unavailable";
  is_synthetic: boolean;
  message: string;
}

export interface QuoteOut {
  ticker: string;
  price: number;
  previous_close: number;
  change: number;
  change_pct: number;
  currency: string;
  live: boolean;
  is_synthetic: boolean;
  observed_at?: string | null;
  retrieved_at?: string | null;
}

export interface HistoryPoint {
  ts: string;
  price: number;
}

export interface HistoryOut {
  ticker: string;
  range: string;
  points: HistoryPoint[];
  is_synthetic: boolean;
}

export interface StatsOut {
  ticker: string;
  rows: { label: string; value: string }[];
  after_hours: { price: number; change_pct: number; observed_at?: string | null } | null;
  as_of: string | null;
  exchange: string | null;
  profile: { sector?: string | null; industry?: string | null; employees?: string | null; website?: string | null; summary?: string | null };
  is_synthetic: boolean;
  retrieved_at?: string | null;
  quote_observed_at?: string | null;
  currency?: string | null;
  source_url?: string | null;
  earnings_estimate?: { date: string; date_end: string | null; note: string } | null;
  ranges?: { label: string; low: number; high: number; value: number; currency: string }[];
  volume_context?: { average: number | null; current: number | null; relative: number | null; session_date: string | null;
    from_date: string | null; to_date: string | null; sessions: number; note: string;
    history_retrieved_at?: string | null; history_source_url?: string | null } | null;
}

export type SymbolRow = [string, string];

export type MetricKey = "revenue" | "net_income" | "eps" | "gross_margin";
export const METRIC_LABELS: Record<MetricKey, string> = {
  revenue: "Revenue",
  net_income: "Net income",
  eps: "Diluted EPS",
  gross_margin: "Gross margin",
};

export const RANGE_KEYS = ["1D", "5D", "1M", "6M", "YTD", "1Y", "5Y", "Max"] as const;
export type RangeKey = (typeof RANGE_KEYS)[number];
