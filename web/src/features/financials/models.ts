import type { Citation } from "../../api/answers";

export type StatementKind = "income" | "balance" | "cash_flow";
export type FinancialPeriodKind = "quarter" | "annual";
export type FinancialScale = "millions" | "raw";

export interface FinancialPeriod {
  key: string; kind: FinancialPeriodKind; end: string; start: string | null; label: string;
}

export interface FinancialSource {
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
}

export interface FinancialStatement {
  statement: StatementKind; label: string; cik: number | null; year_end_month: number;
  periods: FinancialPeriod[]; lines: FinancialLine[]; flags: Record<string, unknown[]>;
}

export interface FinancialCalculation {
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
  ticker: string; company: string; cik: number | null; source: string; is_synthetic: boolean;
  availability: "healthy" | "degraded" | "unavailable"; message: string;
  statements: FinancialStatement[]; calculations: FinancialCalculation[]; citations: Citation[];
  disclosed_tables: DisclosedTable[]; notes: string[];
}

const rawNumber = new Intl.NumberFormat("en-US", { maximumFractionDigits: 20 });
const scaledNumber = new Intl.NumberFormat("en-US", { maximumFractionDigits: 3 });

export function statementValue(value: number, unit: string, scale: FinancialScale): string {
  if (!Number.isFinite(value)) return "Unavailable";
  return unit === "USD" && scale === "millions" ? scaledNumber.format(value / 1e6) : rawNumber.format(value);
}

export function statementUnit(unit: string, scale: FinancialScale): string {
  return unit === "USD" && scale === "millions" ? "USD millions" : unit;
}
