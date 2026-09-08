// Report words and figures, mirroring fa/present/report_text.py so the same
// cell reads the same in both front ends. Everything here is pure: the
// components decide layout, this module decides text and which charts exist.
import type {
  AnswerResult,
  Citation,
  ExtractedTable,
  HeadlineRow,
  PeerValue,
  PresentationReport,
  Report,
  ReportSource,
  SeriesBlock,
  SeriesLine,
} from "../api/answers";
import { formatMultiple } from "./format";

export const MISSING_VALUE = "—";
export const DERIVED_TAG = "derived";
export const DERIVED_YTD_NOTE = " · derived from year-to-date";
export const DERIVED_Q4_NOTE = " · derived Q4";
export const FACTS_OPEN_LABEL = "Open";
export const FACTS_COLUMNS = ["Id", "Line", "Period", "Value", "Filing"] as const;
export const HEADLINE_LINE_COLUMN = "Line";
export const HEADLINE_CHANGE_COLUMN = "Change";
export const PEER_TITLE = "Side by side · latest quarter of each company";
export const PEER_MEASURE_COLUMN = "Measure";
export const TABLE_ROW_COLUMN = "Row";
export const NOTES_LABEL = "Data notes";
export const USD_UNIT_NOTE = " (US$ billions)";
export const MAX_TABLES = 3;
export const MAX_TABLE_ROWS = 14;

export const CHART_TITLES: Record<string, string> = {
  income: "Income statement",
  margins: "Margins",
  balance: "Balance sheet",
  cash_flow: "Cash flow",
};

/** Which charts belong to which requested statement, in drawing order. */
export const CHARTS_FOR_STATEMENT: Record<string, readonly string[]> = {
  income: ["income", "margins"],
  balance: ["balance"],
  cash_flow: ["cash_flow"],
};

/** A narrative that carries its own "Data notes:" section makes the report's
 *  notes block redundant. */
const NOTES_HEADING_RE = /^Data notes:/m;

const withDecimals = (value: number, digits: number): string =>
  value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });

/** Python's `{number:g}`: six significant digits, exponent form outside 1e-4..1e6. */
function formatGeneral(number: number): string {
  if (number === 0) return "0";
  const exponent = Math.floor(Math.log10(Math.abs(number)));
  if (exponent < -4 || exponent >= 6) {
    return number
      .toExponential(5)
      .replace(/\.?0+e/, "e")
      .replace(/e([+-])(\d)$/, "e$10$2");
  }
  return String(Number(number.toPrecision(6)));
}

/** A figure the way the report card shows it: scaled money, percents,
 *  points, per-share amounts, share counts, counts. */
export function formatValue(value: number | null | undefined, unit: string): string {
  if (value === null || value === undefined) return MISSING_VALUE;
  const number = Number(value);
  if (!Number.isFinite(number)) return MISSING_VALUE;
  const sign = number < 0 ? "-" : "";
  const magnitude = Math.abs(number);
  switch (unit) {
    case "USD":
      if (magnitude >= 1e9) return `${sign}$${withDecimals(magnitude / 1e9, 1)}B`;
      if (magnitude >= 1e6) return `${sign}$${withDecimals(magnitude / 1e6, 1)}M`;
      return `${sign}$${withDecimals(magnitude, 0)}`;
    case "ratio": {
      const percent = number * 100, rounded = percent.toFixed(1);
      // Fixed decimals hid small reported ratios as positive or negative
      // zero. Keep ordinary percentages unchanged and reveal a nonzero
      // amount with the same significant-digit convention as other figures.
      return `${number !== 0 && Number(rounded) === 0 ? formatGeneral(percent) : rounded}%`;
    }
    case "pp":
      return `${number >= 0 ? "+" : ""}${number.toFixed(1)} pp`;
    case "USD/shares":
      return `${sign}$${withDecimals(magnitude, 2)}`;
    case "shares":
      return magnitude >= 1e9 ? `${sign}${withDecimals(magnitude / 1e9, 2)}B` : `${sign}${withDecimals(magnitude / 1e6, 1)}M`;
    case "periods":
      return String(Math.round(number));
    default:
      return formatGeneral(number);
  }
}

export type ChangeDirection = "up" | "down" | "flat";

export interface ChangeCell {
  text: string;
  direction: ChangeDirection;
}

type Change = { value: number; unit: string } | null | undefined;

/** Zero counts as up, as on the card. */
export function changeDirection(change: Change): ChangeDirection {
  if (!change || change.value === null || change.value === undefined || !Number.isFinite(Number(change.value))) return "flat";
  return Number(change.value) >= 0 ? "up" : "down";
}

/** The change cell: an arrow (a financial delta marker, the one place arrows
 *  appear) and the size, in points for pp changes and in percent otherwise. */
export function changeText(change: Change): ChangeCell {
  const direction = changeDirection(change);
  if (direction === "flat" || !change) return { text: MISSING_VALUE, direction: "flat" };
  const magnitude = Math.abs(Number(change.value));
  const shown = change.unit === "pp" ? `${magnitude.toFixed(1)} pp` : `${(magnitude * 100).toFixed(1)}%`;
  return { text: `${direction === "up" ? "▲" : "▼"} ${shown}`, direction };
}

/** A computed figure (gross margin, free cash flow) cites a D id. */
export const isDerivedId = (id: string | null | undefined): boolean => (id ?? "").toUpperCase().startsWith("D");

// ---- headline table ----

export function headlineLabels(rows: readonly HeadlineRow[]): { latest: string; prior: string } {
  const latest = rows[0]?.latest?.period_label || "Latest";
  const prior = rows.find((row) => row.prior)?.prior?.period_label || "Prior";
  return { latest, prior };
}

/** "Headline · Q3 2026 vs Q3 2025", or null when there are no rows. */
export function headlineTitle(report: Report): string | null {
  const rows = report.headline ?? [];
  if (!rows.length) return null;
  const { latest, prior } = headlineLabels(rows);
  return `Headline · ${latest} vs ${prior}`;
}

// ---- charts ----

export type ChartKind = "usd" | "ratio" | "plain";

export interface ChartPoint {
  period: string;
  [line: string]: number | null | string;
}

export interface ChartBlock {
  key: string;
  title: string;
  kind: ChartKind;
  lines: SeriesLine[];
  points: ChartPoint[];
}

function linesOf(block: SeriesBlock | undefined): SeriesLine[] {
  return (block?.lines ?? []).filter((line) => line && typeof line === "object");
}

/** USD-only blocks are plotted in billions; ratio-only blocks as percents;
 *  a mixed block keeps raw values. */
export function chartKind(block: SeriesBlock): ChartKind {
  const units = new Set(linesOf(block).map((line) => line.unit));
  if (units.size === 1 && units.has("ratio")) return "ratio";
  if ([...units].every((unit) => unit === "USD")) return "usd";
  return "plain";
}

export function chartUnitNote(block: SeriesBlock): string {
  return chartKind(block) === "usd" ? USD_UNIT_NOTE : "";
}

export function chartTitle(key: string, block: SeriesBlock): string {
  return `${CHART_TITLES[key] ?? key}${chartUnitNote(block)}`;
}

/** The chart keys a report draws, one per requested statement section. */
export function chartKeys(report: Report): string[] {
  const series = report.series ?? {};
  const statements = report.statements?.length ? report.statements : Object.keys(CHARTS_FOR_STATEMENT);
  const keys: string[] = [];
  for (const statement of statements) {
    for (const key of CHARTS_FOR_STATEMENT[statement] ?? []) {
      if (key in series && !keys.includes(key)) keys.push(key);
    }
  }
  return keys;
}

/** The chart blocks that carry one line, reduced to that line (a change
 *  question focuses on the line that moved). */
export function focusSeries(report: Report, line: string): Record<string, SeriesBlock> {
  for (const [key, block] of Object.entries(report.series ?? {})) {
    const lines = linesOf(block).filter((entry) => entry.key === line);
    if (lines.length) return { [key]: { ...block, lines } };
  }
  return {};
}

export function blockHasValues(block: SeriesBlock): boolean {
  const periods = block.periods ?? [];
  return linesOf(block).some((line) => (line.values ?? []).slice(0, periods.length).some((value) => value !== null && value !== undefined));
}

function chartPoints(block: SeriesBlock, kind: ChartKind): ChartPoint[] {
  // Divide rather than multiply by 1e-9: 111184e6 / 1e9 is exactly 111.184.
  const divisor = kind === "usd" ? 1e9 : 1;
  return (block.periods ?? []).map((period, index) => {
    const point: ChartPoint = { period };
    for (const line of linesOf(block)) {
      const value = line.values?.[index];
      point[line.key] = value === null || value === undefined ? null : Number(value) / divisor;
    }
    return point;
  });
}

/** The charts the card draws, in order: the one line a change question
 *  focuses on, none for a compact follow-up, else one chart per requested
 *  statement section. Titles come from the presentation when it sent them. */
export function chartBlocks(report: Report, titles?: Record<string, string> | null): ChartBlock[] {
  const focus = report.focus_chart;
  const available = focus ? focusSeries(report, String(focus)) : (report.series ?? {});
  let keys: string[];
  if (titles) keys = Object.keys(titles).filter((key) => key in available);
  else if (focus) keys = Object.keys(available);
  else if (report.compact) keys = [];
  else keys = chartKeys(report);
  return keys.flatMap((key) => {
    const block = available[key];
    if (!block || !blockHasValues(block)) return [];
    const kind = chartKind(block);
    return [{ key, title: titles?.[key] ?? chartTitle(key, block), kind, lines: linesOf(block), points: chartPoints(block, kind) }];
  });
}

/** The presentation's chart_titles, rebuilt on this side. */
export function chartTitles(report: Report): Record<string, string> {
  return Object.fromEntries(chartBlocks(report).map((block) => [block.key, block.title]));
}

// ---- facts table ----

/** "Facts used · 2 statement cells from 2 filings", or null without sources. */
export function factsSummary(report: Report): string | null {
  const sources = report.sources ?? [];
  if (!sources.length) return null;
  const filings = new Set(sources.map((row) => row.accession).filter(Boolean)).size;
  return `Facts used · ${sources.length} statement cells from ${filings} ${filings === 1 ? "filing" : "filings"}`;
}

/** " · derived from year-to-date" or " · derived Q4" for a derived quarter
 *  cell (a cell-level derivation, unlike the D ids of computed figures). */
export function derivedNote(row: Pick<ReportSource, "derived" | "derived_from">): string {
  if (!row.derived) return "";
  return row.derived_from === "year_to_date" ? DERIVED_YTD_NOTE : DERIVED_Q4_NOTE;
}

/** "10-Q · filed 2026-07-31 · derived from year-to-date"; either part may be absent. */
export function factsFilingText(row: ReportSource): string {
  const bits = [row.form ?? "", row.filed ? `filed ${row.filed}` : ""].filter(Boolean);
  return `${bits.join(" · ")}${derivedNote(row)}`;
}

export function factsPeriod(row: ReportSource): string {
  return row.period_label || row.end || "";
}

/** The anchor a [F8] chip scrolls to: src-{answerId}-f8. */
export function factsRowId(answerId: string, evidenceId: string): string {
  const slug = evidenceId.toLowerCase().replace(/[^a-z0-9_-]/g, "") || "unknown";
  return `src-${answerId}-${slug}`;
}

// ---- report cells as evidence ----

/** A report cell as the citation the evidence pane shows when the narrative
 *  never cited it (a headline prior-quarter cell, a peer cell). The facts
 *  row is preferred because it carries the filing; a headline or peer cell
 *  carries the figure and its period only. A D id is a computed figure whose
 *  formula the report does not repeat. Null when no cell carries the id. */
export function reportCellCitation(report: Report | null | undefined, id: string): Citation | null {
  if (!report || !id) return null;
  const wanted = id.toUpperCase();
  const matches = (candidate: string | null | undefined): boolean => (candidate ?? "").toUpperCase() === wanted;
  const kind = isDerivedId(id) ? "derived_fact" : "structured_fact";
  // A grouped report source may omit its own issuer. Keep that absence until
  // its original citation supplies ownership; the group label is not a ticker.
  const identity = /^[A-Z0-9][A-Z0-9.-]{0,11}$/.test(report.ticker) ? { company: report.company, ticker: report.ticker } : {};
  const row = (report.sources ?? []).find((source) => matches(source.evidence_id));
  if (row) {
    // A derived-quarter summary names an associated filing, not a directly
    // filed amount. Its original report row keeps that filing context; the
    // citation's complete input graph owns each actual source identity.
    const derived = row.derived || isDerivedId(row.evidence_id);
    return {
      n: row.evidence_id,
      ...identity,
      metric: row.label,
      value: row.value,
      unit: row.unit,
      period_end: row.end ?? null,
      period_label: row.period_label ?? null,
      form: derived ? "derived" : row.form ?? null,
      filed_date: derived ? null : row.filed ?? null,
      accession: derived ? null : row.accession ?? null,
      url: derived ? null : row.url ?? null,
      ...(derived ? { derived: true } : {}),
      evidence_span: { kind: derived ? "derived_fact" : kind, value: row.value, unit: row.unit, period_end: row.end ?? undefined },
    };
  }
  for (const peer of report.peer_table ?? []) {
    const cell = (peer.values ?? []).find((value) => matches(value.evidence_id));
    if (cell) {
      return {
        n: cell.evidence_id,
        company: cell.company || report.company,
        ticker: cell.ticker || report.ticker,
        metric: peer.label || peer.metric,
        value: cell.value,
        unit: cell.unit ?? null,
        period_label: cell.period_label,
        earnings_scope: cell.earnings_scope,
        earnings_scope_basis: cell.earnings_scope_basis,
        earnings_context: cell.earnings_context,
        evidence_span: { kind, value: cell.value, unit: cell.unit ?? undefined, display: cell.display ?? undefined,
          earnings_scope: cell.earnings_scope, earnings_scope_basis: cell.earnings_scope_basis, earnings_context: cell.earnings_context },
      };
    }
  }
  for (const line of report.headline ?? []) {
    for (const cell of [line.latest, line.prior]) {
      if (!cell?.evidence_id || !matches(cell.evidence_id)) continue;
      return {
        n: cell.evidence_id,
        ...identity,
        metric: line.label,
        value: cell.value,
        unit: cell.unit,
        period_label: cell.period_label,
        evidence_span: { kind, value: cell.value, unit: cell.unit },
      };
    }
  }
  return null;
}

/** The evidence a marker opens: the answer's own citation, else the report
 *  cell behind a chip the narrative never cited. Null means the pane has
 *  nothing to show for it, and the chip renders inert. */
export function evidenceCitation(result: Pick<AnswerResult, "citations" | "report">, n: string): Citation | null {
  return result.citations.find((citation) => String(citation.n) === n) ?? reportCellCitation(result.report, n);
}

// ---- peer and extracted tables ----

/** Preserve small nonzero multiples; everything else uses its stated unit. */
export function peerValueText(value: PeerValue): string {
  if (value.display === "multiple") return formatMultiple(value.value);
  return formatValue(value.value, value.unit || "ratio");
}

export function tableTitle(table: Pick<ExtractedTable, "scale">): string {
  return `Table read from the filing (figures in ${table.scale})`;
}

export function tableTitles(report: Report): string[] {
  return (report.tables ?? []).slice(0, MAX_TABLES).map(tableTitle);
}

/** React keys for the extracted tables: a table's own key when it is unique,
 *  else the key with its position, so two tables the filer keyed the same
 *  still render as two. */
export function tableKeys(tables: readonly Pick<ExtractedTable, "key">[]): string[] {
  const counts = new Map<string, number>();
  for (const table of tables) counts.set(table.key, (counts.get(table.key) ?? 0) + 1);
  return tables.map((table, index) => (table.key && counts.get(table.key) === 1 ? table.key : `${table.key || "table"}-${index}`));
}

// ---- notes ----

export function hasNotesHeading(answer: string): boolean {
  return NOTES_HEADING_RE.test(answer);
}

/** The report's data notes show when the presentation says so: it applied
 *  the "Data notes:" rule to the narrative in tested Python. Without that
 *  flag the same rule runs here on the narrative; failing both, the notes
 *  show. */
export function showNotes(report: Report, answer: string | null | undefined, words?: PresentationReport | null): boolean {
  if (!report.notes?.length) return false;
  if (typeof words?.show_notes === "boolean") return words.show_notes;
  if (typeof answer === "string") return !hasNotesHeading(answer);
  return true;
}

// ---- the words for one report ----

/** presentation.report with every title nullable: the API sends null for an
 *  element that does not render, and the fallback mirrors that. */
export interface ReportWords {
  headline_title: string | null;
  facts_summary: string | null;
  peer_title: string | null;
  table_titles: string[];
  chart_titles: Record<string, string>;
  notes_label: string;
}

/** Mirror of fa/present/report_text.present_report for a result that arrived
 *  without its presentation: the peer table replaces extracted tables, which
 *  replace the headline table; compact follow-ups hide the headline table and
 *  the charts unless a focus line is set; a synthetic report lists no facts. */
export function fallbackReportWords(report: Report, { synthetic = false }: { synthetic?: boolean } = {}): ReportWords {
  const hasPeer = Boolean(report.peer_table?.length);
  const hasTables = Boolean(report.tables?.length);
  const compact = Boolean(report.compact);
  const showsHeadline = !hasPeer && !hasTables && !compact;
  return {
    headline_title: showsHeadline ? headlineTitle(report) : null,
    facts_summary: synthetic ? null : factsSummary(report),
    peer_title: hasPeer && report.companies?.length ? PEER_TITLE : null,
    table_titles: hasTables && !hasPeer ? tableTitles(report) : [],
    chart_titles: chartTitles(report),
    notes_label: NOTES_LABEL,
  };
}

export function reportWords(report: Report, presentation: PresentationReport | null | undefined, options: { synthetic?: boolean } = {}): ReportWords {
  if (!presentation) return fallbackReportWords(report, options);
  return {
    headline_title: presentation.headline_title || null,
    facts_summary: presentation.facts_summary || null,
    peer_title: presentation.peer_title || null,
    table_titles: presentation.table_titles ?? [],
    chart_titles: presentation.chart_titles ?? {},
    notes_label: presentation.notes_label || NOTES_LABEL,
  };
}
