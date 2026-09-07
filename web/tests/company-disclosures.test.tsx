import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { CompanyDisclosuresOut, DisclosureCalculation, DisclosureCell, DisclosureTable } from "../src/features/company-disclosures/models";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/company-disclosures/queries", () => ({ useCompanyDisclosures: query }));
import { CompanyDisclosures } from "../src/features/company-disclosures/CompanyDisclosures";
import { calculatedValue } from "../src/features/company-disclosures/models";
import { useChatStore } from "../src/state/chat";
import { useEvidenceStore } from "../src/state/evidence";
import * as disclosureExport from "../src/features/company-disclosures/export";
import { useDisclosureNavigation } from "../src/features/company-disclosures/state";

const missing: DisclosureCalculation = { value: null, unit: "percent", evidence_id: null, reason: "No matching dated prior-year column." };
const cell: DisclosureCell = { printed: "0", value: 0, unit: "USD", evidence_id: "C1", reason: null,
  share: { value: 0, unit: "percent", evidence_id: "D1", reason: null }, growth: missing };
const table: DisclosureTable = {
  id: "table-2026", title: "Net sales by segment", category: "segments", layout_verified: true,
  raw_text: "Metric | June 30, 2026\nExample platform | 0", context: "USD in millions", unit_text: "USD in millions",
  filing: { ticker: "AAPL", company: "Apple Inc.", cik: 320193, accession: "exact-2026", form: "10-Q", filing_date: "2026-07-30", report_date: "2026-06-30", document_id: 22, filename: "report.htm", doc_type: "primary", source_url: "https://www.sec.gov/report.htm" },
  periods: [{ header: "Three Months Ended June 30, 2026", end: "2026-06-30", months: 3, kind: "duration", reason: null }],
  rows: [{ label: "Example platform", definition: "The issuer's original definition.", definition_evidence_id: "DEF1", cells: [cell] },
    { label: "Retention (percentage)", definition: null, definition_evidence_id: null, cells: [{ ...cell, printed: "—", value: null, reason: "A dash is not zero.", share: missing }] }],
  evidence_id: "T1", notes: ["Only this exact reporting version is compared."],
  bundle: { id: "disclosure-aapl-2026", title: "AAPL reported table", ticker: "AAPL", is_synthetic: false,
    citations: [{ n: "T1", ticker: "AAPL", accession: "exact-2026", snippet: "Source table" }, { n: "C1", ticker: "AAPL", accession: "exact-2026", value: 0 }, { n: "D1", ticker: "AAPL", derived: true, inputs: ["C1"] }, { n: "DEF1", ticker: "AAPL", accession: "exact-2026", snippet: "Definition" }] },
};
const older: DisclosureTable = { ...table, id: "table-2025", title: "Older reported segments", filing: { ...table.filing, accession: "exact-2025", form: "10-K", filing_date: "2026-02-03", report_date: "2025-12-31" } };
const data: CompanyDisclosuresOut = { ticker: "AAPL", company: "Apple Inc.", source: "SEC · INDEXED DISCLOSURES", is_synthetic: false, availability: "degraded", coverage: "indexed_passages", message: "Compare each filing's printed historical columns.", notes: ["Missing does not mean discontinued."],
  versions: [{ accession: "exact-2026", form: "10-Q", filing_date: "2026-07-30", report_date: "2026-06-30", tables: 1, message: "Source tables found." },
    { accession: "exact-2025", form: "10-K", filing_date: "2026-02-03", report_date: "2025-12-31", tables: 1, message: "Source tables found." },
    { accession: "empty-version", form: "10-K", filing_date: "2025-02-03", report_date: "2024-12-31", tables: 0, message: "No table found in these passages; the filing may contain more." }], tables: [table, older] };
const ready = (value: CompanyDisclosuresOut) => ({ data: value, isLoading: false, isError: false, error: null, refetch: vi.fn() });

beforeEach(() => { query.mockReturnValue(ready(data)); useDisclosureNavigation.setState({ views: {} }); useChatStore.getState().reset(); useEvidenceStore.setState({ bundle: null }); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("historical disclosures", () => {
  it("shows exact zero separately from an unknown printed dash", () => {
    render(<CompanyDisclosures ticker="AAPL" />);
    expect(screen.getByRole("button", { name: "Open Example platform Three Months Ended June 30, 2026 disclosure source" })).toHaveTextContent("0");
    expect(screen.getByRole("button", { name: "Open Retention (percentage) Three Months Ended June 30, 2026 disclosure source" })).toHaveTextContent("—");
  });
  it("opens an exact source without spending a question", () => {
    render(<CompanyDisclosures ticker="AAPL" />);
    fireEvent.click(screen.getByRole("button", { name: "Open table and filing context" }));
    expect([useEvidenceStore.getState().bundle?.citations[0].accession, useChatStore.getState().questionsAsked]).toEqual(["exact-2026", 0]);
  });
  it("preserves the older filing version selected by the user", () => {
    render(<CompanyDisclosures ticker="AAPL" />);
    fireEvent.change(screen.getByLabelText("Filing version"), { target: { value: "exact-2025" } });
    expect(screen.getByRole("heading", { name: "Older reported segments" })).toBeVisible();
    expect(screen.getByText(/Filing report date 2025-12-31/)).toBeVisible();
  });
  it("exports the selected older table and exact filing version", () => {
    const download = vi.spyOn(disclosureExport, "downloadDisclosure").mockImplementation(() => undefined);
    render(<CompanyDisclosures ticker="AAPL" />);
    fireEvent.change(screen.getByLabelText("Filing version"), { target: { value: "exact-2025" } });
    fireEvent.click(screen.getByRole("button", { name: "Export table CSV" }));
    expect(download).toHaveBeenCalledWith(data, older);
    expect(screen.getByRole("status")).toHaveTextContent("CSV downloaded with this filing's printed table");
  });
  it("reports a failed download without claiming the file was saved", () => {
    vi.spyOn(disclosureExport, "downloadDisclosure").mockImplementation(() => { throw new Error("Download denied"); });
    render(<CompanyDisclosures ticker="AAPL" />);
    fireEvent.click(screen.getByRole("button", { name: "Export table CSV" }));
    expect(screen.getByRole("status")).toHaveTextContent("could not be downloaded");
  });
  it("explains an empty filing version without substituting another one", () => {
    render(<CompanyDisclosures ticker="AAPL" />);
    fireEvent.change(screen.getByLabelText("Filing version"), { target: { value: "empty-version" } });
    expect(screen.getByRole("status")).toHaveTextContent("No table found in these passages");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Export table CSV" })).not.toBeInTheDocument();
  });
  it("filters operating metrics without showing segment tables", () => {
    render(<CompanyDisclosures ticker="AAPL" />);
    fireEvent.change(screen.getByLabelText("Disclosure type"), { target: { value: "operating_metrics" } });
    expect(screen.getByRole("status")).toHaveTextContent("No matching disclosure table");
  });
  it("opens a share calculation with its source bundle", () => {
    render(<CompanyDisclosures ticker="AAPL" />);
    fireEvent.click(screen.getByRole("button", { name: "Share of reported total" }));
    fireEvent.click(screen.getByRole("button", { name: "Open Example platform Three Months Ended June 30, 2026 share calculation" }));
    expect(useEvidenceStore.getState().bundle).toEqual(table.bundle);
  });
  it("has no inoperative growth control when no comparable cells exist", () => {
    render(<CompanyDisclosures ticker="AAPL" />);
    expect(screen.queryByRole("button", { name: "Year over year" })).not.toBeInTheDocument();
    expect(screen.getByText(/Growth is unavailable without compatible/)).toBeVisible();
  });
  it("keeps ambiguous tables as escaped original text instead of a misleading matrix", () => {
    query.mockReturnValue(ready({ ...data, tables: [{ ...table, layout_verified: false, raw_text: "<script>Example</script> | 2 | 3" }] }));
    render(<CompanyDisclosures ticker="AAPL" />);
    expect(screen.getByText("<script>Example</script> | 2 | 3")).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(document.querySelector("script")).toBeNull();
  });
  it("preserves the issuer's definition with its own exact source", () => {
    render(<CompanyDisclosures ticker="AAPL" />);
    fireEvent.click(screen.getByText("Issuer's definition"));
    fireEvent.click(screen.getByRole("button", { name: "Open Example platform definition source" }));
    expect(useEvidenceStore.getState().bundle?.citations.some((citation) => citation.n === "DEF1")).toBe(true);
  });
  it("does not show cached AAPL sources while switching to MSFT", () => {
    render(<CompanyDisclosures ticker="MSFT" />);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("this company's filing sources");
  });
  it("suppresses cached sources when refresh fails and lets the user retry", () => {
    const retry = vi.fn(); query.mockReturnValue({ ...ready(data), isError: true, error: new Error("Source unavailable"), refetch: retry });
    render(<CompanyDisclosures ticker="AAPL" />);
    fireEvent.click(screen.getByRole("button", { name: "Retry disclosures" }));
    expect(retry).toHaveBeenCalledOnce();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
  it("does not render unsafe source links", () => {
    query.mockReturnValue(ready({ ...data, tables: [{ ...table, filing: { ...table.filing, source_url: "javascript:alert(1)" } }] }));
    render(<CompanyDisclosures ticker="AAPL" />);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
  it("formats percent and percentage-point changes without treating zero as missing", () => {
    expect([calculatedValue(missing), calculatedValue({ ...missing, value: 0 }), calculatedValue({ ...missing, value: 3, unit: "pp" })]).toEqual(["Unavailable", "0%", "3 pp"]);
  });
});
