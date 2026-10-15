// CF · each filing row's coverage state from GET /api/companies/{ticker}/coverage:
// indexed, or not indexed with the server's reason (for example "Indexing
// failed on a rate limit; retry pending."). A lookup by accession only.
import { ApiError } from "../../api/client";
import { useCoverage } from "../../api/queries";
import { filingCoverage, type CompanyCoverageOut } from "../../features/coverage/models";
import { errorText } from "./waKit";
import "./coverage.css";

export type CoverageLookup = { data: CompanyCoverageOut | undefined; loading: boolean; failure: string | null };

export function useFilingCoverage(issuer: string): CoverageLookup {
  const query = useCoverage(issuer);
  const failure = query.isError
    ? (query.error instanceof ApiError && query.error.status === 404 ? `not available: ${errorText(query.error, "unknown issuer")}` : `could not load: ${errorText(query.error, "the coverage source did not answer")}`)
    : null;
  return { data: query.isError ? undefined : query.data, loading: query.isLoading, failure };
}

/** One line above the list: where the per-row states come from, or why there are none. */
export function CoverageSourceNote({ lookup }: { lookup: CoverageLookup }) {
  if (lookup.loading) return <p className="wa-note" role="status">Loading coverage states…</p>;
  if (lookup.failure) return <p className="wa-note" role="status">Coverage states: {lookup.failure}.</p>;
  const data = lookup.data;
  if (!data || data.availability !== "assessed") return <p className="wa-note" role="status">Coverage states: not available ({data?.message ?? "no response"}).</p>;
  return <p className="wa-note">Coverage states from the filing corpus (filings through {data.as_of?.corpus_max_filing_date ?? "an unknown date"}; {data.filings?.length ?? 0} registered filings for {data.ticker}).</p>;
}

export function FilingCoverageState({ lookup, accession, form }: { lookup: CoverageLookup; accession: string | null | undefined; form: string }) {
  const state = filingCoverage(lookup.data, lookup.loading, lookup.failure, accession, form);
  if (state.kind === "pending") return <span className="wa-cf-cov">coverage loading…</span>;
  if (state.kind === "listed") {
    const indexed = state.filing.state === "indexed";
    return <span className={`wa-cf-cov ${indexed ? "indexed" : "missing"}`}><b>{indexed ? "indexed" : "not indexed"}</b> {state.filing.reason}</span>;
  }
  if (state.kind === "outside") return <span className="wa-cf-cov"><b>outside corpus</b> {state.reason}</span>;
  if (state.kind === "absent") return <span className="wa-cf-cov missing"><b>not in corpus</b> {state.reason}</span>;
  return <span className="wa-cf-cov"><b>coverage not assessed</b></span>;
}
