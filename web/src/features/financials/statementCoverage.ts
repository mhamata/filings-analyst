import type { components } from "../../api/types";
import type { Citation } from "../../api/answers";

export type StatementCoverage = components["schemas"]["StatementCoverage"];
export type CoverageScope = StatementCoverage["periods"][number]["scope"];
export const COVERAGE_NOTE = "This compares observed financial periods with the latest locally indexed original 10-K and 10-Q. No observed gap does not establish complete line items or current publisher coverage. Unknown dates remain unassessed; financial values and their source periods are unchanged.";
export const coverageScopeLabel: Record<CoverageScope, string> = { income: "Income", balance: "Balance sheet", cash_flow: "Cash flow", headline: "Headline metrics" };
type ObjectValue = Record<string, unknown>;
const object = (value: unknown): value is ObjectValue => Boolean(value && typeof value === "object" && !Array.isArray(value));
const exactKeys = (value: ObjectValue, keys: string[]) => Object.keys(value).length === keys.length && keys.every((key) => Object.hasOwn(value, key));
const date = (value: unknown): value is string => typeof value === "string" && value.length === 10 && /^\d{4}-\d{2}-\d{2}$/.test(value)
  && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;
const dateOrNull = (value: unknown) => value === null || date(value);

/** Stored optional context is interpreted only after its own dates, owner and
 * comparison agree. Old or malformed context never invalidates useful facts. */
function checkedCoverage(value: unknown, owner: { ticker?: string | null; cik?: number | null }): StatementCoverage | null {
  let count = 0;
  const plain = (node: unknown, depth = 0): boolean => {
    if (++count > 160 || depth > 5) return false;
    if (node === null || typeof node === "boolean" || typeof node === "number") return true;
    if (typeof node === "string") return node.length <= 1000;
    if (!node || typeof node !== "object" || Reflect.ownKeys(node).some((key) => typeof key !== "string")) return false;
    if (Array.isArray(node) ? Object.getPrototypeOf(node) !== Array.prototype : ![Object.prototype, null].includes(Object.getPrototypeOf(node))) return false;
    return Object.entries(Object.getOwnPropertyDescriptors(node)).every(([key, descriptor]) =>
      "value" in descriptor && (Array.isArray(node) && key === "length" || descriptor.enumerable && plain(descriptor.value, depth + 1)));
  };
  if (!plain(value) || !object(value) || !exactKeys(value, ["schema_version", "ticker", "cik", "checked_at", "indexed_originals", "periods", "status", "note"])) return null;
  if (value.schema_version !== 1 || value.ticker !== owner.ticker || value.cik !== owner.cik
    || typeof value.ticker !== "string" || !/^[A-Z0-9][A-Z0-9.-]{0,11}$/.test(value.ticker) || value.ticker.endsWith("\n")
    || !Number.isSafeInteger(value.cik) || Number(value.cik) <= 0 || value.note !== COVERAGE_NOTE) return null;
  if (typeof value.checked_at !== "string" || !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.test(value.checked_at)
    || value.checked_at.endsWith("\n") || !date(value.checked_at.slice(0, 10)) || !Number.isFinite(Date.parse(value.checked_at))) return null;
  if (!Array.isArray(value.indexed_originals) || value.indexed_originals.length > 2 || !Array.isArray(value.periods) || !value.periods.length || value.periods.length > 4) return null;
  const forms = new Set(), accessions = new Set();
  for (const row of value.indexed_originals) {
    if (!object(row) || !exactKeys(row, ["accession", "form", "report_date", "filed"]) || typeof row.form !== "string" || !["10-K", "10-Q"].includes(row.form)
      || forms.has(row.form) || accessions.has(row.accession) || typeof row.accession !== "string" || row.accession.length !== 20 || !/^\d{10}-\d{2}-\d{6}$/.test(row.accession)
      || !dateOrNull(row.report_date) || !dateOrNull(row.filed)) return null;
    forms.add(row.form); accessions.add(row.accession);
  }
  const scopes = new Set(); let gap = false, known = value.indexed_originals.length > 0 && value.indexed_originals.every((row) => row.report_date !== null);
  for (const row of value.periods) {
    if (!object(row) || !exactKeys(row, ["scope", "latest_period_end", "newer_indexed_accessions"]) || typeof row.scope !== "string" || !Object.hasOwn(coverageScopeLabel, row.scope)
      || scopes.has(row.scope) || !dateOrNull(row.latest_period_end) || !Array.isArray(row.newer_indexed_accessions)) return null;
    scopes.add(row.scope); known &&= row.latest_period_end !== null;
    const end = row.latest_period_end;
    const expected = value.indexed_originals.filter((filing) => typeof end === "string" && filing.report_date !== null && filing.report_date > end).map((filing) => filing.accession);
    if (JSON.stringify(row.newer_indexed_accessions) !== JSON.stringify(expected)) return null;
    gap ||= expected.length > 0;
  }
  if (value.status !== (gap ? "indexed_ahead" : known ? "no_observed_gap" : "unassessed")) return null;
  return structuredClone(value) as StatementCoverage;
}

export function normalizeStatementCoverage(value: unknown, owner: { ticker?: string | null; cik?: number | null }): StatementCoverage | null {
  try { return checkedCoverage(value, owner); } catch { return null; }
}

export function statementCoverageText(coverage: StatementCoverage, scope?: CoverageScope): string {
  const rows = coverage.periods.filter((row) => !scope || row.scope === scope);
  return ["Financial period coverage", ...rows.map((row) => {
    const dates = row.newer_indexed_accessions.map((accession) => coverage.indexed_originals.find((filing) => filing.accession === accession)!)
      .map((filing) => `${filing.form} period ended ${filing.report_date} (filed ${filing.filed ?? "date unavailable"}; accession ${filing.accession})`);
    return `${coverageScopeLabel[row.scope]}: ${row.latest_period_end ? `normalized periods extend to ${row.latest_period_end}` : "normalized period unavailable"}. ${dates.length ? `Newer indexed original: ${dates.join("; ")}.` : !row.latest_period_end || !coverage.indexed_originals.length || coverage.indexed_originals.some((filing) => !filing.report_date) ? "Period comparison is unassessed." : "No newer indexed original period was observed."}`;
  }), `Observed ${coverage.checked_at}. ${coverage.note}`].join("\n");
}

export function citationStatementCoverageText(citation: Citation): string | null {
  const raw = citation.evidence_span?.statement_coverage;
  if (raw == null) return null;
  const coverage = normalizeStatementCoverage(raw, citation);
  return coverage ? statementCoverageText(coverage) : "Saved financial period coverage could not be verified. The original evidence remains available.";
}
