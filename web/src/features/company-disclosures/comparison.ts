import type { DisclosureCell, DisclosurePeriod, DisclosureRow, DisclosureTable } from "./models";

export const MAX_COMPARISON_TABLES = 4;
export const MAX_COMPARISON_PERIODS = 8;
const DURATIONS = [3, 6, 9, 12] as const;

export interface ObservedPeriod {
  key: string; end: string; kind: "duration" | "instant"; months: number | null;
}
export interface ComparedCell { cell: DisclosureCell; header: string; period: ObservedPeriod }
export interface ComparedRow { row: DisclosureRow; index: number; cells: Map<string, ComparedCell> }
export interface ComparedTable { key: string; table: DisclosureTable; rows: ComparedRow[]; reason: string | null }
export interface ComparisonGroup { key: string; label: string; periods: ObservedPeriod[] }

/** A table's identity includes its filing and document, even when labels repeat. */
export function comparisonTableKey(table: DisclosureTable): string {
  return JSON.stringify([table.filing.ticker, table.filing.accession, table.filing.document_id,
    table.filing.filename, table.id, table.evidence_id]);
}

function validDate(value: string | null): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

/** Row-specific instant observations can sit under a duration table heading. */
function observedPeriod(period: DisclosurePeriod, cell: DisclosureCell): ObservedPeriod | null {
  if (!validDate(period.end)) return null;
  const kind = cell.period_kind ?? period.kind;
  if (kind === "instant") return { key: `instant:${period.end}`, kind, end: period.end, months: null };
  if (kind !== "duration" || !DURATIONS.some((months) => months === period.months)) return null;
  return { key: `duration:${period.months}:${period.end}`, kind, end: period.end, months: period.months };
}

function comparedTable(table: DisclosureTable): ComparedTable {
  const source: ComparedTable = { key: comparisonTableKey(table), table, rows: [], reason: null };
  const unavailable = (reason: string): ComparedTable => ({ ...source, rows: [], reason });
  if (!table.layout_verified) return unavailable("Column alignment is ambiguous in this source.");
  if (!table.periods.length || !table.rows.length) return unavailable("This source has no dated rows to place in the comparison.");
  for (const [index, row] of table.rows.entries()) {
    if (row.cells.length !== table.periods.length) return unavailable("The printed row and period columns do not have a verified alignment.");
    const cells = new Map<string, ComparedCell>();
    for (const [column, cell] of row.cells.entries()) {
      const period = observedPeriod(table.periods[column], cell);
      if (!period) return unavailable("A column has an unknown or invalid date or period basis. Its position is not inferred from the filing report date.");
      if (cells.has(period.key)) return unavailable("This source repeats a date with the same period basis. The columns cannot be placed without choosing between them.");
      cells.set(period.key, { cell, period, header: table.periods[column].header });
    }
    // Duplicate row labels remain separate rows, including inside one table.
    source.rows.push({ row, index, cells });
  }
  return source;
}

/** Compare observed columns without stitching metric identities or calculating across sources. */
export function buildDisclosureComparison(tables: readonly DisclosureTable[]) {
  const sources = tables.slice(0, MAX_COMPARISON_TABLES).map(comparedTable);
  const observed = new Map<string, ObservedPeriod>();
  for (const source of sources) for (const row of source.rows) for (const cell of row.cells.values()) observed.set(cell.period.key, cell.period);
  const periods = [...observed.values()].sort((a, b) => b.end.localeCompare(a.end)
    || a.kind.localeCompare(b.kind) || (a.months ?? 0) - (b.months ?? 0)).slice(0, MAX_COMPARISON_PERIODS);
  const groups: ComparisonGroup[] = [
    ...DURATIONS.map((months) => ({ key: `duration:${months}`, label: `${months}-month periods`,
      periods: periods.filter((period) => period.kind === "duration" && period.months === months) })),
    { key: "instant", label: "At a point in time", periods: periods.filter((period) => period.kind === "instant") },
  ].filter((group) => group.periods.length > 0);
  return { sources, groups, omittedPeriods: Math.max(0, observed.size - periods.length),
    omittedTables: Math.max(0, tables.length - MAX_COMPARISON_TABLES), periodCount: periods.length };
}
