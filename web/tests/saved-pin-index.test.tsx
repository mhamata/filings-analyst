import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Citation } from "../src/api/answers";
import { SavedPinIndex } from "../src/features/research/SavedPinIndex";
import { openIndexedPin, savedPinEvidence } from "../src/features/research/pinNavigation";
import { createResearchPin, PIN_PREFIX, useResearchStore, type ResearchPin } from "../src/features/research/store";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { useEvidenceStore } from "../src/state/evidence";

const excerpt = "  Exact selected sentence about tariffs. ";
function makePin(ticker = "AAPL", index = 0, synthetic = true): ResearchPin {
  const source: Citation = { n: 1, ticker, header: `${ticker} risk sentence ${index}`, form: "10-K", accession: `demo-${ticker}-10-K-2024`,
    document_id: 17, chunk_ids: [101], section: "1A", reader_block: "p-101", reader_offset: 0,
    reader_selection: { blockId: "p-101", start: 20, end: 20 + excerpt.length, text: excerpt },
    snippet: excerpt, evidence_span: { kind: "filing_text", text: excerpt, document_id: 17, chunk_ids: [101] } };
  const pin = createResearchPin(source, () => null, synthetic)!;
  pin.savedAt = new Date(Date.UTC(2026, 8, 7, 0, index)).toISOString();
  return pin;
}
function save(...pins: ResearchPin[]) {
  for (const pin of pins) useResearchStore.getState().addPin(pin);
}
function row(ticker: string, index = 0) {
  return screen.getByRole("article", { name: `${ticker} saved pin ${ticker} risk sentence ${index}` });
}

beforeEach(() => {
  localStorage.clear(); useResearchStore.getState().hydrate();
  useAppStore.setState({ ticker: "MSFT", evidenceOpen: false });
  useChatStore.getState().reset(); useEvidenceStore.getState().setBundle(null);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("saved pins across companies", () => {
  it("finds the original owner when a sentence was saved under another active company", () => {
    const pin = makePin(); save(pin); render(<SavedPinIndex />);
    expect([row("AAPL").textContent, useAppStore.getState().ticker]).toEqual([expect.stringContaining(pin.bundle.citations[0].accession!), "MSFT"]);
  });

  it("opens the complete original sentence and source graph without changing company or asking", () => {
    const pin = makePin(); save(pin); render(<SavedPinIndex />);
    const ask = vi.spyOn(useChatStore.getState(), "ask");
    fireEvent.click(within(row("AAPL")).getByRole("button", { name: "Open saved source" }));
    expect({ bundle: useEvidenceStore.getState().bundle, company: useAppStore.getState().ticker, evidence: useChatStore.getState().evidence,
      mobile: useChatStore.getState().mobile, questions: ask.mock.calls.length }).toEqual({ bundle: pin.bundle, company: "MSFT",
      evidence: { answerId: pin.id, n: pin.rootId }, mobile: "work", questions: 0 });
  });

  it("opens the owning company's notes only through the explicitly labelled action", () => {
    save(makePin()); render(<SavedPinIndex />);
    fireEvent.click(screen.getByRole("button", { name: "Open AAPL notes" }));
    expect([useAppStore.getState().ticker, useAppStore.getState().evidenceOpen, useChatStore.getState().etab, useChatStore.getState().mobile]).toEqual(["AAPL", true, "research", "evid"]);
  });

  it("pages ten pins without hiding companies outside the current page", () => {
    save(...Array.from({ length: 11 }, (_, index) => makePin("AAPL", index)), makePin("MSFT", 12));
    render(<SavedPinIndex />);
    expect(screen.getAllByRole("article")).toHaveLength(10);
    fireEvent.click(screen.getByRole("button", { name: "Next pins" }));
    expect(screen.getAllByRole("article")).toHaveLength(2);
    expect(screen.getByRole("heading", { name: "Pins 12" })).toHaveFocus();
    fireEvent.change(screen.getByRole("combobox", { name: "Pins by company" }), { target: { value: "MSFT" } });
    expect(screen.getAllByRole("article").map((entry) => entry.getAttribute("aria-label"))).toEqual(["MSFT saved pin MSFT risk sentence 12"]);
  });

  it("labels live and synthetic snapshots separately without filtering either by runtime", () => {
    save(makePin("AAPL", 0, false), makePin("AAPL", 1, true)); render(<SavedPinIndex />);
    expect([within(row("AAPL", 0)).getByText("Filing snapshot").textContent,
      within(row("AAPL", 1)).getByText("Synthetic demo").textContent]).toEqual(["Filing snapshot", "Synthetic demo"]);
  });

  it("rechecks a silent cross-tab tombstone before opening a stale rendered row", () => {
    const pin = makePin(); save(pin); render(<SavedPinIndex />);
    localStorage.setItem(PIN_PREFIX + pin.id, JSON.stringify({ version: 2, id: pin.id, deleted: true }));
    fireEvent.click(within(row("AAPL")).getByRole("button", { name: "Open saved source" }));
    expect([useEvidenceStore.getState().bundle, screen.getByRole("status").textContent]).toEqual([null, expect.stringContaining("no longer available")]);
  });

  it("does not change company when the chosen pin's stored record became unreadable", () => {
    const pin = makePin(); save(pin); render(<SavedPinIndex />);
    localStorage.setItem(PIN_PREFIX + pin.id, "{unreadable");
    fireEvent.click(screen.getByRole("button", { name: "Open AAPL notes" }));
    expect([useAppStore.getState().ticker, localStorage.getItem(PIN_PREFIX + pin.id), screen.getByRole("alert").textContent]).toEqual(["MSFT", "{unreadable", expect.stringContaining("unreadable")]);
  });

  it("removes only the clicked pin through its existing tombstone and preserves unrelated research", () => {
    const apple = makePin(), microsoft = makePin("MSFT"); save(apple, microsoft);
    useResearchStore.getState().setNote("AAPL", "User note"); render(<SavedPinIndex />);
    fireEvent.click(within(row("AAPL")).getByRole("button", { name: /^Remove AAPL pin/ }));
    expect([JSON.parse(localStorage.getItem(PIN_PREFIX + apple.id)!), useResearchStore.getState().pins.map((pin) => pin.id), useResearchStore.getState().notes.AAPL]).toEqual([
      { version: 2, id: apple.id, deleted: true }, [microsoft.id], "User note",
    ]);
  });

  it("updates the visible index after a storage event without writing existing records", () => {
    const pin = makePin(); save(pin); render(<SavedPinIndex />);
    localStorage.setItem(PIN_PREFIX + pin.id, JSON.stringify({ version: 2, id: pin.id, deleted: true }));
    const write = vi.spyOn(Storage.prototype, "setItem");
    act(() => window.dispatchEvent(new StorageEvent("storage", { key: PIN_PREFIX + pin.id })));
    expect([screen.queryAllByRole("article").length, write.mock.calls.length]).toEqual([0, 0]);
  });

  it("keeps a failed new pin visible with its storage warning and later retries the same record", () => {
    const pin = makePin();
    const write = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Full"); });
    save(pin); render(<SavedPinIndex />);
    expect(screen.getByRole("alert")).toHaveTextContent("kept in this tab");
    fireEvent.click(within(row("AAPL")).getByRole("button", { name: "Open saved source" }));
    expect(useChatStore.getState().evidence).toEqual({ answerId: pin.id, n: pin.rootId });
    write.mockRestore();
    fireEvent.click(screen.getByRole("button", { name: "Retry saving research" }));
    expect(JSON.parse(localStorage.getItem(PIN_PREFIX + pin.id)!).pin).toEqual(pin);
    fireEvent.click(within(row("AAPL")).getByRole("button", { name: "Open saved source" }));
    expect(useChatStore.getState().evidence).toEqual({ answerId: pin.id, n: pin.rootId });
  });

  it("renders untrusted source titles as text", () => {
    const pin = makePin(); pin.bundle.citations[0].header = '<img src=x onerror="alert(1)">'; save(pin);
    const { container } = render(<SavedPinIndex />);
    expect([container.querySelector("img"), screen.getByRole("heading", { name: pin.bundle.citations[0].header! }).textContent]).toEqual([null, pin.bundle.citations[0].header]);
  });

  it("does not reopen missing pins or invent a replacement source", () => {
    expect([openIndexedPin("missing", "evidence"), useEvidenceStore.getState().bundle]).toEqual([expect.stringContaining("no longer available"), null]);
  });
});

describe("saved pin evidence guards", () => {
  it("preserves a genuine zero-valued financial source", () => {
    const pin = makePin(); pin.bundle.citations[0] = { n: 1, ticker: "AAPL", value: 0, unit: "USD" };
    expect(savedPinEvidence(pin)).toEqual(pin.bundle);
  });
  it("withholds a root with no remaining source content", () => {
    const pin = makePin(); pin.bundle.citations[0] = { n: 1, ticker: "AAPL", header: "Unknown source" };
    expect(savedPinEvidence(pin)).toBeNull();
  });
  it("withholds a source whose top-level document disagrees with its saved passage", () => {
    const pin = makePin(); pin.bundle.citations[0].document_id = 99;
    expect(savedPinEvidence(pin)).toBeNull();
  });
  it("withholds incomplete formula closure instead of opening a partial result", () => {
    const pin = makePin(); pin.bundle.citations[0] = { n: 1, ticker: "AAPL", value: 10, derived: true, formula: "F1 + F2", inputs: ["F1", "F2"] };
    expect(savedPinEvidence(pin)).toBeNull();
  });
  it("withholds mismatched owning-company metadata", () => {
    const pin = makePin(); pin.ticker = "MSFT";
    expect(savedPinEvidence(pin)).toBeNull();
  });
});
