export type ActivityKind = "news" | "events" | "insiders";
export interface NewsItem {
  id: string; ticker: string; title: string; publisher: string; published_at: string; url: string | null;
  source_tier: "official" | "press" | "community"; category: "company" | "regulatory" | "community";
  classification_note: string; related_tickers: string[];
}
export interface ActivityEvent {
  id: string; accession: string; filing_date: string; form: string; title: string;
  items: { code: string; label: string }[]; source_url: string | null; can_read: boolean;
}
export interface InsiderTransaction {
  id: string; accession: string; form: string; filing_date: string; transaction_date: string | null;
  owners: { name: string; cik: string | null; roles: string[]; officer_title: string | null }[];
  security_type: "non_derivative" | "derivative"; security_title: string | null; code: string | null; transaction_type: string;
  shares: number | null; price: number | null; value: number | null; price_currency: string | null;
  acquired_disposed: "A" | "D" | null; ownership: "D" | "I" | null; shares_after: number | null;
  exercise_price: number | null; underlying_security: string | null; underlying_shares: number | null;
  footnotes: string[]; source_url: string | null; source_fetched_at: string | null; data_note: string;
}
export interface ActivityOut {
  ticker: string; kind: ActivityKind; news: NewsItem[]; events: ActivityEvent[]; transactions: InsiderTransaction[];
  source: string; source_url: string | null; availability: "healthy" | "degraded" | "unavailable";
  is_synthetic: boolean; message: string; checked_at: string; coverage_note: string; more_available: boolean; filings_read: number;
}
