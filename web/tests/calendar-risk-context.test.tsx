import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ChangesOut } from "../src/features/changes/models";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/documents/queries", () => ({ useWorkspaceQuery: query }));
import { CalendarRiskContext } from "../src/features/calendar/CalendarRiskContext";
import { useDocumentStore } from "../src/features/documents/state";

const latest = { ticker: "AAPL", company: "Apple Inc.", cik: 320193, accession: "0000320193-25-000079", form: "10-K", filing_date: "2025-10-31", report_date: "2025-09-27", document_id: 7, filename: "aapl.htm", doc_type: "primary", source_url: "https://www.sec.gov/Archives/aapl.htm" };
const prior = { ...latest, accession: "0000320193-24-000079", report_date: "2024-09-28", filing_date: "2024-10-31", document_id: 6, source_url: "https://www.sec.gov/Archives/prior.htm" };
const data: ChangesOut = {
  ticker: "AAPL", form: "10-K", item: "1A", latest, prior, comparison_available: true, reason: "ready",
  counts: { added: 1, removed: 0, reworded: 0, unchanged: 1, latest_headings: 2, prior_headings: 1 },
  rows: [{ id: "added", status: "added", prior: null, similarity: null, latest: { text: "Artificial intelligence may create legal risk.",
    accession: latest.accession, document_id: 7, chunk_id: 101, item: "1A", source_url: latest.source_url } }],
  source: "SEC · INDEXED HEADINGS", is_synthetic: false, availability: "healthy", coverage: "indexed_headings",
  message: "Indexed text may be incomplete and intervening filings may be missing.", method: "Word overlap compares heading candidates, not a complete redline.",
};
const ready = (value = data) => ({ data: value, isLoading: false, isError: false, error: null, refetch: vi.fn() });
beforeEach(() => { query.mockReset().mockReturnValue(ready()); useDocumentStore.setState({ target: null }); });
afterEach(cleanup);
async function open() {
  fireEvent.click(screen.getByText("Added risk-heading wording"));
  await waitFor(() => expect(query).toHaveBeenCalled());
}

it("makes no risk comparison requests for twenty collapsed calendar cards", () => {
  render(<>{Array.from({ length: 20 }, (_, index) => <CalendarRiskContext key={index} ticker={`EX${index}`} synthetic={false} />)}</>);
  expect(query).not.toHaveBeenCalled();
});

it("shows sourced wording candidates without claiming newly appearing risks", async () => {
  render(<CalendarRiskContext ticker="AAPL" synthetic={false} />); await open();
  expect(screen.getByText("Added heading wording: 1 candidate")).toBeVisible();
  expect(screen.getByText("Wording matches do not prove that business risks appeared or disappeared.")).toBeVisible();
  expect(query).toHaveBeenCalledWith("/api/companies/AAPL/changes");
});

it("opens the exact added heading's annual filing and source chunk", async () => {
  render(<CalendarRiskContext ticker="AAPL" synthetic={false} />); await open();
  fireEvent.click(screen.getByRole("button", { name: "Read heading source" }));
  expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: latest.accession, documentId: 7, chunkId: 101, form: "10-K", item: "1A" });
});

it("retains both exact fiscal and filing dates with the separate prior source", async () => {
  render(<CalendarRiskContext ticker="AAPL" synthetic={false} />); await open();
  const source = screen.getByRole("region", { name: "prior risk comparison filing" });
  expect(source).toHaveTextContent("2024-09-28");
  expect(source).toHaveTextContent("2024-10-31");
  expect(within(source).getByRole("link")).toHaveAttribute("href", prior.source_url);
  fireEvent.click(within(source).getByRole("button"));
  expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: prior.accession, documentId: 6, form: "10-K", item: "1A" });
});

it("distinguishes zero detected wording from an absence of business risks", async () => {
  query.mockReturnValue(ready({ ...data, counts: { ...data.counts!, added: 0 }, rows: [] }));
  render(<CalendarRiskContext ticker="AAPL" synthetic={false} />); await open();
  expect(screen.getByText("Added heading wording: 0 candidates")).toBeVisible();
  expect(screen.getByText(/This does not establish that no new risks exist/)).toBeVisible();
});

it("does not substitute zero when an annual filing's indexed section is missing", async () => {
  query.mockReturnValue(ready({ ...data, comparison_available: false, counts: null, rows: [], reason: "missing_section", message: "Item 1A is missing." }));
  render(<CalendarRiskContext ticker="AAPL" synthetic={false} />); await open();
  expect(screen.getByRole("status")).toHaveTextContent("Added-heading count unavailable. Item 1A is missing.");
  expect(screen.queryByText("Added heading wording: 0 candidates")).not.toBeInTheDocument();
});

it.each(["accession", "document_id", "chunk_id", "item", "source_url", "count", "pair"])("withholds a count with mismatched %s evidence", async (field) => {
  const changed = structuredClone(data);
  if (field === "accession") changed.rows[0].latest!.accession = prior.accession;
  if (field === "document_id") changed.rows[0].latest!.document_id = 99;
  if (field === "chunk_id") changed.rows[0].latest!.chunk_id = 0;
  if (field === "item") changed.rows[0].latest!.item = "7";
  if (field === "source_url") changed.rows[0].latest!.source_url = prior.source_url;
  if (field === "count") changed.counts!.added = 2;
  if (field === "pair") changed.prior = { ...latest };
  query.mockReturnValue(ready(changed));
  render(<CalendarRiskContext ticker="AAPL" synthetic={false} />); await open();
  expect(screen.getByRole("alert")).toHaveTextContent("candidate sources do not match");
  expect(screen.queryByText(/Added heading wording:/)).not.toBeInTheDocument();
});

it.each(["company", "mode", "failed refresh"])("does not show old wording after a %s mismatch", async (reason) => {
  query.mockReturnValue(reason === "failed refresh" ? { ...ready(), isError: true, error: new Error("Source unavailable") }
    : ready({ ...data, ...(reason === "company" ? { ticker: "MSFT" } : { is_synthetic: true }) }));
  render(<CalendarRiskContext ticker="AAPL" synthetic={false} />); await open();
  expect(screen.queryByText("Artificial intelligence may create legal risk.")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Retry risk-heading context" })).toBeVisible();
});

it("keeps longer comparisons bounded to five excerpts without changing the full candidate count", async () => {
  const rows = Array.from({ length: 6 }, (_, index) => ({ ...data.rows[0], id: `row-${index}`,
    latest: { ...data.rows[0].latest!, chunk_id: index + 1, text: `Source heading ${index + 1}.` } }));
  query.mockReturnValue(ready({ ...data, rows, counts: { ...data.counts!, added: 6, latest_headings: 7 } }));
  render(<CalendarRiskContext ticker="AAPL" synthetic={false} />); await open();
  expect(screen.getByText("Added heading wording: 6 candidates")).toBeVisible();
  expect(screen.getAllByRole("button", { name: "Read heading source" })).toHaveLength(5);
  expect(screen.getByText(/Showing the first 5 of 6/)).toBeVisible();
});

it("shows comparison coverage and method only when those details are opened", async () => {
  render(<CalendarRiskContext ticker="AAPL" synthetic={false} />); await open();
  expect(screen.getByText(data.message)).not.toBeVisible();
  fireEvent.click(screen.getByText("Comparison coverage & method"));
  expect(screen.getByText(data.message)).toBeVisible();
});
