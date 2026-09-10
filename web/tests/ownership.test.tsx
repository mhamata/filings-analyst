import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { OwnershipOut } from "../src/features/ownership/models";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/ownership/useOwnership", () => ({ useOwnership: query }));
import { CompanyOwnership } from "../src/features/ownership/CompanyOwnership";
import { ownershipValue } from "../src/features/ownership/models";
import { useEvidenceStore } from "../src/state/evidence";
import { useChatStore } from "../src/state/chat";
import { useDocumentStore } from "../src/features/documents/state";

const data: OwnershipOut = {
  ticker: "AAPL", company: "Apple", cik: 320193, source: "SEC filed facts and proxy disclosures", is_synthetic: false,
  availability: "healthy", message: "Figures retain their separate observation dates.", checked_at: "2026-09-07T12:00:00Z", notes: [],
  metrics: [
    { id: "repurchases", label: "Share repurchases · trailing four quarters", value: 82226000000, display_value: null, unit: "USD", period_label: "Q3 2026", period_end: "2026-06-27", evidence_id: "D1", reason: null },
    { id: "management", label: "Directors and officers · as printed", value: null, display_value: "<1%", unit: "text", period_label: "as of January 2, 2026", period_end: null, evidence_id: "OT1", reason: "This is the proxy's management group, not every insider." },
    { id: "institutional", label: "Aggregate institutional ownership", value: null, display_value: null, unit: "ratio", period_label: null, period_end: null, evidence_id: null, reason: "A complete institutional percentage is unavailable; overlapping holders are not summed." },
  ],
  citations: [{ n: "D1", ticker: "AAPL", derived: true, inputs: ["F1"], value: 82226000000 }, { n: "F1", ticker: "AAPL", accession: "exact-cash-source", value: 82226000000 }, { n: "OT1", ticker: "AAPL", accession: "exact-proxy-source", snippet: "Less than 1%." }],
  disclosures: [{ id: "OT1", title: "Beneficial ownership as disclosed in the proxy", form: "DEF 14A", accession: "exact-proxy-source", filed: "2026-01-08",
    source_url: "https://www.sec.gov/Archives/edgar/data/320193/proxy.htm", source_fetched_at: "2026-09-07T10:04:55Z", as_of_text: "as of January 2, 2026", currency: "USD",
    rows: [["Name of Beneficial Owner", "Shares", "", "Percent of Common Stock"], ["Vanguard (1)", "1,415,826,462", "", "9.63%"]],
    colspans: [[1, 1, 1, 1], [1, 1, 1, 1]], rowspans: [[1, 1, 1, 1], [1, 1, 1, 1]], header_cells: [[true, true, false, true], [false, false, false, false]],
    context: "Shares outstanding at January 2, 2026. Holder dates may differ.", footnotes: "(1) Vanguard as of June 30, 2025. BlackRock as of December 31, 2023.", can_read: true, limited: false }],
};
const ready = (value = data) => ({ data: value, isLoading: false, isError: false, error: null, refetch: vi.fn() });
const holder = { id: "holder-row-1", disclosure_id: "OT1", row_index: 1, holder_name_as_printed: "Vanguard (1)",
  share_class_as_printed: "Common Stock", interest_label_as_printed: "Percent of Common Stock", shares_as_printed: "1,415,826,462",
  ownership_as_printed: "9.63%", footnote_markers: ["(1)"], observation_text: "as of June 30, 2025" };

beforeEach(() => {
  query.mockReturnValue(ready()); useEvidenceStore.setState({ bundle: null });
  useDocumentStore.setState({ target: null }); useChatStore.getState().reset();
});
afterEach(cleanup);

describe("ownership and capital returns", () => {
  it("shows fiscal periods and literal ownership qualifiers", () => {
    render(<CompanyOwnership ticker="AAPL" />);
    expect(screen.getByRole("button", { name: "Open Directors and officers · as printed source" })).toHaveTextContent("<1%");
    expect(screen.getByText("Q3 2026")).toBeVisible();
    expect(screen.getByText(/A complete institutional percentage is unavailable/)).toBeVisible();
  });
  it("opens the complete filed calculation chain without asking a model", () => {
    render(<CompanyOwnership ticker="AAPL" />);
    fireEvent.click(screen.getByRole("button", { name: "Open Share repurchases · trailing four quarters source" }));
    expect([useEvidenceStore.getState().bundle?.citations, useChatStore.getState().questionsAsked]).toEqual([data.citations, 0]);
  });
  it("keeps source tables and holder-specific footnotes discoverable", () => {
    render(<CompanyOwnership ticker="AAPL" />);
    fireEvent.click(screen.getByText("Beneficial ownership as disclosed in the proxy", { selector: "summary" }));
    fireEvent.click(screen.getByText("Source footnotes and following text excerpt"));
    expect(screen.getByText(/BlackRock as of December 31, 2023/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Original source ↗" })).toHaveAttribute("href", data.disclosures[0].source_url);
  });
  it("preserves source blank cells instead of shifting percentages left", () => {
    render(<CompanyOwnership ticker="AAPL" />);
    const row = screen.getByText("Vanguard (1)").closest("tr")!;
    expect(within(row).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["Vanguard (1)", "1,415,826,462", "", "9.63%"]);
  });
  it("preserves physical column spans for printed authorization tables", () => {
    query.mockReturnValue(ready({ ...data, disclosures: [{ ...data.disclosures[0], rows: [["Total", "", "$", "138,004", ""]], colspans: [[3, 6, 1, 1, 1]], rowspans: [[1, 1, 1, 1, 1]], header_cells: [[false, false, false, false, false]] }] }));
    render(<CompanyOwnership ticker="AAPL" />);
    expect(screen.getByText("Total")).toHaveAttribute("colspan", "3");
    expect(screen.getByText("138,004")).toHaveAttribute("colspan", "1");
  });
  it("opens only the exact indexed proxy identity", () => {
    render(<CompanyOwnership ticker="AAPL" />);
    fireEvent.click(screen.getByText("Beneficial ownership as disclosed in the proxy", { selector: "summary" }));
    fireEvent.click(screen.getByRole("button", { name: "Read exact DEF 14A" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: "exact-proxy-source", form: "DEF 14A" });
  });
  it("does not offer an indexed reader for external-only SEC documents", () => {
    query.mockReturnValue(ready({ ...data, disclosures: [{ ...data.disclosures[0], can_read: false }] }));
    render(<CompanyOwnership ticker="AAPL" />);
    expect(screen.queryByText("Read exact DEF 14A")).not.toBeInTheDocument();
  });
  it("does not render another company's cached metrics", () => {
    render(<CompanyOwnership ticker="MSFT" />);
    expect(screen.queryByRole("button", { name: /repurchases.*source/ })).not.toBeInTheDocument();
  });
  it("hides stale figures and permits retry after a source error", () => {
    const refetch = vi.fn(); query.mockReturnValue({ ...ready(), isError: true, error: new Error("Source unavailable"), refetch });
    render(<CompanyOwnership ticker="AAPL" />);
    fireEvent.click(screen.getByRole("button", { name: "Retry ownership sources" }));
    expect([refetch.mock.calls.length, screen.queryByText("<1%")]).toEqual([1, null]);
  });
  it("shows partial source availability beside retained values", () => {
    query.mockReturnValue(ready({ ...data, availability: "degraded", notes: ["The selected periodic filing could not be reached."] }));
    render(<CompanyOwnership ticker="AAPL" />);
    expect(screen.getByText("The selected periodic filing could not be reached.")).toBeVisible();
    expect(screen.getByText("$82.226B")).toBeVisible();
  });
  it("labels table truncation and protects against unsafe links", () => {
    query.mockReturnValue(ready({ ...data, disclosures: [{ ...data.disclosures[0], limited: true, source_url: "javascript:alert(1)" }] }));
    render(<CompanyOwnership ticker="AAPL" />);
    fireEvent.click(screen.getByText("Beneficial ownership as disclosed in the proxy", { selector: "summary" }));
    expect(screen.getByText(/Some rows are omitted/)).toBeVisible();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
  it("keeps source retrieval time distinct from observation and filing dates", () => {
    render(<CompanyOwnership ticker="AAPL" />);
    fireEvent.click(screen.getByText("Beneficial ownership as disclosed in the proxy", { selector: "summary" }));
    expect(screen.getByText(/Source retrieved: 2026-09-07T10:04:55Z/)).toBeVisible();
    expect(screen.getByText("DEF 14A · filed 2026-01-08")).toBeVisible();
  });
});

describe("ownership number presentation", () => {
  it("preserves a genuine zero dollar amount", () => expect(ownershipValue({ ...data.metrics[0], value: 0 })).toBe("$0"));
  it("converts a ratio to a percentage exactly once", () => expect(ownershipValue({ ...data.metrics[0], value: -.04028942, unit: "ratio" })).toBe("-4.03%"));
  it("withholds nonfinite numerical values", () => expect(ownershipValue({ ...data.metrics[0], value: Infinity })).toBe("Unavailable"));
});

describe("disclosed beneficial holder summary", () => {
  it("preserves the printed interest and its holder-specific observation date", () => {
    query.mockReturnValue(ready({ ...data, holders: [holder] }));
    render(<CompanyOwnership ticker="AAPL" />);
    const summary = screen.getByRole("region", { name: "Disclosed beneficial holders" });
    expect(summary).toHaveTextContent("9.63%");
    expect(summary).toHaveTextContent("as of June 30, 2025");
    expect(summary).not.toHaveTextContent("as of January 2, 2026");
  });
  it("opens and focuses the exact printed row without starting a question", () => {
    query.mockReturnValue(ready({ ...data, holders: [holder] }));
    render(<CompanyOwnership ticker="AAPL" />);
    fireEvent.click(screen.getByRole("button", { name: "Show exact source row" }));
    const sourceTable = screen.getByRole("region", { name: `${data.disclosures[0].title} source table` });
    const row = within(sourceTable).getByText("Vanguard (1)").closest("tr")!;
    expect(row).toBeVisible();
    expect(row).toHaveFocus();
    expect(useChatStore.getState().questionsAsked).toBe(0);
  });
  it("keeps less-than qualifiers and voting-power labels instead of implying ordinary ownership", () => {
    query.mockReturnValue(ready({ ...data, holders: [{ ...holder, ownership_as_printed: "<1%", interest_label_as_printed: "Percent of voting power", shares_as_printed: null }] }));
    render(<CompanyOwnership ticker="AAPL" />);
    const summary = screen.getByRole("region", { name: "Disclosed beneficial holders" });
    expect(summary).toHaveTextContent("<1%");
    expect(summary).toHaveTextContent("Percent of voting power");
    expect(summary).toHaveTextContent("Shares as printed: Not summarized");
  });
  it("does not replace an unknown holder date with the table-wide date", () => {
    query.mockReturnValue(ready({ ...data, holders: [{ ...holder, observation_text: null }] }));
    render(<CompanyOwnership ticker="AAPL" />);
    expect(screen.getByRole("region", { name: "Disclosed beneficial holders" })).toHaveTextContent("Holder-specific date: see source footnotes.");
  });
  it("withholds an orphaned holder summary instead of jumping to another source row", () => {
    query.mockReturnValue(ready({ ...data, holders: [{ ...holder, row_index: 99 }] }));
    render(<CompanyOwnership ticker="AAPL" />);
    expect(screen.queryByRole("button", { name: "Show exact source row" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Disclosed beneficial holders" })).toHaveTextContent("No holder rows could be summarized");
  });
  it("starts with six source rows and expands in source order", () => {
    query.mockReturnValue(ready({ ...data, holders: Array.from({ length: 8 }, (_, index) => ({ ...holder, id: `holder-${index}`, holder_name_as_printed: `Example holder ${index + 1}` })) }));
    render(<CompanyOwnership ticker="AAPL" />);
    expect(screen.getAllByRole("button", { name: "Show exact source row" })).toHaveLength(6);
    fireEvent.click(screen.getByRole("button", { name: "Show all 8 summarized holder rows" }));
    expect(screen.getAllByRole("button", { name: "Show exact source row" })).toHaveLength(8);
    expect(screen.getByRole("region", { name: "Disclosed beneficial holders" })).toHaveTextContent("source order, not a 13F ranking");
  });
  it("keeps summary limitations visible while the original source tables remain available", () => {
    query.mockReturnValue(ready({ ...data, holders: [], holder_notes: ["Class-specific columns could not be summarized unambiguously."] }));
    render(<CompanyOwnership ticker="AAPL" />);
    expect(screen.getByText("Class-specific columns could not be summarized unambiguously.")).toBeVisible();
    expect(screen.getByText(data.disclosures[0].title, { selector: "summary" })).toBeVisible();
  });
  it("labels synthetic source dates and offers no invented SEC or indexed reader link", () => {
    query.mockReturnValue(ready({ ...data, is_synthetic: true, source: "DEMO · SYNTHETIC OWNERSHIP", holders: [holder], disclosures: [{ ...data.disclosures[0], source_url: null, can_read: false }] }));
    render(<CompanyOwnership ticker="AAPL" />);
    fireEvent.click(screen.getByRole("button", { name: "Show exact source row" }));
    expect(screen.getByText(/Synthetic filing example · dated/)).toBeVisible();
    expect(screen.getByText(/Fixed synthetic example reference:/)).toBeVisible();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Read exact DEF 14A" })).not.toBeInTheDocument();
  });
});
