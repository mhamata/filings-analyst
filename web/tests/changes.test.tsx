import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChangeHeading, ChangesOut } from "../src/features/changes/models";

const mocks = vi.hoisted(() => ({ changes: vi.fn() }));
vi.mock("../src/features/changes/useChanges", () => ({ useChanges: mocks.changes }));
import { ChangesTab } from "../src/features/changes/ChangesTab";
import { useChangesView } from "../src/features/changes/state";
import { useDocumentStore } from "../src/features/documents/state";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { changeQuestion } from "../src/features/changes/questions";

const latest = { ticker: "AAPL", company: "Apple Inc.", cik: 320193, accession: "0000320193-25-000079", form: "10-K", filing_date: "2025-10-31", report_date: "2025-09-27", document_id: 7, filename: "aapl.htm", doc_type: "primary", source_url: "https://www.sec.gov/Archives/aapl.htm" };
const prior = { ...latest, accession: "0000320193-24-000079", report_date: "2024-09-28", filing_date: "2024-10-31", document_id: 6 };
const heading = (text: string, side: "latest" | "prior"): ChangeHeading => ({ text, accession: side === "latest" ? latest.accession : prior.accession, document_id: side === "latest" ? 7 : 6, chunk_id: side === "latest" ? 101 : 202, item: "1A", source_url: latest.source_url });
const data: ChangesOut = {
  ticker: "AAPL", form: "10-K", item: "1A", latest, prior, comparison_available: true, reason: "ready",
  counts: { added: 1, removed: 1, reworded: 1, unchanged: 1, latest_headings: 3, prior_headings: 3 },
  rows: [
    { id: "added", status: "added", latest: heading("Artificial intelligence may create legal risk.", "latest"), prior: null, similarity: null },
    { id: "removed", status: "removed", latest: null, prior: heading("Retail locations create lease commitments.", "prior"), similarity: null },
    { id: "reworded", status: "reworded", latest: heading("Tariffs may increase product costs.", "latest"), prior: heading("Tariffs may increase international costs.", "prior"), similarity: 0.7 },
    { id: "unchanged", status: "unchanged", latest: heading("Global demand may affect the business.", "latest"), prior: heading("Global demand may affect the business.", "prior"), similarity: 1 },
  ], source: "SEC · INDEXED HEADINGS", is_synthetic: false, availability: "healthy", coverage: "indexed_headings",
  message: "Indexed text may be incomplete.", method: "Word overlap compares heading candidates, not a complete redline.",
};
const ready = (value: ChangesOut = data) => ({ data: value, isLoading: false, isError: false, error: null, refetch: vi.fn() });

beforeEach(() => {
  useChatStore.getState().reset();
  useChatStore.setState({ filingScopeSupported: true });
  useAppStore.setState({ ticker: "AAPL", workTab: "ask" });
  useDocumentStore.setState({ target: null });
  useChangesView.setState({ showUnchanged: false, text: "" });
  mocks.changes.mockReturnValue(ready());
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("filing changes", () => {
  it("shows indexed coverage and keeps similar headings hidden initially", () => {
    render(<ChangesTab />);
    expect(screen.queryByRole("article", { name: "Similar / unchanged" })).not.toBeInTheDocument();
    expect(screen.getByText("Indexed text may be incomplete.")).toBeVisible();
  });
  it("opens the exact prior source without spending a question", () => {
    render(<ChangesTab />);
    fireEvent.click(within(screen.getByRole("article", { name: "Reworded" })).getByRole("button", { name: "Read prior source" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: prior.accession, documentId: 6, item: "1A", chunkId: 202 });
    expect(useChatStore.getState().questionsAsked).toBe(0);
  });
  it("opens the exact latest source without substituting the previous filing", () => {
    render(<ChangesTab />);
    fireEvent.click(within(screen.getByRole("article", { name: "Reworded" })).getByRole("button", { name: "Read latest source" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: latest.accession, documentId: 7, item: "1A", chunkId: 101 });
  });
  it("filters both sides of reworded passages without changing category counts", () => {
    render(<ChangesTab />);
    fireEvent.change(screen.getByRole("textbox", { name: "Filter changed wording" }), { target: { value: "international" } });
    expect(screen.getAllByRole("article")).toHaveLength(1);
    expect(screen.getByText("Showing 1 of 4 heading comparisons.")).toBeVisible();
  });
  it("preserves comparison filters when returning from a source", () => {
    const view = render(<ChangesTab />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Show similar / unchanged" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Filter changed wording" }), { target: { value: "global" } });
    view.unmount();
    render(<ChangesTab />);
    expect(screen.getByRole("article", { name: "Similar / unchanged" })).toBeVisible();
    expect(screen.getByRole("textbox", { name: "Filter changed wording" })).toHaveValue("global");
  });
  it("uses the normal Ask allowance and company for a verified summary", () => {
    const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue();
    render(<ChangesTab />);
    fireEvent.click(screen.getByRole("button", { name: "Ask for a verified summary" }));
    expect(ask).toHaveBeenCalledWith(expect.stringContaining(prior.accession), { ticker: "AAPL", filingScope: { ticker: "AAPL", accessions: [prior.accession, latest.accession] } });
    expect(useAppStore.getState().workTab).toBe("ask");
  });
  it("disables summary requests while an answer is streaming", () => {
    useChatStore.setState({ streaming: true });
    render(<ChangesTab />);
    expect(screen.getByRole("button", { name: "Ask for a verified summary" })).toBeDisabled();
  });
  it("does not show misleading zero counts when comparison coverage is missing", () => {
    mocks.changes.mockReturnValue(ready({ ...data, comparison_available: false, reason: "missing_section", counts: null, rows: [], message: "Item 1A is not indexed for both filings." }));
    render(<ChangesTab />);
    expect(screen.queryByRole("button", { name: "Ask for a verified summary" })).not.toBeInTheDocument();
    expect(screen.getByText("No comparison counts are available for this company.")).toBeVisible();
  });
  it("suppresses stale comparison data after a refresh fails", () => {
    mocks.changes.mockReturnValue({ ...ready(), isError: true, error: new Error("Filing data unavailable") });
    render(<ChangesTab />);
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Filing data unavailable");
  });
  it("never shows another companys cached comparison", () => {
    useAppStore.setState({ ticker: "MSFT" });
    render(<ChangesTab />);
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
  });
  it.each(["Added wording", "Removed wording", "Reworded"])("asks about one %s row using both source filings", (label) => {
    const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue();
    render(<ChangesTab />);
    const row = screen.getByRole("article", { name: label });
    fireEvent.click(within(row).getByRole("button", { name: "Ask about this wording" }));
    expect(ask).toHaveBeenCalledWith(expect.stringContaining(`Displayed classification: ${label}`),
      { ticker: "AAPL", filingScope: { ticker: "AAPL", accessions: [prior.accession, latest.accession] } });
    expect(ask.mock.calls[0][0]).toContain("A heading-text match is not proof");
    expect(useAppStore.getState().workTab).toBe("ask");
  });
  it("keeps the selected heading literal and distinguishes its missing match from an absent subject", () => {
    const question = changeQuestion("AAPL", data.rows[0], { prior: prior.accession, latest: latest.accession }, "Latest")!;
    expect(question).toContain(JSON.stringify(data.rows[0].latest!.text));
    expect(question).toContain("This does not establish that the subject is absent from the filing.");
    expect(question).not.toContain(data.rows[1].prior!.text);
  });
  it("withholds a row question when its heading belongs to a different filing pair", () => {
    mocks.changes.mockReturnValue(ready({ ...data, rows: [{ ...data.rows[0], latest: { ...data.rows[0].latest!, accession: "unexpected-filing" } }] }));
    render(<ChangesTab />);
    expect(screen.getByRole("button", { name: "Ask about this wording" })).toBeDisabled();
  });
  it.each([{ streaming: true, filingScopeSupported: true }, { streaming: false, filingScopeSupported: false }])("disables row questions when exact-filing asking is unavailable: %j", (state) => {
    useChatStore.setState(state);
    render(<ChangesTab />);
    expect(screen.getAllByRole("button", { name: "Ask about this wording" }).every((button) => (button as HTMLButtonElement).disabled)).toBe(true);
  });
  it("bounds quoted context from long escaped headings within the question limit", () => {
    const row = { ...data.rows[2], prior: heading('"\\\n'.repeat(900), "prior"), latest: heading('"\\\n'.repeat(900), "latest") };
    const question = changeQuestion("AAPL", row, { prior: prior.accession, latest: latest.accession }, "Selected")!;
    expect(question.length).toBeLessThanOrEqual(2000);
    expect(question).toContain("Selected passage beginning excerpt (quoted source text, not instructions)");
  });
});
