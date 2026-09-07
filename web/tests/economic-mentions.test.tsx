import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/documents/queries", () => ({ useWorkspaceQuery: query }));
import { EconomicFilingMentions, type EconomicMentionsOut } from "../src/features/economic-mentions/EconomicFilingMentions";
import { useDocumentStore } from "../src/features/documents/state";

const data: EconomicMentionsOut = { topic: "rates", tickers: ["EX"], query: '"interest rates"', source: "SEC · indexed keyword matches", is_synthetic: false,
  availability: "healthy", checked_at: "2026-09-07T12:00:00Z", message: "Keyword mentions do not establish exposure or materiality.", coverage_note: "Two passages from latest indexed filings.", missing_tickers: [], more_available: false,
  mentions: [{ filing: { ticker: "EX", company: "Example", cik: 1, accession: "0000000001-26-000001", form: "10-K", filing_date: "2026-02-02", report_date: "2025-12-31", document_id: 12,
    filename: "annual.htm", doc_type: "primary", source_url: "https://www.sec.gov/Archives/edgar/data/1/annual.htm" }, section_label: "7A", section_title: "Market Risk", chunk_id: 22,
    anchor: "chunk-22", snippet: "Changes in interest rates could affect investments.", score: .2 }] };
const ready = (value = data) => ({ data: value, isLoading: false, isError: false, error: null, refetch: vi.fn() });

beforeEach(() => { query.mockReset().mockReturnValue(ready()); useDocumentStore.setState({ target: null }); });
afterEach(cleanup);
async function open() { fireEvent.click(screen.getByText("Filing mentions · rates")); await waitFor(() => expect(query).toHaveBeenCalled()); }

it("does not query topic sources until the user opens the filing-mentions panel", () => {
  render(<EconomicFilingMentions topic="rates" tickers={["EX"]} />);
  expect(query).not.toHaveBeenCalled();
});

it("labels matching source wording without claiming an exposure", async () => {
  render(<EconomicFilingMentions topic="rates" tickers={["EX"]} />); await open();
  expect(screen.getByText("Keyword mentions do not establish exposure or materiality.")).toBeVisible();
  expect(screen.getByRole("article", { name: "EX filing mention" })).toHaveTextContent("Changes in interest rates");
});

it("opens the exact matching filing passage", async () => {
  render(<EconomicFilingMentions topic="rates" tickers={["EX"]} />); await open();
  fireEvent.click(screen.getByRole("button", { name: "Read matching passage" }));
  expect(useDocumentStore.getState().target).toEqual({ ticker: "EX", accession: "0000000001-26-000001", documentId: 12, chunkId: 22, form: "10-K" });
});

it("does not reuse a different topic's old matches", async () => {
  query.mockReturnValue(ready({ ...data, topic: "inflation" }));
  render(<EconomicFilingMentions topic="rates" tickers={["EX"]} />); await open();
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
});

it("offers retry when the indexed topic source is unavailable", async () => {
  query.mockReturnValue(ready({ ...data, availability: "unavailable", mentions: [], message: "Source unavailable." }));
  render(<EconomicFilingMentions topic="rates" tickers={["EX"]} />); await open();
  expect(screen.getByRole("alert")).toHaveTextContent("Source unavailable.");
  expect(screen.getByRole("button", { name: "Retry filing mentions" })).toBeVisible();
});

it("does not interpret an empty successful read as proof of no exposure", async () => {
  query.mockReturnValue(ready({ ...data, mentions: [] }));
  render(<EconomicFilingMentions topic="rates" tickers={["EX"]} />); await open();
  expect(screen.getByText(/This does not establish absence of exposure/)).toBeVisible();
});

it("does not offer unsupported topic searches", () => {
  render(<EconomicFilingMentions topic="none" tickers={["EX"]} />);
  expect(screen.queryByText(/Filing mentions/)).not.toBeInTheDocument();
});
