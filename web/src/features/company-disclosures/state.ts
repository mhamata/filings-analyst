import { create } from "zustand";
import { comparisonTableKey, MAX_COMPARISON_TABLES } from "./comparison";
import type { CompanyDisclosuresOut, DisclosureTable, DisclosureView } from "./models";

export interface DisclosureTableChoice { key: string; periods: string }
export interface DisclosureNavigation {
  accession: string;
  category: "all" | "segments" | "operating_metrics";
  table: DisclosureTableChoice | null;
  mode: "original" | "comparison";
  selectedTables: DisclosureTableChoice[];
  valueView: DisclosureView;
  needsTableChoice: boolean;
  notice: string | null;
}

export const emptyDisclosureNavigation: DisclosureNavigation = {
  accession: "", category: "all", table: null, mode: "original", selectedTables: [], valueView: "printed", needsTableChoice: false, notice: null,
};

export const disclosureScopeKey = (data: Pick<CompanyDisclosuresOut, "ticker" | "is_synthetic">) => JSON.stringify([data.ticker, data.is_synthetic]);

/** Retain navigation identifiers only. Source values, prose and bundles stay
 * in the ordinary query cache; neither this store nor its keys use storage. */
export function disclosureTableChoice(table: DisclosureTable): DisclosureTableChoice {
  return { key: comparisonTableKey(table), periods: JSON.stringify([
    table.periods.map((period) => [period.end, period.kind, period.months]),
    table.rows.map((row) => row.cells.map((cell) => [cell.period_kind ?? null, cell.unit, cell.evidence_id])),
  ]) };
}

function matchesChoice(choice: DisclosureTableChoice, table: DisclosureTable): boolean {
  const current = disclosureTableChoice(table);
  return choice.key === current.key && choice.periods === current.periods;
}

export function supportsDisclosureView(table: DisclosureTable, view: "share" | "growth"): boolean {
  return table.layout_verified && table.rows.some((row) => row.cells.some((cell) => cell[view].value !== null));
}

/** A refreshed corpus can remove a table or change its parsed period basis.
 * Drop that choice visibly; never restore it onto a different filing/cell. */
export function reconcileDisclosureNavigation(data: CompanyDisclosuresOut, previous: DisclosureNavigation): DisclosureNavigation {
  const next = { ...previous, selectedTables: previous.selectedTables.slice(0, MAX_COMPARISON_TABLES) };
  const hadVersion = Boolean(previous.accession);
  const version = data.versions.find((entry) => entry.accession === previous.accession);
  if (!version && hadVersion) {
    next.accession = ""; next.table = null; next.needsTableChoice = true; next.valueView = "printed";
    next.notice = "The previously selected filing is no longer available in this source response. Choose a filing and table to continue.";
  } else if (!hadVersion && !previous.needsTableChoice) {
    next.accession = (data.versions.find((entry) => entry.tables > 0 || (entry.narrative_metrics ?? 0) > 0) ?? data.versions[0])?.accession ?? "";
  }
  const eligible = data.tables.filter((table) => table.filing.ticker === data.ticker && table.bundle.ticker === data.ticker
    && table.bundle.is_synthetic === data.is_synthetic && data.versions.some((entry) => entry.accession === table.filing.accession));
  const candidates = eligible.filter((table) => table.filing.accession === next.accession && (next.category === "all" || table.category === next.category));
  let selected = previous.table ? candidates.find((table) => matchesChoice(previous.table!, table)) : undefined;
  if (previous.table && !selected && version) {
    next.table = null; next.needsTableChoice = true; next.valueView = "printed";
    next.notice = "The selected table or its period/source identities changed. Choose a table again; the earlier selection was cleared.";
  } else if (!next.table && !next.needsTableChoice) {
    selected = candidates[0]; next.table = selected ? disclosureTableChoice(selected) : null;
  }
  next.selectedTables = next.selectedTables.filter((choice, index, all) => all.findIndex((entry) => entry.key === choice.key) === index
    && eligible.some((table) => matchesChoice(choice, table)));
  if (next.selectedTables.length !== previous.selectedTables.length) {
    next.notice = "Some selected comparison tables or their period/source identities are no longer available. Those selections were cleared.";
  }
  if (!selected || next.valueView !== "printed" && !supportsDisclosureView(selected, next.valueView)) next.valueView = "printed";
  return JSON.stringify(next) === JSON.stringify(previous) ? previous : next;
}

export const useDisclosureNavigation = create<{
  views: Record<string, DisclosureNavigation>;
  save: (key: string, view: DisclosureNavigation) => void;
  clearSynthetic: () => void;
}>()((set) => ({
  views: {},
  // Keep the last twenty company/mode contexts, not an unbounded corpus cache.
  save: (key, view) => set((state) => ({ views: Object.fromEntries([
    ...Object.entries(state.views).filter(([existing]) => existing !== key).slice(-19), [key, view],
  ]) })),
  clearSynthetic: () => set((state) => ({ views: Object.fromEntries(Object.entries(state.views).filter(([key]) => {
    try { const identity: unknown = JSON.parse(key); return !Array.isArray(identity) || identity[1] !== true; }
    catch { return true; }
  })) })),
}));
