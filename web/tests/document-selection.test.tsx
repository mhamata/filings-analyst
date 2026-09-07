import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DocumentTab } from "../src/features/documents/DocumentTab";
import { SearchTab } from "../src/features/documents/SearchTab";
import { ReaderSurface } from "../src/features/documents/ReaderSurface";
import { documentPath } from "../src/features/documents/queries";
import { documentTargetForCitation } from "../src/features/documents/fromCitation";
import { readSelection, selectedRange, selectionSourceKey, sentenceRanges } from "../src/features/documents/textSelection";
import { LiteralHighlights, literalQueryTerms } from "../src/features/documents/LiteralHighlights";
import { useDocumentFindStore, useDocumentStore, useSearchStore } from "../src/features/documents/state";
import type { DocumentOut, FilingSearchOut } from "../src/features/documents/models";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { useResearchStore } from "../src/features/research/store";
import { useEvidenceStore } from "../src/state/evidence";

const mocks = vi.hoisted(() => ({ document: vi.fn(), search: vi.fn(), find: vi.fn() }));
vi.mock("../src/features/documents/queries", async (original) => ({ ...await original<object>(), useDocument: mocks.document, useFilingSearch: mocks.search, useDocumentFind: mocks.find }));
vi.mock("../src/features/documents/ReaderComparison", () => ({ ReaderComparison: () => null }));

const filing = { ticker: "AAPL", company: "Apple Inc.", cik: 320193, accession: "0000320193-25-000079", form: "10-K", filing_date: "2025-10-31", report_date: "2025-09-27", document_id: 7, filename: "aapl.htm", doc_type: "10-K", source_url: "https://www.sec.gov/Archives/example.htm" };
const originalText = "First 🧭 sentence is context.  The selected sentence states a risk.\nThird sentence remains outside the excerpt.";
const data: DocumentOut = { filing, documents: [{ id: 7, filename: "aapl.htm", doc_type: "10-K", source_url: filing.source_url }], sections: [{ label: "1A", title: "Risk factors", block_count: 1 }, { label: "7", title: "Discussion", block_count: 2 }],
  selected_section: "1A", blocks: [{ id: "p-201", kind: "paragraph", text: originalText, table_rows: [], chunk_ids: [80, 81] }],
  coverage: { kind: "indexed_passages", detail: "Available indexed text", source_verified: false }, source: "filing_chunks", is_synthetic: false, availability: "degraded", message: "", offset: 200, limit: 100, total_blocks: 301, has_more: true, focus_anchor: null, focus_text: null };
const ready = <T,>(value: T) => ({ data: value, isLoading: false, isError: false, error: null, refetch: vi.fn() });
const writeText = vi.fn().mockResolvedValue(undefined);
const originalAsk = useChatStore.getState().ask;
const ask = vi.fn<typeof originalAsk>().mockResolvedValue(undefined);

beforeEach(() => {
  vi.restoreAllMocks(); localStorage.clear(); useResearchStore.getState().hydrate(); useChatStore.getState().reset();
  useChatStore.setState({ ask, filingScopeSupported: true }); ask.mockClear();
  useAppStore.setState({ ticker: "MSFT", workTab: "document" });
  useDocumentStore.setState({ target: { ticker: "AAPL", accession: filing.accession, documentId: 7, item: "1A", offset: 200 } });
  useDocumentFindStore.setState({ searches: {} });
  mocks.document.mockReturnValue(ready(data)); mocks.find.mockReturnValue(ready(undefined)); mocks.search.mockReturnValue(ready(undefined));
  writeText.mockReset().mockResolvedValue(undefined); Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
  HTMLElement.prototype.scrollIntoView = vi.fn();
});
afterEach(() => { cleanup(); useChatStore.setState({ ask: originalAsk }); });

const selectSecond = () => fireEvent.click(screen.getByRole("button", { name: /^Select sentence 2:/ }));

describe("literal sentence selection", () => {
  it("keeps exact source text, punctuation, whitespace and UTF-16 offsets", () => {
    render(<DocumentTab />);
    const paragraph = screen.getByRole("group", { name: "Sentences in paragraph p-201" });
    selectSecond();
    const selected = useDocumentStore.getState().target!.selection!;
    expect([paragraph.textContent, selected.text, selected.start, originalText.slice(selected.start, selected.end), documentPath(useDocumentStore.getState().target!)]).toEqual([
      originalText, "The selected sentence states a risk.\n", originalText.indexOf("The selected"), selected.text,
      `/api/documents/AAPL/${filing.accession}?offset=200&limit=100&item=1A&document_id=7`,
    ]);
  });
  it("supports arrow, Home and End keyboard navigation without changing selection on focus alone", () => {
    render(<DocumentTab />); const buttons = screen.getAllByRole("button", { name: /^Select sentence/ });
    buttons[0].focus(); fireEvent.keyDown(buttons[0], { key: "ArrowRight" }); expect(buttons[1]).toHaveFocus();
    fireEvent.keyDown(buttons[1], { key: "End" }); expect(buttons[2]).toHaveFocus();
    fireEvent.keyDown(buttons[2], { key: "Home" }); expect(buttons[0]).toHaveFocus();
    expect(useDocumentStore.getState().target!.selection).toBeUndefined();
    fireEvent.click(buttons[1]); expect(buttons[1]).toHaveAttribute("aria-pressed", "true");
    expect(buttons[1]).toHaveFocus();
  });
  it("preserves Find highlights that cross a sentence boundary without changing source text", () => {
    useDocumentFindStore.getState().update(selectionSourceKey(data), { text: "risk.\nThird", query: "risk.\nThird" });
    render(<DocumentTab />);
    const paragraph = screen.getByRole("group", { name: "Sentences in paragraph p-201" });
    expect([paragraph.textContent, [...paragraph.querySelectorAll("mark")].map((mark) => mark.textContent).join("")]).toEqual([originalText, "risk.\nThird"]);
  });
  it("returns keyboard focus to the sentence after clearing its action panel", () => {
    render(<DocumentTab />); selectSecond();
    const clear = screen.getByRole("button", { name: "Clear sentence selection" }); clear.focus(); fireEvent.click(clear);
    expect(screen.getByRole("button", { name: /^Select sentence 2:/ })).toHaveFocus();
    expect(screen.queryByRole("region", { name: "Selected sentence actions" })).not.toBeInTheDocument();
  });
  it("pins only the selected sentence with its original filing, block, chunks and range", () => {
    render(<DocumentTab />); selectSecond(); fireEvent.click(screen.getByRole("button", { name: "Pin sentence" }));
    const citation = useResearchStore.getState().pins[0].bundle.citations[0];
    expect([citation.ticker, citation.accession, citation.document_id, citation.reader_block, citation.reader_offset, citation.chunk_ids, citation.snippet, citation.evidence_span?.text,
      documentTargetForCitation(citation)?.selection]).toEqual(["AAPL", filing.accession, 7, "p-201", 200, [80, 81], "The selected sentence states a risk.\n", "The selected sentence states a risk.\n", useDocumentStore.getState().target!.selection]);
  });
  it("copies only the selected text and exact source metadata without surrounding sentences", async () => {
    render(<DocumentTab />); selectSecond(); fireEvent.click(screen.getByRole("button", { name: "Copy sentence with citation" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledOnce());
    const copied = writeText.mock.calls[0][0];
    expect([copied.startsWith("The selected sentence states a risk.\n"), copied.includes("First 🧭"), copied.includes("Third sentence"), copied.includes("Block p-201"), copied.includes("Passages 80, 81"), copied.includes(filing.accession)]).toEqual([true, false, false, true, true, true]);
  });
  it("asks about the selected literal sentence in its exact filing despite another console company", () => {
    render(<DocumentTab />); selectSecond(); fireEvent.click(screen.getByRole("button", { name: "Ask about this sentence" }));
    expect([ask.mock.calls[0][0].includes(JSON.stringify("The selected sentence states a risk.\n")), ask.mock.calls[0][0].includes("First 🧭"), ask.mock.calls[0][1], useAppStore.getState().ticker]).toEqual([
      true, false, { ticker: "AAPL", filingScope: { ticker: "AAPL", accessions: [filing.accession] } }, "AAPL",
    ]);
  });
  it.each(["streaming", "unsupported"])("disables sentence questions when %s while keeping local copy available", (state) => {
    useChatStore.setState(state === "streaming" ? { streaming: true } : { filingScopeSupported: false }); render(<DocumentTab />); selectSecond();
    expect([screen.getByRole("button", { name: "Ask about this sentence" }).hasAttribute("disabled"), screen.getByRole("button", { name: "Copy sentence with citation" }).hasAttribute("disabled")]).toEqual([true, false]);
  });
  it("retains selection when the same Reader moves between pane and workbench", () => {
    const first = render(<ReaderSurface placement="pane" onMove={() => {}} />); selectSecond(); const selected = useDocumentStore.getState().target!.selection;
    first.unmount(); render(<ReaderSurface placement="workbench" onMove={() => {}} />);
    expect([useDocumentStore.getState().target!.selection, screen.getByRole("button", { name: /^Select sentence 2:/ }).getAttribute("aria-pressed")]).toEqual([selected, "true"]);
  });
  it("clears selection on source, section, page and changed source-text navigation", () => {
    const view = render(<DocumentTab />); selectSecond(); fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(useDocumentStore.getState().target!.selection).toBeUndefined();
    selectSecond(); fireEvent.change(screen.getByLabelText("Section"), { target: { value: "7" } }); expect(useDocumentStore.getState().target!.selection).toBeUndefined();
    act(() => useDocumentStore.setState({ target: { ticker: "AAPL", accession: filing.accession, documentId: 7, item: "1A", offset: 200 } }));
    selectSecond(); const changed = { ...data, blocks: [{ ...data.blocks[0], text: "A replaced paragraph with different words." }] }; mocks.document.mockReturnValue(ready(changed)); view.rerender(<DocumentTab />);
    expect([useDocumentStore.getState().target!.selection, screen.queryByRole("region", { name: "Selected sentence actions" })]).toEqual([undefined, null]);
  });
  it("does not offer a stale selected range from a different runtime or document", () => {
    const range = sentenceRanges(originalText)[1], selected = { sourceKey: selectionSourceKey({ ...data, is_synthetic: true }), blockId: "p-201", ...range, text: originalText.slice(range.start, range.end) };
    useDocumentStore.setState({ target: { ...useDocumentStore.getState().target!, selection: selected } }); render(<DocumentTab />);
    expect([selectedRange(data, data.blocks[0], selected), useDocumentStore.getState().target!.selection, screen.queryByRole("region", { name: "Selected sentence actions" })]).toEqual([null, undefined, null]);
  });
  it("restores a pinned selection independently of the current paragraph selection", () => {
    render(<DocumentTab />); selectSecond(); fireEvent.click(screen.getByRole("button", { name: "Pin sentence" }));
    const citation = useResearchStore.getState().pins[0].bundle.citations[0]; fireEvent.click(screen.getByRole("button", { name: "Clear sentence selection" }));
    act(() => useDocumentStore.getState().setTarget(documentTargetForCitation(citation)!));
    fireEvent.click(screen.getByRole("button", { name: "Open sentence evidence" }));
    expect([screen.getByRole("button", { name: /^Select sentence 2:/ }).getAttribute("aria-pressed"), useEvidenceStore.getState().bundle?.citations[0].snippet]).toEqual(["true", "The selected sentence states a risk.\n"]);
  });
  it("rejects malformed selection offsets instead of changing the cited text", () => {
    expect(readSelection({ sourceKey: "source", blockId: "p-1", start: 0, end: 99, text: "A sentence." })).toBeNull();
  });
});

describe("literal Search highlighting", () => {
  it("escapes regex and HTML while preserving exact source text", () => {
    const source = "C++ [risk] <script>alert(1)</script> stays literal.";
    const { container } = render(<p><LiteralHighlights text={source} terms={["C++", "[risk]", "<script>"]} /></p>);
    expect([container.textContent, container.querySelector("script"), [...container.querySelectorAll("mark")].map((mark) => mark.textContent)]).toEqual([source, null, ["C++", "[risk]", "<script>"]]);
  });
  it("preserves source offsets around Unicode characters and marks literal phrases first", () => {
    const { container } = render(<p><LiteralHighlights text="İstanbul supply chain costs; CHAIN." terms={literalQueryTerms('"supply chain" chain')} /></p>);
    expect([container.textContent, [...container.querySelectorAll("mark")].map((mark) => mark.textContent)]).toEqual(["İstanbul supply chain costs; CHAIN.", ["supply chain", "CHAIN"]]);
  });
  it("does not highlight boolean syntax or excluded words and phrases", () => {
    expect(literalQueryTerms('tariffs OR costs -excluded -"supply chain"')).toEqual(["tariffs", "costs"]);
  });
  it("highlights the submitted query while an unsubmitted edit leaves results and source snapshots intact", () => {
    // This search result belongs to the active company; Reader tests above
    // intentionally keep a different company selected beside an exact source.
    useAppStore.setState({ ticker: "AAPL" });
    const hit = { filing, section_label: "1A", section_title: "Risk factors", chunk_id: 80, anchor: "chunk-80", snippet: "Tariffs may raise costs.", score: 1 };
    const result: FilingSearchOut = { results: [hit], query: "tariffs", tickers: ["AAPL"], form: "", item: "", offset: 0, limit: 20, has_more: false, source: "filing_chunks", is_synthetic: false, availability: "healthy", message: "" };
    mocks.search.mockReturnValue(ready(result)); useSearchStore.setState({ text: "tariffs", query: "tariffs", scope: "company", form: "", item: "", offset: 0 });
    const { container } = render(<SearchTab />); fireEvent.change(screen.getByRole("searchbox"), { target: { value: "costs" } });
    fireEvent.click(screen.getByText("Passage actions")); fireEvent.click(screen.getByRole("button", { name: "Pin passage" }));
    expect([[...container.querySelectorAll("mark")].map((mark) => mark.textContent), useResearchStore.getState().pins[0].bundle.citations[0].snippet, result.results[0].snippet]).toEqual([["Tariffs"], hit.snippet, hit.snippet]);
  });
});
