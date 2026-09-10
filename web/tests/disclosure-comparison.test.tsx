import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { buildDisclosureComparison } from "../src/features/company-disclosures/comparison";
import type { CompanyDisclosuresOut, DisclosureCell, DisclosurePeriod, DisclosureTable } from "../src/features/company-disclosures/models";
import { useEvidenceStore } from "../src/state/evidence";
import { useChatStore } from "../src/state/chat";
import * as disclosureExport from "../src/features/company-disclosures/export";
import { useDisclosureNavigation } from "../src/features/company-disclosures/state";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/company-disclosures/queries", () => ({ useCompanyDisclosures: query }));
import { CompanyDisclosures } from "../src/features/company-disclosures/CompanyDisclosures";

function period(end = "2026-06-30", months: number | null = 3, kind: DisclosurePeriod["kind"] = "duration"): DisclosurePeriod {
  return { header: `${months ?? "Point in time"} · ${end}`, end, months, kind, reason: null };
}
function cell(id: string, printed = "10", kind: DisclosureCell["period_kind"] = "duration"): DisclosureCell {
  const missing = { value: null, unit: "percent" as const, evidence_id: null, reason: "Unavailable" };
  return { printed, value: Number(printed), unit: "USD", evidence_id: id, period_kind: kind, reason: null, share: missing, growth: missing };
}
function source(index: number, periods = [period()]): DisclosureTable {
  const id = `source-${index}`, accession = `filing-${index}`;
  const cells = periods.map((value, column) => cell(`${id}-cell-${column}`, String(index * 10), value.kind));
  return { id, title: `Source table ${index}`, category: "segments", layout_verified: true,
    raw_text: `Source table ${index} | original printed text`, unit_text: "USD in millions", context: `Definition context ${index}`, notes: [`Source qualification ${index}`],
    filing: { ticker: "AAPL", company: "Apple Inc.", cik: 320193, accession, form: "10-Q", filing_date: "2026-08-01", report_date: "2026-06-30", document_id: index, filename: `source-${index}.htm`, doc_type: "primary", source_url: null },
    periods, rows: [{ label: "Same printed label", definition: `Issuer definition ${index}`, definition_evidence_id: `${id}-definition`, cells }],
    evidence_id: `${id}-table`, bundle: { id, title: `Source table ${index}`, ticker: "AAPL", is_synthetic: true,
      citations: [{ n: `${id}-table`, ticker: "AAPL", accession, snippet: "Original table" },
        { n: `${id}-definition`, ticker: "AAPL", accession, snippet: `Issuer definition ${index}` },
        ...cells.map((value) => ({ n: value.evidence_id, ticker: "AAPL", accession, snippet: value.printed }))] } };
}
function response(tables: DisclosureTable[]): CompanyDisclosuresOut {
  return { ticker: "AAPL", company: "Apple Inc.", coverage: "synthetic", source: "DEMO · SYNTHETIC", is_synthetic: true,
    availability: "healthy", message: "Fictional source tables.", notes: ["No cross-filing normalized series."], tables,
    versions: tables.map((table) => ({ accession: table.filing.accession, form: table.filing.form, filing_date: table.filing.filing_date,
      report_date: table.filing.report_date, tables: 1, message: "Source available" })) };
}
function show(tables: DisclosureTable[]) {
  const data = response(tables);
  query.mockReturnValue({ data, isLoading: false, isError: false });
  render(<CompanyDisclosures ticker="AAPL" />);
  fireEvent.click(screen.getByRole("button", { name: "Compare filing versions" }));
  return data;
}
function choose(index: number) { fireEvent.click(screen.getByRole("checkbox", { name: new RegExp(`^Source table ${index} 10-Q`) })); }

beforeEach(() => { useDisclosureNavigation.setState({ views: {} }); useChatStore.getState().reset(); useEvidenceStore.setState({ bundle: null }); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("observed disclosure periods", () => {
  it("keeps three, six, nine and twelve months separate from instant observations on the same day", () => {
    const table = source(1, [period(), period("2026-06-30", 6), period("2026-06-30", 9), period("2026-06-30", 12), period("2026-06-30", null, "instant")]);
    expect(buildDisclosureComparison([table]).groups.map((group) => group.label)).toEqual([
      "3-month periods", "6-month periods", "9-month periods", "12-month periods", "At a point in time"]);
  });
  it("uses a row's explicit instant basis under a duration heading", () => {
    const table = source(1); table.rows[0].cells[0].period_kind = "instant";
    expect(buildDisclosureComparison([table]).groups[0].periods[0]).toMatchObject({ kind: "instant", months: null });
  });
  it("keeps older responses compatible when only the printed column specifies the basis", () => {
    const table = source(1); delete table.rows[0].cells[0].period_kind;
    expect(buildDisclosureComparison([table]).periodCount).toBe(1);
  });
  it.each(["2025-02-29", "2026-02-30", "2026-13-01", "2026-6-30", "not-a-date", null])("withholds an invalid end date %s without borrowing the filing report date", (end) => {
    const table = source(1); table.periods[0].end = end;
    const comparison = buildDisclosureComparison([table]);
    expect([comparison.periodCount, comparison.sources[0].reason]).toEqual([0, expect.stringContaining("unknown or invalid date")]);
  });
  it("accepts an actual leap day", () => {
    expect(buildDisclosureComparison([source(1, [period("2024-02-29")])]).periodCount).toBe(1);
  });
  it("does not choose between duplicate same-date columns in one source", () => {
    const comparison = buildDisclosureComparison([source(1, [period(), period()])]);
    expect([comparison.periodCount, comparison.sources[0].reason]).toEqual([0, expect.stringContaining("repeats a date")]);
  });
  it("withholds unknown row basis instead of applying the duration heading", () => {
    const table = source(1); table.rows[0].cells[0].period_kind = "unknown";
    expect(buildDisclosureComparison([table]).periodCount).toBe(0);
  });
  it("withholds a source whose row widths do not match the columns", () => {
    const table = source(1); table.rows[0].cells.push(cell("unplaced"));
    expect(buildDisclosureComparison([table]).sources[0].reason).toContain("verified alignment");
  });
  it("retains same-date revisions and different units as separate source rows", () => {
    const first = source(1), second = source(2); second.rows[0].cells[0].unit = "customers";
    const comparison = buildDisclosureComparison([first, second]);
    expect(comparison.sources.map((entry) => [...entry.rows[0].cells.values()].map((value) => [value.cell.printed, value.cell.unit]))).toEqual([[["10", "USD"]], [["20", "customers"]]]);
  });
  it("shows no more than four tables and eight observed periods without mutating the sources", () => {
    const tables = Array.from({ length: 5 }, (_, index) => source(index + 1, Array.from({ length: 10 }, (_, year) => period(`${2017 + year}-06-30`))));
    const before = structuredClone(tables), comparison = buildDisclosureComparison(tables);
    expect([comparison.sources.length, comparison.periodCount, comparison.omittedPeriods, comparison.omittedTables, tables]).toEqual([4, 8, 2, 1, before]);
  });
});

describe("filing-version comparison", () => {
  it("limits selection to four tables and permits replacing a selected source", () => {
    show(Array.from({ length: 5 }, (_, index) => source(index + 1)));
    for (const index of [1, 2, 3, 4]) choose(index);
    expect(screen.getByRole("checkbox", { name: /^Source table 5 10-Q/ })).toBeDisabled();
    choose(1);
    expect(screen.getByRole("checkbox", { name: /^Source table 5 10-Q/ })).toBeEnabled();
  });
  it("keeps printed zero, dash and blank distinct and opens the exact selected source", () => {
    const table = source(2);
    table.rows = ["0", "—", ""].map((printed, index) => ({ label: `Printed row ${index}`, definition: null, definition_evidence_id: null,
      cells: [{ ...table.rows[0].cells[0], evidence_id: `printed-${index}`, printed, value: printed === "0" ? 0 : null }] }));
    table.bundle.citations.push(...table.rows.map((row) => ({ n: row.cells[0].evidence_id, ticker: "AAPL", accession: "filing-2", snippet: row.cells[0].printed, value: row.cells[0].value })));
    show([table]); choose(2);
    const buttons = screen.getAllByRole("button", { name: /^Open filing-2 · Source table 2 · Printed row/ });
    expect(buttons.map((button) => button.textContent)).toEqual(["0", "—", "Blank"]);
    fireEvent.click(buttons[0]);
    expect([useEvidenceStore.getState().bundle, useChatStore.getState().evidence?.n, useChatStore.getState().questionsAsked]).toEqual([table.bundle, table.rows[0].cells[0].evidence_id, 0]);
  });
  it("shows both versions of the same date and keeps each issuer definition", () => {
    show([source(1), source(2)]); choose(1); choose(2);
    const table = screen.getByRole("region", { name: "3-month periods comparison table" });
    expect(within(table).getAllByRole("rowheader", { name: /Same printed label/ })).toHaveLength(2);
    for (const disclosure of within(table).getAllByText("Issuer's definition")) fireEvent.click(disclosure);
    expect([screen.getByText("Issuer definition 1"), screen.getByText("Issuer definition 2")]).toHaveLength(2);
    expect(within(table).getAllByRole("button", { name: /^Open filing-[12] · Source table/ }).map((button) => button.textContent)).toEqual(["10", "20"]);
  });
  it.each([
    { printed: "25,000", value: 25_000_000_000, unit: "USD", context: "USD in millions", normalized: "25,000,000,000 USD normalized" },
    { printed: "2.4", value: 2_400_000, unit: "customers", context: "Customers in millions", normalized: "2,400,000 customers normalized" },
  ])("labels $unit normalization separately from the printed scaled value", (value) => {
    const table = source(1); table.unit_text = value.context; table.rows[0].cells[0] = { ...table.rows[0].cells[0], printed: value.printed, value: value.value, unit: value.unit };
    show([table]); choose(1);
    expect(screen.getByRole("button", { name: /^Open filing-1 · Source table/ })).toHaveTextContent(value.printed);
    expect(screen.getByText(value.normalized)).toBeVisible();
  });
  it("keeps a normalization warning from presenting an ambiguous normalized amount", () => {
    const table = source(1); table.rows[0].cells[0].reason = "The printed unit is ambiguous.";
    show([table]); choose(1);
    expect(screen.getByText("Normalized value unavailable")).toBeVisible();
  });
  it("opens the exact older original table when comparison alignment is ambiguous", () => {
    const older = source(2); older.layout_verified = false;
    show([source(1), older]); choose(2);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open original table" }));
    expect(screen.getByLabelText("Filing version")).toHaveValue("filing-2");
    expect(screen.getByRole("heading", { name: "Source table 2" })).toBeVisible();
    expect(screen.getByText(older.raw_text)).toBeVisible();
  });
  it("exports the original selected table without constructing a merged CSV", () => {
    const download = vi.spyOn(disclosureExport, "downloadDisclosure").mockImplementation(() => undefined);
    const selected = source(2), data = show([source(1), selected]); choose(2);
    fireEvent.click(screen.getByRole("button", { name: "Export table CSV" }));
    expect(download).toHaveBeenCalledWith(data, selected);
  });
  it("states when older observed periods are outside the comparison window", () => {
    show([source(1, Array.from({ length: 10 }, (_, year) => period(`${2017 + year}-06-30`)))]); choose(1);
    expect(screen.getByText(/eight most recent observed periods/)).toHaveTextContent("2 older periods remain");
    expect(screen.getAllByRole("columnheader")).toHaveLength(9);
  });
});
