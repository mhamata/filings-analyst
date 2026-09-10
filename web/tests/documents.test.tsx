import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DocumentOut, FilingSearchOut } from "../src/features/documents/models";

const mocks = vi.hoisted(() => ({ document: vi.fn(), search: vi.fn(), find: vi.fn() }));
vi.mock("../src/features/documents/queries", async (importOriginal) => ({ ...await importOriginal<object>(), useDocument: mocks.document, useFilingSearch: mocks.search, useDocumentFind: mocks.find }));
import { DocumentTab } from "../src/features/documents/DocumentTab";
import { SearchTab } from "../src/features/documents/SearchTab";
import { documentPath } from "../src/features/documents/queries";
import { documentTargetForCitation } from "../src/features/documents/fromCitation";
import { openDocument, useDocumentFindStore, useDocumentStore, useSearchStore } from "../src/features/documents/state";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { readerCitation, searchCitation } from "../src/features/documents/PassageActions";
import { useResearchStore } from "../src/features/research/store";

const filing = { ticker: "AAPL", company: "Apple Inc.", cik: 320193, accession: "0000320193-25-000079", form: "10-K", filing_date: "2025-10-31", report_date: "2025-09-27", document_id: 7, filename: "aapl.htm", doc_type: "10-K", source_url: "https://www.sec.gov/Archives/example.htm" };
const documentData: DocumentOut = {
  filing, documents: [{ id: 7, filename: "aapl.htm", doc_type: "10-K", source_url: filing.source_url }],
  sections: [{ label: "1A", title: "Risk factors", block_count: 2 }, { label: "7", title: "Management discussion", block_count: 5 }],
  selected_section: "1A", blocks: [{ id: "chunk-80", kind: "paragraph", text: "Tariffs may raise costs. <script>unsafe</script>", table_rows: [], chunk_ids: [80] }],
  coverage: { kind: "indexed_passages", detail: "Indexed passages only; the complete original is available through the source link.", source_verified: false },
  source: "filing_chunks", is_synthetic: false, availability: "degraded", message: "", offset: 0, limit: 100, total_blocks: 1, has_more: false, focus_anchor: "chunk-80", focus_text: "Tariffs may raise costs.",
};
const searchData: FilingSearchOut = {
  results: [{ filing, section_label: "1A", section_title: "Risk factors", chunk_id: 80, anchor: "chunk-80", snippet: "Tariffs may raise costs.", score: 1 }],
  query: "tariffs", tickers: ["AAPL"], form: "10-K", item: "1A", offset: 0, limit: 20, has_more: false, source: "filing_chunks", is_synthetic: false, availability: "healthy", message: "",
};
const ready = <T,>(data: T) => ({ data, isLoading: false, isError: false, error: null, refetch: vi.fn() });

beforeEach(() => {
  useChatStore.getState().reset();
  useAppStore.setState({ ticker: "AAPL", watchlist: ["AAPL", "MSFT"], workTab: "search" });
  useDocumentStore.setState({ target: null });
  useSearchStore.setState({ text: "tariffs", query: "tariffs", scope: "company", form: "", item: "", offset: 0 });
  useDocumentFindStore.setState({ searches: {} });
  mocks.find.mockReturnValue(ready(undefined));
  mocks.document.mockReturnValue(ready(documentData));
  mocks.search.mockImplementation((query, tickers, form, item, offset) => ready({ ...searchData, query, tickers, form: form || null, item: item || null, offset }));
  HTMLElement.prototype.scrollIntoView = vi.fn();
});
afterEach(cleanup);

describe("source browsing", () => {
  it("keeps indexed coverage visible before the reader details are opened", () => {
    render(<DocumentTab />);
    expect(screen.getByText("Indexed passages only · this is not the whole Item or filing.")).toBeVisible();
    expect(screen.getByText(documentData.coverage.detail)).not.toBeVisible();
    fireEvent.click(screen.getByText("Coverage and reading details"));
    expect(screen.getByText(documentData.coverage.detail)).toBeVisible();
  });

  it("shows an identical source explanation once and retains a distinct warning on refresh", () => {
    const detail = "Integrity-checked cached SEC document, normalized to text.";
    const response = { ...documentData, availability: "healthy" as const, coverage: { kind: "full_source" as const, source_verified: true, detail }, message: ` ${detail} ` };
    mocks.document.mockReturnValue(ready(response));
    const view = render(<DocumentTab />);
    expect(screen.getByText("Full normalized document · source integrity verified.")).toBeVisible();
    fireEvent.click(screen.getByText("Coverage and reading details"));
    expect(screen.getAllByText(detail)).toHaveLength(1);
    mocks.document.mockReturnValue(ready({ ...response, availability: "degraded", message: "Some source blocks could not be normalized." }));
    view.rerender(<DocumentTab />);
    expect(screen.getByText("Some source coverage is unavailable.")).toBeVisible();
    expect(screen.getByText("Some source blocks could not be normalized.")).toBeVisible();
    expect(screen.getByText(detail)).toBeVisible();
  });

  it("retains a verified original paragraph position even when it has no indexed chunk", () => {
    const source = readerCitation({ ...documentData, offset: 200 }, { ...documentData.blocks[0], id: "p-245", chunk_ids: [] });
    expect(documentTargetForCitation(source)).toMatchObject({ ticker: "AAPL", accession: filing.accession, documentId: 7, item: "1A", blockId: "p-245", offset: 200 });
  });
  it("pins the exact source passage and preserves its company when the console changes", () => {
    useResearchStore.setState({ pins: [], storageError: null });
    useDocumentStore.setState({ target: { ticker: "AAPL", accession: filing.accession } });
    useAppStore.setState({ ticker: "MSFT" });
    render(<DocumentTab />);
    fireEvent.click(screen.getByText("Passage actions", { exact: true }));
    fireEvent.click(screen.getByRole("button", { name: "Pin passage" }));
    const pin = useResearchStore.getState().pins.at(-1)!;
    expect([pin.ticker, pin.bundle.citations[0].accession, pin.bundle.citations[0].evidence_span?.text]).toEqual(["AAPL", filing.accession, documentData.blocks[0].text]);
  });
  it("labels a saved search excerpt and keeps its exact chunk destination", () => {
    const citation = searchCitation(searchData.results[0]);
    expect(citation.header).toContain("Search excerpt");
    expect(documentTargetForCitation(citation)).toMatchObject({ ticker: "AAPL", accession: filing.accession, chunkId: 80 });
  });
  it("preserves the actual exhibit chunk when opening a narrative citation", () => {
    expect(documentTargetForCitation({ n: 1, ticker: "AAPL", accession: filing.accession, section: "Item 2.02", chunk_ids: [80, 81] })).toMatchObject({ ticker: "AAPL", accession: filing.accession, item: "2.02", chunkId: 80 });
    expect(documentTargetForCitation({ n: 1, ticker: "AAPL", accession: filing.accession, evidence_span: { chunk_ids: [90] } })?.chunkId).toBe(90);
  });

  it("opens the exact search result with its original document and chunk", () => {
    render(<SearchTab />);
    fireEvent.click(screen.getByRole("button", { name: "Read passage in filing" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: filing.accession, documentId: 7, item: "1A", chunkId: 80 });
    expect(useChatStore.getState().questionsAsked).toBe(0);
  });
  it("passes an empty watchlist as an empty search scope", () => {
    useAppStore.setState({ watchlist: [] });
    useSearchStore.setState({ scope: "watchlist" });
    render(<SearchTab />);
    expect(mocks.search).toHaveBeenLastCalledWith("tariffs", [], "", "", 0);
  });
  it("preserves the selected filing when the company context changes", () => {
    openDocument({ ticker: "AAPL", accession: filing.accession, documentId: 7, chunkId: 80 });
    useAppStore.setState({ ticker: "MSFT" });
    render(<DocumentTab />);
    expect(mocks.document.mock.lastCall?.[0].ticker).toBe("AAPL");
    expect(screen.getByRole("button", { name: "Latest MSFT 10-K" })).toBeInTheDocument();
  });
  it("freezes the resolved accession when changing sections", () => {
    render(<DocumentTab />);
    fireEvent.change(screen.getByLabelText("Section"), { target: { value: "7" } });
    expect(useDocumentStore.getState().target).toMatchObject({ ticker: "AAPL", accession: filing.accession, documentId: 7, item: "7", offset: 0 });
  });
  it("renders filing markup as text and labels incomplete coverage", () => {
    const { container } = render(<DocumentTab />);
    expect(container.querySelector("script")).toBeNull();
    expect(screen.getByText("Indexed passages only · this is not the whole Item or filing.")).toBeVisible();
    expect(container.textContent).toContain("<script>unsafe</script>");
  });
  it("suppresses cached source text after a failed refresh", () => {
    mocks.document.mockReturnValue({ ...ready(documentData), isError: true, error: new Error("Source unavailable") });
    render(<DocumentTab />);
    expect(screen.getByRole("alert")).toHaveTextContent("Source unavailable");
    expect(screen.queryByLabelText("Filing content")).toBeNull();
  });
  it("finds text in the selected Item and announces matching blocks", () => {
    mocks.find.mockImplementation((_target, query, match) => ready(query ? { filing, selected_section: "1A", is_synthetic: false, query, requested_match: match, total_matches: 1, match: { index: 0, block_id: "chunk-80", page_offset: 0 }, availability: "degraded" } : undefined));
    render(<DocumentTab />);
    const input = screen.getByLabelText("Find in selected Item");
    input.focus();
    fireEvent.change(input, { target: { value: "tariffs" } });
    fireEvent.submit(screen.getByRole("form", { name: "Find within Item" }));
    expect(screen.getByRole("status")).toHaveTextContent("1 matching blocks");
    expect(input).toHaveFocus();
  });
  it("retains exact source identity in the request path", () => {
    const path = documentPath({ ticker: "AAPL", accession: filing.accession, form: "10-Q", documentId: 7, item: "1A", chunkId: 80 });
    expect(path).toBe(`/api/documents/AAPL/${filing.accession}?offset=0&limit=100&item=1A&document_id=7&chunk_id=80`);
  });
});
