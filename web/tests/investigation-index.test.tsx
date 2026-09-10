import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { InvestigationIndex } from "../src/features/research/InvestigationIndex";
import { emptyInvestigationContent, type InvestigationVersion } from "../src/features/research/investigationModels";
import { INVESTIGATION_DRAFT_PREFIX, INVESTIGATION_VERSION_PREFIX, useInvestigationStore } from "../src/features/research/investigationStore";
import { useInvestigationNavigation } from "../src/features/research/investigationNavigation";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";

function version(id: string, patch: Partial<InvestigationVersion> = {}): InvestigationVersion {
  return { schemaVersion: 1, id, investigationId: `investigation-${id}`, ticker: "MSFT", createdAt: "2026-09-08T03:00:00.000Z",
    generation: 1, parentVersionIds: [], content: { ...emptyInvestigationContent(), title: `Research ${id}` }, ...patch };
}
function save(...records: InvestigationVersion[]) {
  for (const record of records) localStorage.setItem(INVESTIGATION_VERSION_PREFIX + record.id, JSON.stringify(record));
  useInvestigationStore.getState().hydrate();
}
beforeEach(() => {
  localStorage.clear();
  useInvestigationStore.setState({ drafts: {}, versions: {}, persistence: {}, issues: [] });
  useInvestigationStore.getState().hydrate();
  useInvestigationNavigation.getState().select(null);
  useAppStore.setState({ ticker: "AAPL", evidenceOpen: false });
  useChatStore.getState().reset();
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("investigation search navigation", () => {
  it("opens a matching original draft for inspection without substituting or creating an edited copy", () => {
    const original = { schemaVersion: 1, id: "original-draft", investigationId: "separate-drafts", ticker: "MSFT", updatedAt: "2026-09-08T03:00:00.000Z",
      baseVersionIds: [], content: { ...emptyInvestigationContent(), question: "Historical phrase" } };
    localStorage.setItem(INVESTIGATION_DRAFT_PREFIX + original.id, JSON.stringify(original));
    useInvestigationStore.getState().hydrate();
    const ownedId = useInvestigationStore.getState().resumeDraft(original.id)!;
    useInvestigationStore.getState().updateDraft(ownedId, { question: "Edited later" });
    render(<InvestigationIndex />);
    fireEvent.change(screen.getByRole("searchbox", { name: "Search investigations" }), { target: { value: "Historical phrase" } });
    fireEvent.click(screen.getByRole("button", { name: "Open this draft" }));
    expect([useInvestigationNavigation.getState().selection, useInvestigationStore.getState().drafts[ownedId].content.question,
      Object.keys(useInvestigationStore.getState().drafts).length]).toEqual([{ investigationId: original.investigationId, draftId: original.id, inspectDraft: true }, "Edited later", 2]);
  });

  it("opens the exact earlier update and owning company without sending a new research question", () => {
    const first = version("first", { content: { ...emptyInvestigationContent(), title: "Cloud thesis", workingView: "Historical unique view" } });
    const second = version("second", { investigationId: first.investigationId, generation: 2, parentVersionIds: [first.id],
      content: { ...first.content, workingView: "Current revised view" } });
    save(first, second); render(<InvestigationIndex />);
    const ask = vi.spyOn(useChatStore.getState(), "ask");
    fireEvent.change(screen.getByRole("searchbox", { name: "Search investigations" }), { target: { value: "historical unique" } });
    fireEvent.click(screen.getByRole("button", { name: "Open this saved update" }));
    expect([useInvestigationNavigation.getState().selection, useAppStore.getState().ticker, useChatStore.getState().etab,
      useChatStore.getState().mobile, ask.mock.calls.length]).toEqual([{ investigationId: first.investigationId, versionId: first.id }, "MSFT", "research", "evid", 0]);
  });

  it("filters by company across all result pages", () => {
    save(...Array.from({ length: 10 }, (_, index) => version(`msft-${index}`)), version("apple", { ticker: "AAPL" }));
    render(<InvestigationIndex />);
    expect(screen.getAllByRole("article")).toHaveLength(8);
    fireEvent.click(screen.getByRole("button", { name: "Next investigations" }));
    expect(screen.getAllByRole("article")).toHaveLength(3);
    fireEvent.change(screen.getByRole("combobox", { name: "Investigations by company" }), { target: { value: "AAPL" } });
    expect(screen.getAllByRole("article").map((item) => within(item).getByRole("heading").textContent)).toEqual(["Research apple"]);
  });

  it("keeps a previously loaded update inspectable with an honest warning after storage becomes unreadable", () => {
    const first = version("old-source"); save(first); render(<InvestigationIndex />);
    localStorage.setItem(INVESTIGATION_VERSION_PREFIX + first.id, "{broken");
    fireEvent.click(screen.getByRole("button", { name: "Open this saved update" }));
    expect([useInvestigationNavigation.getState().selection, screen.getByRole("article").textContent,
      localStorage.getItem(INVESTIGATION_VERSION_PREFIX + first.id)]).toEqual([{ investigationId: first.investigationId, versionId: first.id },
      expect.stringContaining("Save status unavailable"), "{broken"]);
  });

  it("adds another tab's update to the index without modifying its stored record", () => {
    render(<InvestigationIndex />); const record = version("external");
    const raw = JSON.stringify(record); localStorage.setItem(INVESTIGATION_VERSION_PREFIX + record.id, raw);
    const writes = vi.spyOn(Storage.prototype, "setItem");
    act(() => window.dispatchEvent(new StorageEvent("storage", { key: INVESTIGATION_VERSION_PREFIX + record.id })));
    expect([screen.getByRole("heading", { name: "Research external" }).textContent, writes.mock.calls.length,
      localStorage.getItem(INVESTIGATION_VERSION_PREFIX + record.id)]).toEqual(["Research external", 0, raw]);
  });

  it("renders private user text as literal text and does not create executable markup", () => {
    const title = '<img src=x onerror="sendNotes()">';
    save(version("literal", { content: { ...emptyInvestigationContent(), title, question: "<script>privateResearch()</script>" } }));
    const { container } = render(<InvestigationIndex />);
    expect([screen.getByRole("heading", { name: title }).textContent, container.querySelector("img,script")]).toEqual([title, null]);
  });
});
