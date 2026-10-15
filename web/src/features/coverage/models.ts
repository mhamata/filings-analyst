// Source coverage for one company (GET /api/companies/{ticker}/coverage).
// The classes, rules, reasons and dates are computed on the server from the
// coverage matrix rules (fa/coverage.py); the client only displays them.
import type { components } from "../../api/types";

export type CompanyCoverageOut = components["schemas"]["CompanyCoverageOut"];
export type CoverageGap = components["schemas"]["CoverageGap"];
export type CoverageFiling = components["schemas"]["CoverageFiling"];
export type CoverageClass = CoverageGap["class"];

export const CLASS_ORDER: readonly CoverageClass[] = ["supported", "conflicting", "stale", "unavailable", "unsupported", "unassessed"];

export const CLASS_LABELS: Record<CoverageClass, string> = {
  supported: "supported", conflicting: "conflicting", stale: "stale",
  unavailable: "unavailable", unsupported: "unsupported", unassessed: "unassessed",
};

/** The server's state for one filing row, or why there is none (a lookup, never a computation). */
export type FilingCoverage =
  | { kind: "pending" }
  | { kind: "unknown"; reason: string }
  | { kind: "listed"; filing: CoverageFiling }
  | { kind: "outside"; reason: string }
  | { kind: "absent"; reason: string };

export function filingCoverage(data: CompanyCoverageOut | undefined, loading: boolean, failure: string | null,
  accession: string | null | undefined, form: string): FilingCoverage {
  if (loading) return { kind: "pending" };
  if (failure) return { kind: "unknown", reason: failure };
  if (!data || data.availability !== "assessed") return { kind: "unknown", reason: data?.message ?? "coverage was not returned" };
  if (!accession) return { kind: "unknown", reason: "the row has no accession number" };
  const filing = (data.filings ?? []).find((row) => row.accession === accession);
  if (filing) return { kind: "listed", filing };
  if (!(data.corpus_forms ?? []).includes(form)) return { kind: "outside", reason: `${form} is outside the forms this corpus collects` };
  return { kind: "absent", reason: `not registered in the corpus (filings through ${data.as_of?.corpus_max_filing_date ?? "an unknown date"})` };
}
