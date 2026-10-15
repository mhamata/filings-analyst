// A coverage row in the server's shape (GET /api/companies/{ticker}/coverage).
import type { CompanyCoverageOut } from "../src/features/coverage/models";

export const COVERAGE_ACCESSION = "0001123360-26-000084";

export function assessed(ticker = "GPN"): CompanyCoverageOut {
  const cell = (source: string, label: string, cls: "supported" | "unavailable" | "conflicting", rule: string, reason: string) =>
    ({ source, label, class: cls, rule, reason });
  return {
    schema_version: 1, ticker, availability: "assessed", is_synthetic: false,
    message: "Assessed from the filing corpus and the cached SEC filing calendar.",
    cik: 1123360, name: "Global Payments Inc.", fiscal_year_end: "1231",
    calendar: { status: "cached", fetched_at: "2026-09-09T02:50:18+00:00", reason: null },
    as_of: { today: "2026-10-15", corpus_cutoff_acceptance: "2026-09-08T16:31:19+00:00", corpus_max_filing_date: "2026-09-08",
      periodic_facts_max_filed: "2026-08-05", submissions_fetched_at: "2026-09-09T02:50:18+00:00" },
    counts: { supported: 54, unsupported: 1, unavailable: 23, stale: 0, conflicting: 12, unassessed: 1 },
    post_cutoff_counts: { supported: 0, unsupported: 0, unavailable: 0, stale: 0, conflicting: 0, unassessed: 0 },
    gap_total: 37,
    gaps: [
      { ...cell("xbrl_income", "Income statement (XBRL)", "conflicting", "restatement", "Later filings restate revenue; the newest filed value is shown."),
        period_key: "Q:2025-03-31", period_label: "Q1 2025", end: "2025-03-31", as_of: "2026-08-05" },
      { ...cell("primary_document", "Filing text indexed", "unavailable", "missing_in_corpus", "Indexing failed on a rate limit; retry pending."),
        period_key: "Q:2026-06-30", period_label: "Q2 2026", end: "2026-06-30", as_of: "2026-09-08" },
      { ...cell("earnings_release_8k", "Earnings release (8-K Item 2.02)", "unavailable", "missing_in_corpus", "No EX-99 press-release exhibit was filed with the 8-K."),
        period_key: "Q:2026-03-31", period_label: "Q1 2026", end: "2026-03-31", as_of: "2026-09-08" },
    ],
    withheld: [{ period_key: "Q:2024-12-31", period_label: "Q4 2024", end: "2024-12-31", what: "xbrl_income:revenue",
      rule: "withheld.derived_q4_restated_year", reason: "Revenue for Q4 2024 is withheld: the year was restated after its quarters." }],
    periods: [], company_sources: [],
    filings: [
      { accession: COVERAGE_ACCESSION, form: "10-Q", filing_date: "2026-08-05", report_date: "2026-06-30", period_key: "Q:2026-06-30",
        state: "not_indexed", reason: "Indexing failed on a rate limit; retry pending." },
      { accession: "0001123360-26-000010", form: "10-K", filing_date: "2026-02-20", report_date: "2025-12-31", period_key: "FY:2025-12-31",
        state: "indexed", reason: "Indexed (812 passages)." },
    ],
    corpus_forms: ["10-K", "10-K/A", "10-Q", "10-Q/A", "8-K", "8-K/A"],
    rules: { "conflicting.restatement": "A statement restatement flag." }, analysis_error: null,
  };
}
