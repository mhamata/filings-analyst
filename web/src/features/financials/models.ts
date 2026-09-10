import type { Citation } from "../../api/answers";
import type { StatementCoverage } from "./statementCoverage";
import type { EarningsMetadata } from "./earningsMeaning";

export type StatementKind = "income" | "balance" | "cash_flow";
export type FinancialPeriodKind = "quarter" | "annual" | "ttm";
export type FinancialPeriodView = "quarter" | "annual" | "annual_ttm";
export type FinancialScale = "millions" | "raw";

export interface FinancialPeriod {
  key: string; kind: FinancialPeriodKind; end: string; start: string | null; label: string;
}

export interface FinancialSource extends EarningsMetadata {
  concept: string | null; value: number; start: string; end: string;
  form: string | null; filed: string | null; accession: string | null; primary_doc: string | null;
}

export interface FinancialCell extends FinancialSource {
  unit: string; frame: string | null; evidence_id: string; derived: boolean;
  derived_from: string | null; derivation_sources: FinancialSource[];
  formula: string | null; inputs: string[]; source_url: string | null;
}

export interface FinancialLine {
  key: string; label: string; unit: string; kind: "duration" | "instant";
  flow: string; tagged: boolean; cells: Record<string, FinancialCell | null>;
  missing_reasons?: Record<string, string>;
}

export interface FinancialStatement {
  statement: StatementKind; label: string; cik: number | null; year_end_month: number;
  periods: FinancialPeriod[]; lines: FinancialLine[]; flags: Record<string, unknown[]>;
}

export interface FinancialCalculation extends EarningsMetadata {
  evidence_id: string; key: string; label: string; kind: string; value: number; unit: string;
  formula: string; op: string; inputs: string[]; period_key: string; end: string;
  start: string | null; period_label: string; line: string | null; note: string | null; display: string;
  params: Record<string, unknown>;
}

export interface DisclosedTable {
  key: string; scale: string; columns: string[]; column_periods: (string | null)[];
  rows: { label: string; cells: (string | null)[] }[]; evidence_id: string;
  accession: string; form: string; filed: string; period_end: string;
}

export interface FinancialsOut {
  statement_coverage?: StatementCoverage | null;
  ticker: string; company: string; cik: number | null; source: string; is_synthetic: boolean;
  availability: "healthy" | "degraded" | "unavailable"; message: string;
  statements: FinancialStatement[]; calculations: FinancialCalculation[]; citations: Citation[];
  ttm_statements?: FinancialStatement[]; ttm_calculations?: FinancialCalculation[];
  disclosed_tables: DisclosedTable[]; notes: string[];
}

const rawNumber = new Intl.NumberFormat("en-US", { maximumFractionDigits: 20 });
const scaledNumber = new Intl.NumberFormat("en-US", { maximumFractionDigits: 3 });

export const periodViewLabel: Record<FinancialPeriodView, string> = {
  quarter: "Quarterly", annual: "Annual", annual_ttm: "Annual + TTM",
};

export function visibleFinancialPeriods(statement: FinancialStatement, view: FinancialPeriodView): FinancialPeriod[] {
  return statement.periods.filter((period) => view === "annual_ttm" ? period.kind === "annual" || period.kind === "ttm" : period.kind === view)
    .slice().sort((a, b) => a.end.localeCompare(b.end) || Number(a.kind === "ttm") - Number(b.kind === "ttm"));
}

/** Combine filed annual columns with the API's verified latest trailing column. */
export function financialStatementForView(data: FinancialsOut, kind: StatementKind | "disclosures", view: FinancialPeriodView): FinancialStatement | undefined {
  const statement = data.statements.find((table) => table.statement === kind);
  const trailing = data.ttm_statements?.find((table) => table.statement === kind);
  if (!statement || !trailing || view !== "annual_ttm") return statement;
  return { ...statement, periods: [...statement.periods, ...trailing.periods],
    lines: statement.lines.map((line) => {
      const current = trailing.lines.find((candidate) => candidate.key === line.key);
      return { ...line, cells: { ...line.cells, ...current?.cells }, missing_reasons: { ...line.missing_reasons, ...current?.missing_reasons } };
    }) };
}

export function statementValue(value: number, unit: string, scale: FinancialScale): string {
  if (!Number.isFinite(value)) return "Unavailable";
  return unit === "USD" && scale === "millions" ? scaledNumber.format(value / 1e6) : rawNumber.format(value);
}

export function statementUnit(unit: string, scale: FinancialScale): string {
  return unit === "USD" && scale === "millions" ? "USD millions" : unit;
}
