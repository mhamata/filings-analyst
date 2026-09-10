import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Citation } from "../src/api/answers";
import { EvidencePane } from "../src/features/evidence/EvidencePane";
import { openStandaloneEvidence } from "../src/features/evidence/open";
import { createResearchPin, createResearchStore, useResearchStore } from "../src/features/research/store";
import { useChatStore } from "../src/state/chat";

// These synthetic passages exercise source ownership and preservation, not
// financial verification. Exact Microsoft observations have separate tests.
const annual = "0001193125-26-323660";
const exhibit = "0001193125-26-323632";
function sources(): Citation[] {
  const root: Citation = { n: "N1", ticker: "MSFT", company: "Microsoft", form: "8-K", accession: exhibit,
    filed_date: "2026-07-29", document_id: 10, chunk_ids: [101], snippet: "Reported quarter amount.",
    url: `https://www.sec.gov/Archives/edgar/data/789019/${exhibit.replaceAll("-", "")}/exhibit.htm`,
    period_label: "quarter ended June 30, 2026", period_end: "2026-06-30", inputs: ["N2", "N3"],
    evidence_span: { kind: "filing_text", text: "Reported quarter amount.", evidence_role: "value", inputs: ["N2", "N3"],
      supporting_evidence: [{ role: "definition", evidence_id: "N2" }, { role: "unit", evidence_id: "N3" }] } };
  const definition: Citation = { n: "N2", ticker: "MSFT", company: "Microsoft", form: "10-K", accession: annual,
    filed_date: "2026-07-29", document_id: 9, chunk_ids: [102], section: "7", snippet: "Definition from the annual filing.",
    source_url: `https://www.sec.gov/Archives/edgar/data/789019/${annual.replaceAll("-", "")}/annual.htm`,
    evidence_span: { kind: "filing_text", text: "Definition from the annual filing.", evidence_role: "definition" } };
  const unit: Citation = { ...definition, n: "N3", snippet: '<unit id="U_USD">USD</unit>', chunk_ids: undefined,
    evidence_span: { kind: "raw_filing_source", offset_basis: "cached_document", evidence_role: "unit",
      text: '<unit id="U_USD">USD</unit>', source_sha256: "a".repeat(64), element_id: "U_USD", start: 40, end: 67 } };
  return [root, definition, unit];
}
function open(citations = sources(), rootId = "N1") {
  act(() => openStandaloneEvidence({ id: "context-bundle", ticker: "MSFT", title: "Synthetic source context", is_synthetic: true, citations }, rootId));
  render(<EvidencePane />);
}
beforeEach(() => {
  localStorage.clear(); useChatStore.setState({ messages: [], evidence: null });
  useResearchStore.setState({ pins: [] });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("opens a supporting annual definition with its own filing identity", () => {
  open();
  const context = screen.getByRole("region", { name: "Supporting source context" });
  fireEvent.click(within(context).getByRole("button", { name: /N2/ }));
  expect([screen.getByTestId("evidence").textContent?.includes(annual),
    screen.getByTestId("evidence").textContent?.includes("Definition from the annual filing.")]).toEqual([true, true]);
});

it("copies supporting quotes with their original filing attribution", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
  open(); fireEvent.click(screen.getByRole("button", { name: "Copy with citation" }));
  await waitFor(() => expect(writeText).toHaveBeenCalledOnce());
  expect(writeText.mock.calls[0][0]).toContain(`10-K filed 2026-07-29 · accession ${annual}`);
});

it("identifies raw metadata separately and keeps its original extract inspectable", () => {
  open(sources(), "N3");
  expect([screen.queryByRole("button", { name: "Read document" }),
    screen.getByText("Original filing metadata supporting the unit.").textContent,
    screen.getByText('<unit id="U_USD">USD</unit>').textContent]).toEqual([
    null, "Original filing metadata supporting the unit.", '<unit id="U_USD">USD</unit>',
  ]);
});

it("preserves the complete supporting graph after saving and reopening browser storage", () => {
  const citations = sources();
  const pin = createResearchPin(citations[0], (id) => citations.find((source) => source.n === id), true)!;
  const first = createResearchStore(); first.getState().addPin(pin);
  const restored = createResearchStore().getState().pins[0];
  expect(restored.bundle).toEqual(pin.bundle);
});

it("keeps missing supporting context visible and prevents an incomplete save", () => {
  open(sources().slice(0, 2)); fireEvent.click(screen.getByRole("button", { name: "Save source" }));
  expect([screen.getByText("unit: Source unavailable").textContent, useResearchStore.getState().pins.length]).toEqual(["unit: Source unavailable", 0]);
});
