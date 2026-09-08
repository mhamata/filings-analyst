import type { PresentationReport, Report, ReportValue } from "../../api/answers";
import { formatValue } from "../../lib/report";
import { formatMultiple } from "../../lib/format";
import type { EarningsResolver } from "../financials/earningsMeaning";
import { peerRowComparisonText, peerValueEarningsText } from "../report/peerEarnings";
import { earningsComparisonMetric } from "../company-metrics/earningsComparison";

const object = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));
const texts = (value: unknown): value is string[] => Array.isArray(value) && value.every((item) => typeof item === "string");
const number = (value: unknown) => value === null || typeof value === "number" && Number.isFinite(value);
const optionalText = (value: unknown) => value === undefined || value === null || typeof value === "string";
const fields = (value: Record<string, unknown>, names: string[]) => names.every((name) => typeof value[name] === "string");
const optionalArray = (value: unknown, valid: (item: unknown) => boolean) => value === undefined || Array.isArray(value) && value.every(valid);
const reportValue = (value: unknown) => value === null || object(value) && fields(value, ["unit", "period_label"]) && number(value.value) && optionalText(value.evidence_id);
const ticker = (value: unknown): value is string => typeof value === "string" && /^[A-Z0-9][A-Z0-9.-]{0,11}$/.test(value);

/** A peer report's comma-separated title is a group identity, never the
 * company key under which research is saved. Require its explicit members. */
export function savedReportCompanies(report: Report): string[] | null {
  const declared = report.companies?.map((company) => company.ticker) ?? [];
  if (ticker(report.ticker)) return !declared.length || declared.length === 1 && declared[0] === report.ticker ? [report.ticker] : null;
  if (declared.length < 2 || declared.length > 20 || !declared.every(ticker) || new Set(declared).size !== declared.length
    || report.ticker !== declared.join(", ") || !report.peer_table?.length) return null;
  if (report.peer_table.some((row) => new Set(row.values.map((value) => value.ticker)).size !== row.values.length
    || row.values.some((value) => !declared.includes(value.ticker)))) return null;
  return declared;
}

export function reportMatchesAnswerCompanies(report: Report, companies: readonly string[]): boolean {
  const declared = savedReportCompanies(report);
  return Boolean(declared && declared.every((symbol) => companies.includes(symbol))
    && (declared.length === 1 || new Set(companies).size === companies.length && declared.length === companies.length));
}

/** Validate every field used by the saved report renderer. Original rows,
 * units, periods and absent values remain intact; no re-computation occurs. */
export function validSavedReport(value: unknown): value is Report {
  if (!object(value) || !fields(value, ["ticker", "company", "latest_label"]) || !texts(value.statements) || !texts(value.periods)
    || !object(value.frame) || !fields(value.frame, ["key", "title", "question"]) || !object(value.horizon)
    || !number(value.horizon.quarters) || !number(value.horizon.years) || !Array.isArray(value.headline)
    || !value.headline.every((row) => object(row) && fields(row, ["key", "label"]) && reportValue(row.latest) && reportValue(row.prior)
      && (row.change === null || object(row.change) && number(row.change.value) && typeof row.change.unit === "string"))) return false;
  if (!object(value.series) || !Object.values(value.series).every((block) => object(block) && texts(block.periods) && Array.isArray(block.lines)
    && block.lines.every((line) => object(line) && fields(line, ["key", "label", "unit"]) && Array.isArray(line.values) && line.values.length === (block.periods as string[]).length && line.values.every(number)))) return false;
  if (!optionalArray(value.notes, (note) => typeof note === "string") || !optionalArray(value.companies, (company) => object(company) && fields(company, ["ticker", "company", "latest_label"]))) return false;
  if (!optionalArray(value.peer_table, (row) => object(row) && fields(row, ["metric", "label"]) && Array.isArray(row.values)
    && row.values.every((cell) => object(cell) && fields(cell, ["ticker", "company", "period_label", "evidence_id"]) && number(cell.value) && optionalText(cell.unit) && optionalText(cell.display)))) return false;
  if (!savedReportCompanies(value as unknown as Report)) return false;
  if (!optionalArray(value.sources, (source) => object(source) && fields(source, ["evidence_id", "label", "unit"]) && number(source.value)
    && ["period_label", "end", "accession", "form", "filed", "url"].every((key) => optionalText(source[key])))) return false;
  return optionalArray(value.tables, (table) => object(table) && fields(table, ["key", "scale"]) && texts(table.columns)
    && optionalArray(table.column_periods, (period) => period === null || typeof period === "string") && (table.column_periods === undefined || (table.column_periods as unknown[]).length === table.columns.length) && Array.isArray(table.rows)
    && table.rows.every((row) => object(row) && typeof row.label === "string" && Array.isArray(row.cells)
      && row.cells.length === (table.columns as string[]).length && row.cells.every((cell) => cell === null || typeof cell === "string")
      && optionalArray(row.values, number) && (row.values === undefined || (row.values as unknown[]).length === (table.columns as string[]).length)));
}

export function validReportPresentation(value: unknown): value is PresentationReport | null {
  return value === null || object(value) && fields(value, ["notes_label"]) && (value.headline_title === null || typeof value.headline_title === "string")
    && optionalText(value.facts_summary) && optionalText(value.peer_title) && texts(value.table_titles)
    && object(value.chart_titles) && Object.values(value.chart_titles).every((title) => typeof title === "string");
}

export interface SavedReportCell { text: string; source?: string }
export interface SavedReportSection { title: string; columns: string[]; rows: SavedReportCell[][] }
const text = (value: string): SavedReportCell => ({ text: value });
const exactValue = (value: number | null | undefined, unit: string) => value == null ? "Unavailable" : `${formatValue(value, unit)} (${value} ${unit || "unit not supplied"})`;
const cell = (value: ReportValue | null, displayValue: (value: number | null | undefined, unit: string) => string): SavedReportCell => value ? { text: `${displayValue(value.value, value.unit)} · ${value.period_label}`, source: value.evidence_id ?? undefined } : text("Unavailable");

/** A readable representation of every original data section, including chart
 * values. Per-point evidence is not inferred when the report supplied none. */
export function savedReportSections(report: Report, words: PresentationReport | null, options: { exactValues?: boolean; resolve?: EarningsResolver } = {}): SavedReportSection[] {
  // Copy/export retain exact values by default. The narrow saved-report pane
  // opts into compact formatting until the reader requests original numbers.
  const displayValue = options.exactValues === false
    ? (value: number | null | undefined, unit: string) => value == null ? "Unavailable" : formatValue(value, unit)
    : exactValue;
  // A saved peer multiple keeps the original display convention. Rendering
  // every ratio as a percentage made the retained cash-conversion row change
  // meaning even though its native value and source graph were preserved.
  const peerValue = (value: number | null, unit: string, display?: string | null) => display === "multiple" && unit === "ratio"
    ? `${formatMultiple(value)}${options.exactValues !== false && value !== null ? ` (${value} ${unit})` : ""}`
    : displayValue(value, unit);
  const sections: SavedReportSection[] = [];
  if (report.headline.length) sections.push({ title: words?.headline_title || "Headline", columns: ["Line", "Latest", "Prior", "Change"],
    rows: report.headline.map((row) => [text(row.label), cell(row.latest, displayValue), cell(row.prior, displayValue), text(row.change ? displayValue(row.change.value, row.change.unit) : "Unavailable")]) });
  const peerMeaning = report.peer_table?.some((row) => earningsComparisonMetric(row.metric) || ["net_income", "net_income_yoy"].includes(row.metric)
    || row.comparison_status != null || row.comparison_note != null || row.values.some((value) => value.earnings_context != null || value.earnings_scope != null || value.earnings_scope_basis != null));
  if (report.peer_table?.length) sections.push({ title: words?.peer_title || "Peer comparison", columns: ["Measure", "Company", "Reported value", "Period", ...(peerMeaning ? ["Earnings basis", "Comparison qualification"] : [])],
    rows: report.peer_table.flatMap((row) => row.values.map((value) => [text(row.label), text(`${value.ticker} · ${value.company}`),
      { text: `${value.display ? `${value.display} · ` : ""}${peerValue(value.value, value.unit ?? "", value.display)}`, source: value.evidence_id }, text(value.period_label),
      ...(peerMeaning ? [text(peerValueEarningsText(value, options.resolve, options.exactValues !== false)), text(peerRowComparisonText(row, options.resolve))] : [])])) });
  (report.tables ?? []).forEach((table, index) => sections.push({ title: `${words?.table_titles[index] || table.key}${table.scale ? ` · ${table.scale}` : ""}`,
    columns: ["Row", ...table.columns.map((column, position) => `${column}${table.column_periods?.[position] ? ` · ${table.column_periods[position]}` : ""}`)],
    rows: table.rows.map((row) => [text(row.label), ...row.cells.map((value) => text(value === null ? "Unavailable" : value === "" ? "Blank as printed" : value))]) }));
  for (const [key, block] of Object.entries(report.series)) {
    sections.push({ title: `Chart data · ${words?.chart_titles[key] || key}`, columns: ["Period", ...block.lines.map((line) => `${line.label} · ${line.unit || "unit not supplied"}`)],
      rows: block.periods.map((period, index) => [text(period), ...block.lines.map((line) => text(displayValue(line.values[index], line.unit)))]) });
  }
  if (report.sources?.length) sections.push({ title: "Report source values", columns: ["Line", "Period", "Value", "Filing"],
    rows: report.sources.map((source) => [text(source.label), text(source.period_label ?? source.end ?? "Unavailable"),
      { text: displayValue(source.value, source.unit), source: source.evidence_id }, text([source.form, source.accession, source.filed].filter(Boolean).join(" · ") || "Unavailable")]) });
  return sections;
}

export function savedReportText(report: Report, words: PresentationReport | null, resolve?: EarningsResolver): string {
  const sections = savedReportSections(report, words, { resolve });
  return [`Report: ${report.frame.title}`, `${report.ticker} · ${report.company}`, `Statements: ${report.statements.join(", ")} · Periods: ${report.periods.join(", ")}`,
    ...sections.flatMap((section) => ["", section.title, section.columns.join(" | "), ...section.rows.map((row) => row.map((cell) => `${cell.text}${cell.source ? ` [${cell.source}]` : ""}`).join(" | "))]),
    ...(report.notes?.length ? ["", words?.notes_label || "Data notes", ...report.notes] : [])].join("\n");
}
