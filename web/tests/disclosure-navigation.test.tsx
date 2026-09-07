import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CompanyDisclosuresOut, DisclosureTable } from "../src/features/company-disclosures/models";
import { disclosureScopeKey, emptyDisclosureNavigation, useDisclosureNavigation } from "../src/features/company-disclosures/state";
import { useChatStore } from "../src/state/chat";
import { useEvidenceStore } from "../src/state/evidence";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/company-disclosures/queries", () => ({ useCompanyDisclosures: query }));
import { CompanyDisclosures } from "../src/features/company-disclosures/CompanyDisclosures";

function source(id: number, year: number, ticker = "AAPL", synthetic = false): DisclosureTable {
  const accession = `exact-${ticker}-${year}`, end = `${year}-06-30`;
  return { id: `table-${id}`, title: `Reported table ${id}`, category: id === 3 ? "operating_metrics" : "segments",
    periods: [{ header: `Six months ended ${end}`, end, kind: "duration", months: 6, reason: null }],
    unit_text: "USD", context: "Do not retain this source prose in view state.", raw_text: "Platforms | 200", layout_verified: true, notes: [],
    filing: { ticker, company: `${ticker} company`, cik: 1, accession, form: "10-Q", filing_date: `${year}-07-30`, report_date: end, document_id: id, filename: `table-${id}.htm`, doc_type: "primary", source_url: null },
    rows: [{ label: "Platforms", definition: null, definition_evidence_id: null, cells: [{ printed: "200", value: 200, unit: "USD", evidence_id: `F${id}`, reason: null,
      share: { value: 25, unit: "percent", evidence_id: `D${id}`, reason: null }, growth: { value: null, unit: "percent", evidence_id: null, reason: "No prior column" } }] }],
    evidence_id: `T${id}`, bundle: { id: `bundle-${ticker}-${year}-${id}`, title: `Reported table ${id}`, ticker, is_synthetic: synthetic,
      citations: [{ n: `T${id}`, ticker, accession, snippet: "Platforms | 200" }, { n: `F${id}`, ticker, accession, value: 200, unit: "USD" }, { n: `D${id}`, ticker, accession, derived: true, value: 25, inputs: [`F${id}`], formula: "Source-supported share example" }] } };
}
function response(ticker = "AAPL", synthetic = false): CompanyDisclosuresOut {
  return { ticker, company: `${ticker} company`, source: "Source tables", is_synthetic: synthetic, coverage: synthetic ? "synthetic" : "indexed_passages", availability: "degraded", message: "Bounded original sources", notes: [],
    versions: [2026, 2025, 2024].map((year) => ({ accession: `exact-${ticker}-${year}`, form: "10-Q", filing_date: `${year}-07-30`, report_date: `${year}-06-30`, tables: year === 2026 ? 1 : year === 2025 ? 2 : 0, message: "No table in available passages" })),
    tables: [source(1, 2026, ticker, synthetic), source(2, 2025, ticker, synthetic), source(3, 2025, ticker, synthetic)] };
}
const ready = (data: CompanyDisclosuresOut) => ({ data, isLoading: false, isError: false, error: null, refetch: vi.fn() });

// Match the actual shell: opening evidence unmounts the company view, then
// returning to Company creates a fresh component with the same source query.
function PaneHarness() {
  const pane = useChatStore((state) => state.etab);
  return pane === "company" ? <CompanyDisclosures ticker="AAPL" /> : <button onClick={() => useChatStore.getState().setEtab("company")}>Return to company</button>;
}
function chooseOlderTable() {
  fireEvent.change(screen.getByLabelText("Filing version"), { target: { value: "exact-AAPL-2025" } });
  fireEvent.change(screen.getByLabelText("Disclosure type"), { target: { value: "operating_metrics" } });
}
function compare() { fireEvent.click(screen.getByRole("button", { name: "Compare filing versions" })); }
function choose(id: number) { fireEvent.click(screen.getByRole("checkbox", { name: new RegExp(`^Reported table ${id} `) })); }

beforeEach(() => {
  query.mockReturnValue(ready(response())); useDisclosureNavigation.setState({ views: {} });
  useChatStore.getState().reset(); useEvidenceStore.setState({ bundle: null });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("disclosure research navigation", () => {
  it("restores the older filing, category, exact table and share view after opening its evidence", () => {
    render(<PaneHarness />); chooseOlderTable();
    fireEvent.click(screen.getByRole("button", { name: "Share of reported total" }));
    fireEvent.click(screen.getByRole("button", { name: "Open Platforms Six months ended 2025-06-30 share calculation" }));
    expect(useEvidenceStore.getState().bundle?.citations[0].accession).toBe("exact-AAPL-2025");
    fireEvent.click(screen.getByRole("button", { name: "Return to company" }));
    expect([screen.getByLabelText("Filing version"), screen.getByLabelText("Disclosure type"), screen.getByLabelText("Table")].map((element) => (element as HTMLSelectElement).value)).toEqual(["exact-AAPL-2025", "operating_metrics", "table-3"]);
    expect(screen.getByRole("button", { name: "Share of reported total" })).toHaveAttribute("aria-pressed", "true");
    expect(useChatStore.getState().questionsAsked).toBe(0);
  });
  it("restores comparison mode and exact selected sources after opening a comparison source", () => {
    render(<PaneHarness />); compare(); choose(1); choose(2);
    fireEvent.click(screen.getAllByRole("button", { name: "Open table source" })[1]);
    expect(useEvidenceStore.getState().bundle?.citations[0].accession).toBe("exact-AAPL-2025");
    fireEvent.click(screen.getByRole("button", { name: "Return to company" }));
    expect(screen.getByRole("button", { name: "Compare filing versions" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getAllByRole("checkbox").map((element) => (element as HTMLInputElement).checked)).toEqual([true, true, false]);
    expect(screen.getByRole("region", { name: "6-month periods comparison table" })).toHaveTextContent("2025-06-30");
  });
  it("keeps company and runtime choices separate while restoring the original live company", () => {
    const view = render(<CompanyDisclosures ticker="AAPL" />); chooseOlderTable();
    query.mockReturnValue(ready(response("MSFT"))); view.rerender(<CompanyDisclosures ticker="MSFT" />);
    expect(screen.getByLabelText("Filing version")).toHaveValue("exact-MSFT-2026");
    query.mockReturnValue(ready(response("AAPL", true))); view.rerender(<CompanyDisclosures ticker="AAPL" />);
    expect(screen.getByLabelText("Filing version")).toHaveValue("exact-AAPL-2026");
    query.mockReturnValue(ready(response())); view.rerender(<CompanyDisclosures ticker="AAPL" />);
    expect([screen.getByLabelText("Filing version"), screen.getByLabelText("Table")].map((element) => (element as HTMLSelectElement).value)).toEqual(["exact-AAPL-2025", "table-3"]);
  });
  it.each(["end date", "duration", "cell unit", "cell source"])("discards a restored table when its %s changes without silently selecting another table", (change) => {
    const view = render(<CompanyDisclosures ticker="AAPL" />); chooseOlderTable();
    const changed = response(), selected = changed.tables[2];
    if (change === "end date") selected.periods[0].end = "2025-07-01";
    if (change === "duration") selected.periods[0].months = 3;
    if (change === "cell unit") selected.rows[0].cells[0].unit = "shares";
    if (change === "cell source") selected.rows[0].cells[0].evidence_id = "different-source";
    query.mockReturnValue(ready(changed)); view.rerender(<CompanyDisclosures ticker="AAPL" />);
    expect(screen.getByText(/selected table or its period\/source identities changed/)).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Table")).toHaveValue("");
    fireEvent.change(screen.getByLabelText("Table"), { target: { value: "table-3" } });
    expect(screen.getByRole("heading", { name: "Reported table 3" })).toBeVisible();
  });
  it("clears a missing filing without substituting the newest available version", () => {
    const view = render(<CompanyDisclosures ticker="AAPL" />); chooseOlderTable();
    const changed = response(); changed.versions = [changed.versions[0]]; changed.tables = [changed.tables[0]];
    query.mockReturnValue(ready(changed)); view.rerender(<CompanyDisclosures ticker="AAPL" />);
    expect(screen.getByLabelText("Filing version")).toHaveValue("");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByText(/previously selected filing is no longer available/)).toBeVisible();
  });
  it("drops only invalid comparison choices and never selects a replacement source", () => {
    const view = render(<CompanyDisclosures ticker="AAPL" />); compare(); choose(1); choose(2);
    const changed = response(); changed.tables[1].periods[0].months = 3;
    query.mockReturnValue(ready(changed)); view.rerender(<CompanyDisclosures ticker="AAPL" />);
    expect(screen.getAllByRole("checkbox").map((element) => (element as HTMLInputElement).checked)).toEqual([true, false, false]);
    expect(screen.getByText(/Some selected comparison tables/)).toBeVisible();
  });
  it("preserves a valid choice through a source outage without showing cached source tables", () => {
    const view = render(<CompanyDisclosures ticker="AAPL" />); chooseOlderTable();
    query.mockReturnValue(ready({ ...response(), availability: "unavailable", tables: [], versions: [], message: "Source temporarily unavailable" }));
    view.rerender(<CompanyDisclosures ticker="AAPL" />);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Source temporarily unavailable");
    query.mockReturnValue(ready(response())); view.rerender(<CompanyDisclosures ticker="AAPL" />);
    expect(screen.getByLabelText("Table")).toHaveValue("table-3");
  });
  it("retains an explicitly selected empty filing version across remount", () => {
    const view = render(<CompanyDisclosures ticker="AAPL" />);
    fireEvent.change(screen.getByLabelText("Filing version"), { target: { value: "exact-AAPL-2024" } });
    view.unmount(); render(<CompanyDisclosures ticker="AAPL" />);
    expect(screen.getByLabelText("Filing version")).toHaveValue("exact-AAPL-2024");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
  it("stores no source values or prose and clears only synthetic view contexts on demo reset", () => {
    const storage = vi.spyOn(Storage.prototype, "setItem");
    const view = render(<CompanyDisclosures ticker="AAPL" />); chooseOlderTable();
    query.mockReturnValue(ready(response("AAPL", true))); view.rerender(<CompanyDisclosures ticker="AAPL" />); compare(); choose(1);
    expect(JSON.stringify(useDisclosureNavigation.getState().views)).not.toContain("Do not retain this source prose");
    expect(JSON.stringify(useDisclosureNavigation.getState().views)).not.toContain('"value":200');
    expect(storage).not.toHaveBeenCalled();
    act(() => useDisclosureNavigation.getState().clearSynthetic());
    view.unmount();
    expect(Object.keys(useDisclosureNavigation.getState().views)).toContain(disclosureScopeKey(response()));
    // A mounted synthetic view may immediately create its empty initial view;
    // its comparison selection still must not survive reset.
    expect(useDisclosureNavigation.getState().views[disclosureScopeKey(response("AAPL", true))]?.selectedTables ?? []).toEqual([]);
  });
  it("bounds retained navigation to twenty company-mode contexts", () => {
    for (let index = 0; index < 23; index += 1) useDisclosureNavigation.getState().save(JSON.stringify([`TEST${index}`, false]), emptyDisclosureNavigation);
    expect([Object.keys(useDisclosureNavigation.getState().views).length, useDisclosureNavigation.getState().views['["TEST0",false]']]).toEqual([20, undefined]);
  });
});
