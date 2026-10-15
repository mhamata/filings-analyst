import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ReaderComparison } from "../src/features/documents/ReaderComparison";
import { useDocumentStore } from "../src/features/documents/state";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";

const mocks = vi.hoisted(() => ({ query: vi.fn() }));
vi.mock("../src/features/changes/useChanges", () => ({ useChanges: mocks.query }));
const selected = "0000320193-25-000079";
const prior = "0000320193-24-000123";
const filing = (accession: string) => ({ accession, document_id: 7, report_date: accession === prior ? "2024-09-28" : "2025-09-27" });
const result = { ticker: "AAPL", latest: filing(selected), prior: filing(prior), comparison_available: true, message: "Indexed heading comparison.", method: "Heading candidates, not a complete redline.", rows: [
  { id: "new", status: "added", prior: null, latest: { text: "Trade policies may affect costs.", accession: selected, document_id: 7, chunk_id: 31, item: "1A" } },
  { id: "kept", status: "unchanged", latest: { text: "Demand may decline.", accession: selected }, prior: { text: "Demand may decline.", accession: prior } },
] };
beforeEach(() => {
  mocks.query.mockReset().mockReturnValue({ data: result, isLoading: false, isError: false });
  useAppStore.setState({ ticker: "MSFT" });
  useDocumentStore.setState({ target: null });
  useChatStore.getState().reset();
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const open = () => fireEvent.click(screen.getByRole("button", { name: "Compare with prior indexed 10-K" }));

it("does not read a comparison until the reader requests it", () => {
  render(<ReaderComparison ticker="AAPL" accession={selected} />);
  expect(mocks.query).not.toHaveBeenCalled();
});
it("compares the reader source while another company is selected in the console", () => {
  render(<ReaderComparison ticker="AAPL" accession={selected} />);
  open();
  expect(mocks.query).toHaveBeenLastCalledWith("AAPL", selected, "10-K-1A");
});
it("opens the exact prior filing and uses no question", () => {
  render(<ReaderComparison ticker="AAPL" accession={selected} />);
  open();
  fireEvent.click(screen.getByRole("button", { name: "Read prior Item 1A" }));
  expect([useDocumentStore.getState().target, useChatStore.getState().questionsAsked]).toEqual([
    { ticker: "AAPL", accession: prior, documentId: 7, item: "1A" }, 0]);
});
it("withholds an older server response that ignored the selected accession", () => {
  render(<ReaderComparison ticker="AAPL" accession={prior} />);
  open();
  expect(screen.queryByText("Trade policies may affect costs.")).toBeNull();
});
it("can reveal similar headings without describing them as new risks", () => {
  render(<ReaderComparison ticker="AAPL" accession={selected} />);
  open();
  fireEvent.click(screen.getByRole("checkbox", { name: "Show similar / unchanged headings" }));
  expect(screen.getByRole("status")).toHaveTextContent("2 of 2 heading comparisons shown");
});
it("suppresses stale wording after a comparison refresh fails", () => {
  mocks.query.mockReturnValue({ data: result, isError: true, error: new Error("Source unavailable") });
  render(<ReaderComparison ticker="AAPL" accession={selected} />);
  open();
  expect(screen.queryByText("Trade policies may affect costs.")).toBeNull();
});
it("asks about the selected historical heading using its own pair while another company is selected", () => {
  useChatStore.setState({ filingScopeSupported: true });
  const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue();
  render(<ReaderComparison ticker="AAPL" accession={selected} />);
  open();
  fireEvent.click(screen.getByRole("button", { name: "Ask about this wording" }));
  expect(ask).toHaveBeenCalledWith(expect.stringContaining(`Selected filing (${selected})`),
    { ticker: "AAPL", filingScope: { ticker: "AAPL", accessions: [prior, selected] } });
  expect(useAppStore.getState().ticker).toBe("AAPL");
});
