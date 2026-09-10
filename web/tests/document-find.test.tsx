import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { DocumentOut, DocumentFindOut } from "../src/features/documents/models";

const mocks = vi.hoisted(() => ({ document: vi.fn(), find: vi.fn() }));
vi.mock("../src/features/documents/queries", async (original) => ({ ...await original<object>(), useDocument: mocks.document, useDocumentFind: mocks.find }));
import { DocumentTab } from "../src/features/documents/DocumentTab";
import { documentFindKey } from "../src/features/documents/ReaderFind";
import { useDocumentFindStore, useDocumentStore, type DocumentTarget } from "../src/features/documents/state";
import { useAppStore } from "../src/state/store";

const filing = { ticker: "AAPL", company: "Apple Inc.", cik: 320193, accession: "0000320193-25-000079", form: "10-K", filing_date: "2025-10-31", report_date: "2025-09-27", document_id: 7, filename: "aapl.htm", doc_type: "10-K", source_url: null };
const block = (id: string) => ({ id, text: "Needle source wording.", kind: "paragraph" as const, table_rows: [], chunk_ids: [] });
const page: DocumentOut = { filing, documents: [{ id: 7, filename: "aapl.htm", doc_type: "10-K", source_url: null }], sections: [{ label: "1A", title: "Risk factors", block_count: 301 }, { label: "7", title: "Discussion", block_count: 2 }], selected_section: "1A", blocks: [block("original-0")], coverage: { kind: "indexed_passages", detail: "Partial indexed coverage.", source_verified: false }, source: "SEC · INDEXED PASSAGES", is_synthetic: false, availability: "degraded", message: "", offset: 0, limit: 100, total_blocks: 301, has_more: true };
const exact: DocumentTarget = { ticker: "AAPL", accession: filing.accession, documentId: 7, item: "1A", offset: 0 };
const ready = <T,>(data: T) => ({ data, isLoading: false, isFetching: false, isError: false, error: null, refetch: vi.fn() });
function result(query = "needle", index = 0): DocumentFindOut {
  return { filing, selected_section: "1A", coverage: page.coverage, source: page.source, is_synthetic: false, availability: "degraded", message: "", query, total_blocks: 301, searched_blocks: 301, search_truncated: false, total_matches: 2, requested_match: index, match: { index, block_id: `original-${index ? 205 : 0}`, block_offset: index ? 205 : 0, page_offset: index ? 200 : 0, excerpt: "Needle source wording." } };
}
function search(text = "needle") {
  fireEvent.change(screen.getByRole("searchbox", { name: "Find in selected Item" }), { target: { value: text } });
  fireEvent.submit(screen.getByRole("form", { name: "Find within Item" }));
}
beforeEach(() => {
  useAppStore.setState({ ticker: "AAPL" });
  useDocumentStore.setState({ target: exact });
  useDocumentFindStore.setState({ searches: {} });
  mocks.document.mockImplementation((target: DocumentTarget) => ready({ ...page, selected_section: target.item ?? "1A", offset: target.offset ?? 0, blocks: [block(target.offset === 200 ? "original-205" : "original-0")] }));
  mocks.find.mockImplementation((_target, query, index) => ready(query ? result(query, index) : undefined));
  HTMLElement.prototype.scrollIntoView = vi.fn();
});
afterEach(cleanup);

it("navigates next and previous matching blocks on their original pages", () => {
  render(<DocumentTab />);
  search();
  fireEvent.click(screen.getByRole("button", { name: "Next match" }));
  expect(useDocumentStore.getState().target).toMatchObject({ ...exact, offset: 200, blockId: "original-205" });
  expect(screen.getByRole("status")).toHaveTextContent("2 matching blocks · Match 2 of 2");
  fireEvent.click(screen.getByRole("button", { name: "Previous match" }));
  expect(useDocumentStore.getState().target).toMatchObject({ offset: 0, blockId: "original-0" });
});

it("retains the exact source query and match across a reader remount and company change", () => {
  const view = render(<DocumentTab />);
  search();
  fireEvent.click(screen.getByRole("button", { name: "Next match" }));
  view.unmount();
  useAppStore.setState({ ticker: "MSFT" });
  render(<DocumentTab />);
  expect([screen.getByRole("searchbox").getAttribute("value"), screen.getByRole("status").textContent, useDocumentStore.getState().target?.ticker]).toEqual(["needle", "2 matching blocks · Match 2 of 2", "AAPL"]);
});

it("does not send a manual page turn back to an already visited match", () => {
  render(<DocumentTab />);
  search();
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  expect(useDocumentStore.getState().target?.offset).toBe(100);
});

it("does not navigate with an old result after the draft query changes", () => {
  mocks.find.mockReturnValue({ ...ready(result()), isFetching: true });
  const view = render(<DocumentTab />);
  search();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "different" } });
  mocks.find.mockReturnValue(ready(result()));
  view.rerender(<DocumentTab />);
  expect([useDocumentStore.getState().target?.blockId, screen.getByRole("button", { name: "Next match" }).hasAttribute("disabled")]).toEqual([undefined, true]);
});

it.each([
  { filing: { ...filing, accession: "0000320193-24-000001" } },
  { filing: { ...filing, document_id: 99 } },
  { filing: { ...filing, ticker: "MSFT" } },
  { selected_section: "7" },
  { is_synthetic: true },
  { query: "old search" },
  { requested_match: 3 },
])("rejects a find result whose source mode or request identity changed: %j", (patch) => {
  mocks.find.mockReturnValue(ready({ ...result(), ...patch }));
  render(<DocumentTab />);
  search();
  expect(useDocumentStore.getState().target?.blockId).toBeUndefined();
});

it("keeps a new Item separate from the earlier Item's search", () => {
  render(<DocumentTab />);
  search();
  fireEvent.change(screen.getByLabelText("Section"), { target: { value: "7" } });
  expect([screen.getByRole("searchbox").getAttribute("value"), useDocumentStore.getState().target?.item]).toEqual(["", "7"]);
});

it("shows a failed search with Retry and suppresses its cached match", () => {
  const retry = vi.fn();
  mocks.find.mockReturnValue({ ...ready(result()), isError: true, error: new Error("Source unavailable"), refetch: retry });
  render(<DocumentTab />);
  search();
  fireEvent.click(screen.getByRole("button", { name: "Retry find" }));
  expect([screen.getByRole("alert").textContent, retry.mock.calls.length, useDocumentStore.getState().target?.blockId]).toEqual(["Source unavailable Retry find", 1, undefined]);
});

it("labels partial coverage and does not treat an unavailable response as no matches", () => {
  mocks.find.mockReturnValue(ready({ ...result(), availability: "unavailable", message: "Search temporarily unavailable" }));
  render(<DocumentTab />);
  search();
  expect([screen.getByText(/Unindexed text is not included/).textContent, screen.getByRole("alert").textContent]).toEqual([
    "Find searches the available indexed passages in this Item. Unindexed text is not included; repeated passages may count as separate blocks.", "Search temporarily unavailable Retry find"]);
});

it("canonicalizes a latest filing before remounting while preserving passage intent", () => {
  useDocumentStore.setState({ target: { ticker: "AAPL", form: "10-K", chunkId: 88, blockId: "original-205" } });
  mocks.document.mockReturnValue(ready({ ...page, offset: 200 }));
  const view = render(<DocumentTab />);
  view.unmount();
  useAppStore.setState({ ticker: "MSFT" });
  render(<DocumentTab />);
  expect(mocks.document.mock.lastCall?.[0]).toMatchObject({ ...exact, form: "10-K", chunkId: 88, blockId: "original-205", offset: 200 });
});

it("does not canonicalize a stale response over a newly selected exact filing", () => {
  const view = render(<DocumentTab />);
  act(() => useDocumentStore.getState().setTarget({ ticker: "AAPL", accession: "0000320193-24-000001" }));
  view.rerender(<DocumentTab />);
  expect([useDocumentStore.getState().target?.accession, screen.queryByLabelText("Filing content")]).toEqual(["0000320193-24-000001", null]);
});

it("does not carry synthetic search state into the same live document identity", () => {
  useDocumentFindStore.getState().update(documentFindKey({ ...page, is_synthetic: true }), { text: "demo needle", query: "demo needle", match: 1 });
  render(<DocumentTab />);
  expect(screen.getByRole("searchbox")).toHaveValue("");
});

it("refreshes an identical submitted search instead of reusing a stale destination", () => {
  const refetch = vi.fn();
  mocks.find.mockImplementation((_target, query, index) => ({ ...ready(query ? result(query, index) : undefined), refetch }));
  render(<DocumentTab />);
  search();
  fireEvent.submit(screen.getByRole("form", { name: "Find within Item" }));
  expect(refetch).toHaveBeenCalledTimes(1);
});

it("withholds a missing original anchor and reloads both source and find on request", async () => {
  const reload = vi.fn(async () => undefined);
  const refetch = vi.fn();
  mocks.document.mockReturnValue({ ...ready({ ...page, blocks: [block("changed-original")] }), refetch: reload });
  mocks.find.mockReturnValue({ ...ready(result()), refetch });
  render(<DocumentTab />);
  search();
  expect(useDocumentStore.getState().target?.blockId).toBeUndefined();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Reload source and find" })); });
  expect([reload.mock.calls.length, refetch.mock.calls.length]).toEqual([1, 1]);
});

it("does not replace a manual page turn when the earlier Find finishes late", () => {
  mocks.find.mockReturnValue({ ...ready(undefined), isLoading: true, isFetching: true });
  const view = render(<DocumentTab />);
  search();
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  mocks.find.mockReturnValue(ready(result()));
  view.rerender(<DocumentTab />);
  expect(useDocumentStore.getState().target?.offset).toBe(100);
});

it("does not replace a newly opened same-Item source block with an older pending match", () => {
  mocks.find.mockReturnValue({ ...ready(undefined), isLoading: true, isFetching: true });
  const view = render(<DocumentTab />);
  search();
  act(() => useDocumentStore.getState().setTarget({ ...exact, offset: 200, blockId: "original-205" }));
  mocks.find.mockReturnValue(ready(result()));
  view.rerender(<DocumentTab />);
  expect(useDocumentStore.getState().target).toMatchObject({ offset: 200, blockId: "original-205" });
});

it("preserves a pending Find across placement remounts when the source intent is unchanged", () => {
  mocks.find.mockReturnValue({ ...ready(undefined), isLoading: true, isFetching: true });
  const view = render(<DocumentTab />);
  search();
  view.unmount();
  mocks.find.mockReturnValue(ready(result()));
  render(<DocumentTab />);
  expect(useDocumentStore.getState().target).toMatchObject({ offset: 0, blockId: "original-0" });
});
