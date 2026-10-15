// The classic Changes tab and the reader comparison choose one of three
// scopes: 10-K risk factors (Item 1A, the default), 10-K MD&A (Item 7) and
// 10-Q risk factors (Part II Item 1A). Filing labels come from the response;
// a 10-Q's unrepeated base headings are not described as removed risks.
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChangeHeading, ChangesOut } from "../src/features/changes/models";

const mocks = vi.hoisted(() => ({ changes: vi.fn() }));
vi.mock("../src/features/changes/useChanges", () => ({ useChanges: mocks.changes }));
import { ChangesTab } from "../src/features/changes/ChangesTab";
import { useChangesView } from "../src/features/changes/state";
import { changeQuestion } from "../src/features/changes/questions";
import { ReaderComparison } from "../src/features/documents/ReaderComparison";
import { useDocumentStore } from "../src/features/documents/state";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";

const identity = (form: string, accession: string, report_date: string, document_id: number) => ({ ticker: "AAPL", company: "Apple Inc.", cik: 320193,
  accession, form, filing_date: report_date, report_date, document_id, filename: "f.htm", doc_type: "primary", source_url: null });
const quarter = identity("10-Q", "0000320193-25-000010", "2024-12-28", 31);
const annual = identity("10-K", "0000320193-24-000123", "2024-09-28", 30);
const priorQuarter = identity("10-Q", "0000320193-24-000090", "2024-06-29", 29);
const heading = (text: string, filing: typeof quarter, item: string, chunk_id: number): ChangeHeading => ({ text, accession: filing.accession,
  document_id: filing.document_id, chunk_id, item, source_url: null });
const SKIPPED = "Compared the latest indexed 10-Q with the most recent earlier periodic report whose indexed risk factors contain heading candidates (the 10-K for the period ended 2024-09-28). 1 nearer periodic report without risk-heading candidates was passed over. Counts describe extracted risk-heading candidates only.";

/** A 10-Q against a base of the given form; `full` restates the base in full. */
function quarterly(base = annual, full = false): ChangesOut {
  const baseItem = base.form === "10-Q" ? "PII-1A" : "1A";
  return {
    ticker: "AAPL", form: "10-Q", item: "1A", latest: quarter, prior: base, comparison_available: true, reason: "ready",
    counts: { added: 1, removed: 1, reworded: 0, unchanged: 1, latest_headings: full ? 12 : 2, prior_headings: 12 },
    rows: [
      { id: "q-added", status: "added", prior: null, latest: heading("We may not integrate the acquired business.", quarter, "PII-1A", 701), similarity: null },
      { id: "q-removed", status: "removed", latest: null, prior: heading("Regulatory approval of the transaction may be delayed.", base, baseItem, 601), similarity: null },
      { id: "q-kept", status: "unchanged", latest: heading("Demand may decline.", quarter, "PII-1A", 702), prior: heading("Demand may decline.", base, baseItem, 602), similarity: 1 },
    ], source: "SEC · INDEXED HEADINGS", is_synthetic: false, availability: "healthy", coverage: "indexed_headings",
    message: SKIPPED, method: "A 10-Q may present only changes to previously disclosed risk factors.",
  };
}
const mdna = (): ChangesOut => ({
  ticker: "AAPL", form: "10-K", item: "7", latest: identity("10-K", "0000320193-25-000079", "2025-09-27", 7), prior: annual, comparison_available: true, reason: "ready",
  counts: { added: 1, removed: 0, reworded: 0, unchanged: 0, latest_headings: 20, prior_headings: 18 },
  rows: [{ id: "m-added", status: "added", prior: null, latest: heading("Services net sales increased during 2025.", identity("10-K", "0000320193-25-000079", "2025-09-27", 7), "7", 801), similarity: null }],
  source: "SEC · INDEXED MD&A", is_synthetic: false, availability: "healthy", coverage: "indexed_headings",
  message: "Counts describe extracted Item 7 sentence candidates only.", method: "Compares single-sentence paragraph candidates extracted from indexed Item 7 (MD&A) passages.",
});
const ready = (value: ChangesOut) => ({ data: value, isLoading: false, isError: false, error: null, refetch: vi.fn() });
const choose = (label: string) => fireEvent.click(screen.getByRole("radio", { name: label }));

beforeEach(() => {
  useChatStore.getState().reset();
  useChatStore.setState({ filingScopeSupported: true });
  useAppStore.setState({ ticker: "AAPL", workTab: "ask" });
  useDocumentStore.setState({ target: null });
  useChangesView.setState({ showUnchanged: false, text: "", scope: "10-K-1A" });
  mocks.changes.mockReset().mockReturnValue(ready(quarterly()));
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("Changes tab scope selector", () => {
  it("offers 10-K risk factors, 10-K MD&A and 10-Q risk factors", () => {
    mocks.changes.mockReturnValue(ready(mdna()));
    render(<ChangesTab />);
    expect(within(screen.getByRole("group", { name: "Comparison scope" })).getAllByRole("radio").map((radio) => radio.getAttribute("value"))).toEqual(["10-K-1A", "10-K-7", "10-Q-1A"]);
  });
  it("starts on 10-K risk factors and requests today's comparison", () => {
    render(<ChangesTab />);
    expect(mocks.changes).toHaveBeenLastCalledWith("AAPL", undefined, "10-K-1A");
  });
  it("keeps the 10-K risk-factor description for the default scope", () => {
    render(<ChangesTab />);
    expect(screen.getByText("Risk factors · Item 1A · Two latest indexed 10-K fiscal periods")).toBeVisible();
  });
  it("requests the MD&A comparison when MD&A is chosen", () => {
    mocks.changes.mockReturnValue(ready(mdna()));
    render(<ChangesTab />);
    choose("10-K MD&A (Item 7)");
    expect(mocks.changes).toHaveBeenLastCalledWith("AAPL", undefined, "10-K-7");
  });
  it("requests the 10-Q comparison when 10-Q risk factors are chosen", () => {
    render(<ChangesTab />);
    choose("10-Q risk factors (Part II Item 1A)");
    expect(mocks.changes).toHaveBeenLastCalledWith("AAPL", undefined, "10-Q-1A");
  });
  it("withholds a response for a different scope instead of substituting it", () => {
    useChangesView.setState({ scope: "10-K-7" });
    render(<ChangesTab />);
    expect(screen.getByRole("status")).toHaveTextContent("The server did not return the 10-K MD&A (Item 7) comparison. No other comparison has been substituted.");
  });
});

describe("Changes tab MD&A wording", () => {
  beforeEach(() => { useChangesView.setState({ scope: "10-K-7" }); mocks.changes.mockReturnValue(ready(mdna())); });
  it("searches sentence candidates rather than headings", () => {
    render(<ChangesTab />);
    expect(screen.getByRole("textbox", { name: "Filter changed wording" })).toHaveAttribute("placeholder", "Search both filings’ sentence candidates");
  });
  it("counts sentence candidates rather than heading candidates", () => {
    render(<ChangesTab />);
    expect(screen.getByText(/20 sentence candidates in the latest filing; 18 in the prior filing\./)).toBeVisible();
  });
  it("describes the MD&A comparison in its header", () => {
    render(<ChangesTab />);
    expect(screen.getByText("MD&A · Item 7 · Two latest indexed 10-K fiscal periods")).toBeVisible();
  });
  it("asks for an MD&A summary of the two exact 10-Ks", () => {
    const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue();
    render(<ChangesTab />);
    fireEvent.click(screen.getByRole("button", { name: "Ask for a verified summary" }));
    expect(ask.mock.calls[0][0]).toMatch(/^What changed in AAPL's MD&A \(Item 7\) between its two latest 10-Ks\?/);
  });
  it("frames an MD&A row question around sentence candidates and trends", () => {
    const question = changeQuestion("AAPL", mdna().rows[0], { prior: annual.accession, latest: "0000320193-25-000079" }, "Latest", { scope: "10-K-7" })!;
    expect(question).toContain("changed figures or wording do not by themselves describe a trend");
  });
  it("opens an MD&A filing at Item 7", () => {
    render(<ChangesTab />);
    fireEvent.click(screen.getByRole("button", { name: "Read prior Item 7" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: annual.accession, documentId: 30, item: "7" });
  });
});

describe("Changes tab 10-Q risk factors", () => {
  beforeEach(() => { useChangesView.setState({ scope: "10-Q-1A" }); });
  it("names the base filing's form from the response", () => {
    render(<ChangesTab />);
    expect(within(screen.getByRole("region", { name: "Prior comparison filing" })).getByRole("heading")).toHaveTextContent("Prior 10-K");
  });
  it("names a 10-Q base as a 10-Q", () => {
    mocks.changes.mockReturnValue(ready(quarterly(priorQuarter, true)));
    render(<ChangesTab />);
    expect(within(screen.getByRole("region", { name: "Prior comparison filing" })).getByRole("heading")).toHaveTextContent("Prior 10-Q");
  });
  it("shows the response's message about passed-over refer-back reports", () => {
    render(<ChangesTab />);
    expect(screen.getByRole("note")).toHaveTextContent("1 nearer periodic report without risk-heading candidates was passed over.");
  });
  it("labels base headings the 10-Q does not repeat when the base is a 10-K", () => {
    render(<ChangesTab />);
    expect(screen.getByRole("article", { name: "Not repeated in this 10-Q" })).toHaveTextContent("Regulatory approval of the transaction may be delayed.");
  });
  it("does not call a 10-K base heading removed", () => {
    render(<ChangesTab />);
    expect(screen.queryByRole("article", { name: "Removed wording" })).not.toBeInTheDocument();
  });
  it("labels the matching count the same way", () => {
    render(<ChangesTab />);
    expect(within(screen.getByLabelText("Extracted heading counts")).getByText("Not repeated in this 10-Q")).toBeVisible();
  });
  it("explains why the rows are not called removed", () => {
    render(<ChangesTab />);
    expect(screen.getByText(/a 10-Q may list only changes to previously disclosed risk factors, so their absence does not show that a risk was removed/)).toBeVisible();
  });
  it("labels them so for an updates-only 10-Q against a 10-Q base", () => {
    mocks.changes.mockReturnValue(ready(quarterly(priorQuarter)));
    render(<ChangesTab />);
    expect(screen.getByRole("article", { name: "Not repeated in this 10-Q" })).toBeVisible();
  });
  it("keeps removed wording for a 10-Q that restates its 10-Q base in full", () => {
    mocks.changes.mockReturnValue(ready(quarterly(priorQuarter, true)));
    render(<ChangesTab />);
    expect(screen.getByRole("article", { name: "Removed wording" })).toBeVisible();
  });
  it("opens the 10-K base at Item 1A", () => {
    render(<ChangesTab />);
    fireEvent.click(screen.getByRole("button", { name: "Read prior 10-K Item 1A" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: annual.accession, documentId: 30, item: "1A" });
  });
  it("opens the 10-Q at Part II Item 1A", () => {
    render(<ChangesTab />);
    fireEvent.click(screen.getByRole("button", { name: "Read latest 10-Q Part II Item 1A" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: quarter.accession, documentId: 31, item: "PII-1A" });
  });
  it("opens a 10-Q row at the exact chunk of its own section", () => {
    render(<ChangesTab />);
    fireEvent.click(within(screen.getByRole("article", { name: "Added wording" })).getByRole("button", { name: "Read latest source" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: quarter.accession, documentId: 31, item: "PII-1A", chunkId: 701 });
  });
  it("asks about a row with its displayed not-repeated classification", () => {
    const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue();
    render(<ChangesTab />);
    fireEvent.click(within(screen.getByRole("article", { name: "Not repeated in this 10-Q" })).getByRole("button", { name: "Ask about this wording" }));
    expect(ask.mock.calls[0][0]).toContain("Displayed classification: Not repeated in this 10-Q.");
  });
  it("asks for a summary against the base form the response names", () => {
    const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue();
    render(<ChangesTab />);
    fireEvent.click(screen.getByRole("button", { name: "Ask for a verified summary" }));
    expect(ask.mock.calls[0][0]).toMatch(/^What changed in AAPL's risk factors between its latest 10-Q and its previous 10-K risk-factor disclosure\?/);
  });
});

describe("reader comparison scope", () => {
  const openComparison = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
  it("starts a 10-K comparison from the MD&A section being read", () => {
    mocks.changes.mockReturnValue(ready(mdna()));
    render(<ReaderComparison ticker="AAPL" accession="0000320193-25-000079" form="10-K" section="7" />);
    openComparison("Compare with prior indexed 10-K");
    expect(mocks.changes).toHaveBeenLastCalledWith("AAPL", "0000320193-25-000079", "10-K-7");
  });
  it("offers only the 10-K scopes for a 10-K", () => {
    mocks.changes.mockReturnValue(ready(mdna()));
    render(<ReaderComparison ticker="AAPL" accession="0000320193-25-000079" form="10-K" section="1A" />);
    openComparison("Compare with prior indexed 10-K");
    expect(screen.getAllByRole("radio").map((radio) => radio.getAttribute("value"))).toEqual(["10-K-1A", "10-K-7"]);
  });
  it("switches a 10-K comparison to MD&A", () => {
    mocks.changes.mockReturnValue(ready(mdna()));
    render(<ReaderComparison ticker="AAPL" accession="0000320193-25-000079" form="10-K" section="1A" />);
    openComparison("Compare with prior indexed 10-K");
    choose("10-K MD&A (Item 7)");
    expect(mocks.changes).toHaveBeenLastCalledWith("AAPL", "0000320193-25-000079", "10-K-7");
  });
  it("compares a selected 10-Q with its previous risk-factor disclosure", () => {
    render(<ReaderComparison ticker="AAPL" accession={quarter.accession} form="10-Q" section="PII-1A" />);
    openComparison("Compare with the previous risk-factor disclosure");
    expect(mocks.changes).toHaveBeenLastCalledWith("AAPL", quarter.accession, "10-Q-1A");
  });
  it("names the selected 10-Q's base form from the response", () => {
    render(<ReaderComparison ticker="AAPL" accession={quarter.accession} form="10-Q" section="PII-1A" />);
    openComparison("Compare with the previous risk-factor disclosure");
    expect(screen.getByText(/Prior 10-K: 2024-09-28/)).toBeVisible();
  });
  it("opens the selected 10-Q's 10-K base at Item 1A", () => {
    render(<ReaderComparison ticker="AAPL" accession={quarter.accession} form="10-Q" section="PII-1A" />);
    openComparison("Compare with the previous risk-factor disclosure");
    fireEvent.click(screen.getByRole("button", { name: "Read prior 10-K Item 1A" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: annual.accession, documentId: 30, item: "1A" });
  });
  it("labels the selected 10-Q's unrepeated base headings", () => {
    render(<ReaderComparison ticker="AAPL" accession={quarter.accession} form="10-Q" section="PII-1A" />);
    openComparison("Compare with the previous risk-factor disclosure");
    expect(screen.getByRole("article", { name: "Not repeated in this 10-Q" })).toBeVisible();
  });
  it("withholds a response for another scope", () => {
    mocks.changes.mockReturnValue(ready({ ...quarterly(), form: "10-K" }));
    render(<ReaderComparison ticker="AAPL" accession={quarter.accession} form="10-Q" section="PII-1A" />);
    openComparison("Compare with the previous risk-factor disclosure");
    expect(screen.queryByRole("article")).not.toBeInTheDocument();
  });
});
