import { StrictMode } from "react";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { InvestigationsSection } from "../src/features/research/InvestigationsSection";
import { createInvestigationStore, INVESTIGATION_VERSION_PREFIX } from "../src/features/research/investigationStore";
import { createResearchPin, createResearchStore } from "../src/features/research/store";
import { useInvestigationNavigation } from "../src/features/research/investigationNavigation";
import { downloadInvestigation } from "../src/features/research/investigationExport";
import { openStandaloneEvidence } from "../src/features/evidence/open";
import type { SavedAnswer } from "../src/features/research/answerSnapshot";

let store: ReturnType<typeof createInvestigationStore>;
let research: ReturnType<typeof createResearchStore>;
vi.mock("../src/features/research/investigationStore", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/investigationStore")>();
  return { ...original, useInvestigationStore: Object.assign(() => store(), { getState: () => store.getState() }) };
});
vi.mock("../src/features/research/store", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/store")>();
  return { ...original, useResearchStore: () => research() };
});
vi.mock("../src/features/research/investigationExport", () => ({ downloadInvestigation: vi.fn() }));
vi.mock("../src/features/evidence/open", () => ({ openStandaloneEvidence: vi.fn() }));

const createdAt = "2026-09-08T12:00:00.000Z";
const pin = (ticker = "MSFT", synthetic = false) => createResearchPin({ n: "F1", ticker, header: `${ticker} revenue`, snippet: "Original source text", value: 10, unit: "USD", period: "2026-06-30",
  evidence_span: { kind: "structured_fact", value: 10, unit: "USD" } }, () => null, synthetic)!;
const answer = (): SavedAnswer => ({ id: "answer-snapshot", answerId: "answer-original", queryId: 1, ticker: "MSFT", requestTicker: "MSFT", tickers: ["MSFT"],
  savedAt: createdAt, question: "What challenges the revenue thesis?", text: "The evidence is conflicting [F1].", trustLine: "Inspect the source limitation", route: "general",
  isSynthetic: false, sourceScope: null, limitations: ["Conflicting source values"], report: null, reportPresentation: null,
  references: [{ citation: { n: "F1", ticker: "MSFT", value: 10, unit: "USD", evidence_span: { kind: "structured_fact", value: 11, unit: "USD" } }, note: "Conflicting values retained" }] });

function selectDraft(id: string) {
  useInvestigationNavigation.getState().select({ investigationId: store.getState().drafts[id].investigationId, draftId: id });
}
function editor() { return within(screen.getByRole("region", { name: "Investigation working draft" })); }
function createInUi(title: string) {
  fireEvent.click(screen.getByRole("button", { name: "New investigation" }));
  fireEvent.change(editor().getByRole("textbox", { name: "Investigation title" }), { target: { value: title } });
}
function openLibrary() { fireEvent.click(screen.getByText("Add saved evidence or answers")); }

beforeEach(() => {
  localStorage.clear(); vi.useFakeTimers(); vi.setSystemTime(createdAt); vi.clearAllMocks();
  store = createInvestigationStore(); research = createResearchStore(); useInvestigationNavigation.getState().select(null);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe("personal investigation workflow", () => {
  it("keeps two company questions and conclusions independent while drafts save as the author writes", () => {
    render(<InvestigationsSection ticker="MSFT" />); createInUi("Cloud durability");
    fireEvent.change(editor().getByRole("textbox", { name: "Research question" }), { target: { value: "Can cloud growth endure?" } });
    fireEvent.change(editor().getByRole("textbox", { name: "My conclusion" }), { target: { value: "Capacity matters." } });
    createInUi("Backlog conversion");
    fireEvent.change(editor().getByRole("textbox", { name: "Research question" }), { target: { value: "When does backlog become revenue?" } });
    fireEvent.click(screen.getByRole("button", { name: /Cloud durability.*working draft/ }));
    const reloaded = createInvestigationStore().getState();
    expect([editor().getByRole("textbox", { name: "Research question" }), editor().getByRole("textbox", { name: "My conclusion" })].map((field) => (field as HTMLTextAreaElement).value)).toEqual(["Can cloud growth endure?", "Capacity matters."]);
    expect([Object.keys(reloaded.drafts).length, screen.getByText("Draft saved in this browser").textContent]).toEqual([2, "Draft saved in this browser"]);
  });

  it("resumes a restored draft once before editing and does not clone it again on rerender", () => {
    const original = store.getState().createInvestigation("MSFT", { question: "Earlier draft" })!;
    store = createInvestigationStore(); selectDraft(original);
    const resume = vi.spyOn(store.getState(), "resumeDraft");
    const view = render(<StrictMode><InvestigationsSection ticker="MSFT" /></StrictMode>);
    fireEvent.change(editor().getByRole("textbox", { name: "Research question" }), { target: { value: "This editor's revision" } });
    view.rerender(<StrictMode><InvestigationsSection ticker="MSFT" /></StrictMode>);
    const selected = useInvestigationNavigation.getState().selection!.draftId!;
    expect([resume.mock.calls.length, Object.keys(store.getState().drafts).length, selected === original, store.getState().drafts[original].content.question, store.getState().drafts[selected].content.question])
      .toEqual([1, 2, false, "Earlier draft", "This editor's revision"]);
  });

  it("retains the selected question and draft when an attached source is opened and research is reopened", () => {
    const source = pin(); research.getState().addPin(source);
    const view = render(<InvestigationsSection ticker="MSFT" />); createInUi("Source continuity"); openLibrary();
    fireEvent.click(screen.getByRole("button", { name: "Attach MSFT MSFT revenue" }));
    fireEvent.click(screen.getByRole("button", { name: "Open attached source" }));
    const selected = useInvestigationNavigation.getState().selection;
    view.unmount(); render(<InvestigationsSection ticker="MSFT" />);
    expect([vi.mocked(openStandaloneEvidence).mock.calls[0], useInvestigationNavigation.getState().selection, Object.keys(store.getState().drafts).length])
      .toEqual([[source.bundle, source.rootId], selected, 1]);
    expect(editor().getByRole("textbox", { name: "Investigation title" })).toHaveValue("Source continuity");
  });

  it("reopens a newly changed external draft without substituting the earlier local copy", () => {
    const originalStore = store, original = store.getState().createInvestigation("MSFT", { question: "Original question" })!;
    store = createInvestigationStore(); selectDraft(original); render(<InvestigationsSection ticker="MSFT" />);
    const firstCopy = useInvestigationNavigation.getState().selection!.draftId!;
    act(() => {
      originalStore.getState().updateDraft(original, { question: "New external question" });
      store.getState().hydrate(); selectDraft(original);
    });
    expect([editor().getByRole("textbox", { name: "Research question" }), store.getState().drafts[firstCopy].content.question])
      .toEqual([expect.objectContaining({ value: "New external question" }), "Original question"]);
  });

  it("inspects and exports the exact draft search hit before explicitly continuing its later edited copy", () => {
    const original = store.getState().createInvestigation("MSFT", { title: "Historical research", question: "Historical phrase", workingView: "Original conclusion" })!;
    store = createInvestigationStore();
    const editedCopy = store.getState().resumeDraft(original)!;
    store.getState().updateDraft(editedCopy, { question: "Edited later", workingView: "Later conclusion" });
    const originalRecord = store.getState().drafts[original], resume = vi.spyOn(store.getState(), "resumeDraft");
    useInvestigationNavigation.getState().select({ investigationId: originalRecord.investigationId, draftId: original, inspectDraft: true });
    const view = render(<StrictMode><InvestigationsSection ticker="MSFT" /></StrictMode>);
    const inspection = within(screen.getByRole("region", { name: "Inspected investigation draft" }));
    fireEvent.click(inspection.getByRole("button", { name: "Export inspected draft" }));
    view.rerender(<StrictMode><InvestigationsSection ticker="MSFT" /></StrictMode>);
    expect([inspection.getByText("Historical phrase").textContent, inspection.queryByRole("textbox"), resume.mock.calls.length,
      useInvestigationNavigation.getState().selection?.draftId, vi.mocked(downloadInvestigation).mock.calls[0], Object.keys(store.getState().drafts).length])
      .toEqual(["Historical phrase", null, 0, original, [originalRecord, "saved"], 2]);
    fireEvent.click(inspection.getByRole("button", { name: "Continue working draft" }));
    expect([editor().getByRole("textbox", { name: "Research question" }), useInvestigationNavigation.getState().selection?.draftId,
      store.getState().drafts[original].content.question, Object.keys(store.getState().drafts).length, resume.mock.calls.length,
      screen.getByText(/Continued your existing working draft, which includes later edits/).textContent])
      .toEqual([expect.objectContaining({ value: "Edited later" }), editedCopy, "Historical phrase", 2, 1, expect.stringContaining("inspected draft remains available")]);
  });

  it("shows the current character count and native limit for every investigation text field", () => {
    render(<InvestigationsSection ticker="MSFT" />); createInUi("Limit counts");
    const title = editor().getByRole("textbox", { name: "Investigation title" });
    expect(title).toHaveAccessibleDescription("12 of 300 characters");
    expect(title).toHaveAttribute("maxlength", "300");
    for (const label of ["Research question", "My conclusion", "My assumptions", "Open questions", "What would make me reconsider"]) {
      const field = editor().getByRole("textbox", { name: label });
      expect(field).toHaveAccessibleDescription("0 of 50,000 characters");
      expect(field).toHaveAttribute("maxlength", "50000");
    }
    fireEvent.change(editor().getByRole("textbox", { name: "Research question" }), { target: { value: "12345" } });
    expect(editor().getByRole("textbox", { name: "Research question" })).toHaveAccessibleDescription("5 of 50,000 characters");
  });

  it("classifies copied sources as context until the author chooses supporting or opposing evidence", () => {
    research.getState().addPin(pin()); render(<InvestigationsSection ticker="MSFT" />); createInUi("Classification"); openLibrary();
    fireEvent.click(screen.getByRole("button", { name: "Attach MSFT MSFT revenue" }));
    expect(screen.getByRole("combobox", { name: "How this relates to my question" })).toHaveValue("context");
    fireEvent.change(screen.getByRole("combobox", { name: "How this relates to my question" }), { target: { value: "challenges" } });
    fireEvent.change(screen.getByRole("textbox", { name: "My explanation" }), { target: { value: "This challenges my timing assumption." } });
    const attachment = Object.values(store.getState().drafts)[0].content.attachments[0];
    expect([attachment.stance, attachment.note, attachment.snapshot.kind === "pin" && attachment.snapshot.pin.bundle.citations[0].snippet])
      .toEqual(["challenges", "This challenges my timing assumption.", "Original source text"]);
  });

  it("allows a source from another company without relabeling its owner or synthetic status", () => {
    research.getState().addPin(pin("AAPL", true)); render(<InvestigationsSection ticker="MSFT" />); createInUi("Peer context"); openLibrary();
    fireEvent.change(screen.getByRole("combobox", { name: "Saved research company" }), { target: { value: "AAPL" } });
    fireEvent.click(screen.getByRole("button", { name: "Attach AAPL AAPL revenue" }));
    const attached = within(screen.getByRole("article", { name: "Attached evidence: AAPL revenue" }));
    expect([attached.getByText("AAPL").textContent, attached.getByText("Synthetic demo snapshot").textContent, Object.values(store.getState().drafts)[0].ticker])
      .toEqual(["AAPL", "Synthetic demo snapshot", "MSFT"]);
  });

  it("keeps the original update and embedded evidence after later edits and removal from the saved library", () => {
    const source = pin(); research.getState().addPin(source);
    render(<InvestigationsSection ticker="MSFT" />); createInUi("Versioned view"); openLibrary();
    fireEvent.click(screen.getByRole("button", { name: "Attach MSFT MSFT revenue" }));
    fireEvent.change(editor().getByRole("textbox", { name: "My conclusion" }), { target: { value: "Original view" } });
    fireEvent.click(screen.getByRole("button", { name: "Save update" }));
    const firstId = useInvestigationNavigation.getState().selection!.versionId!;
    expect(within(screen.getByRole("region", { name: "Saved investigation update" })).queryByRole("textbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Working draft Recorded/ }));
    fireEvent.change(editor().getByRole("textbox", { name: "My conclusion" }), { target: { value: "Revised view" } });
    fireEvent.click(screen.getByRole("button", { name: "Remove attachment from draft" }));
    act(() => research.getState().removePin(source.id));
    fireEvent.click(screen.getByRole("button", { name: "Save update" }));
    fireEvent.click(screen.getByRole("button", { name: "Open update 1, history entry 2" }));
    fireEvent.click(screen.getByRole("button", { name: "Open attached source" }));
    expect([screen.getByText("Original view").textContent, store.getState().versions[firstId].content.attachments.length,
      vi.mocked(openStandaloneEvidence).mock.calls[0], research.getState().pins.length]).toEqual(["Original view", 1, [source.bundle, source.rootId], 0]);
  });

  it("starts one new draft from an older update and preserves that update's original content", () => {
    const draft = store.getState().createInvestigation("MSFT", { workingView: "Saved conclusion" })!;
    const versionId = store.getState().saveUpdate(draft).versionId!;
    useInvestigationNavigation.getState().select({ investigationId: store.getState().drafts[draft].investigationId, versionId });
    const view = render(<InvestigationsSection ticker="MSFT" />);
    fireEvent.click(screen.getByRole("button", { name: "Start a new draft from this update" }));
    view.rerender(<InvestigationsSection ticker="MSFT" />);
    fireEvent.change(editor().getByRole("textbox", { name: "My conclusion" }), { target: { value: "Reconsidered" } });
    expect([Object.keys(store.getState().drafts).length, store.getState().versions[versionId].content.workingView, editor().getByRole("textbox", { name: "My conclusion" })])
      .toEqual([2, "Saved conclusion", expect.objectContaining({ value: "Reconsidered" })]);
  });

  it("retains a saved answer's original limitations while refusing navigation through conflicting evidence", () => {
    const saved = answer(); research.getState().addAnswer(saved); render(<InvestigationsSection ticker="MSFT" />); createInUi("Challenge answer"); openLibrary();
    fireEvent.click(screen.getByRole("button", { name: `Attach MSFT ${saved.question}` }));
    fireEvent.click(screen.getByRole("button", { name: "Save update" }));
    act(() => research.getState().removeAnswer(saved.id));
    const attached = within(screen.getByRole("article", { name: `Attached answer: ${saved.question}` }));
    fireEvent.click(attached.getByText("Read complete attached snapshot"));
    expect([attached.getByText("Conflicting source values").textContent, attached.getByText(/Source navigation unavailable:/).textContent,
      attached.queryByRole("button", { name: /Open attached answer source/ }), vi.mocked(openStandaloneEvidence).mock.calls.length])
      .toEqual(["Conflicting source values", expect.stringContaining("incomplete, conflicting or unreadable"), null, 0]);
  });

  it("shows unsaved draft changes after a storage failure and exports their exact current content", () => {
    render(<InvestigationsSection ticker="MSFT" />); createInUi("Recoverable");
    const failure = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Quota"); });
    fireEvent.change(editor().getByRole("textbox", { name: "My conclusion" }), { target: { value: "Unsaved personal judgment" } });
    fireEvent.click(screen.getByRole("button", { name: "Export working draft" }));
    expect([screen.getByText("Draft has unsaved changes in this tab").textContent,
      vi.mocked(downloadInvestigation).mock.calls[0][0].content.workingView, vi.mocked(downloadInvestigation).mock.calls[0][1]])
      .toEqual(["Draft has unsaved changes in this tab", "Unsaved personal judgment", "unsaved"]);
    failure.mockRestore(); fireEvent.click(screen.getByRole("button", { name: "Retry saving investigations" }));
    expect(screen.getByText("Draft saved in this browser")).toBeInTheDocument();
  });

  it("labels a failed update snapshot as unsaved while retaining the editable draft", () => {
    render(<InvestigationsSection ticker="MSFT" />); createInUi("Failed update");
    const write = Storage.prototype.setItem;
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key, value) {
      if (key.startsWith(INVESTIGATION_VERSION_PREFIX)) throw new Error("Quota"); write.call(this, key, value);
    });
    fireEvent.click(screen.getByRole("button", { name: "Save update" }));
    expect([screen.getByText("Unsaved snapshot").textContent, editor().getByRole("textbox", { name: "Investigation title" })]).toEqual(["Unsaved snapshot", expect.objectContaining({ value: "Failed update" })]);
    fireEvent.click(screen.getByRole("button", { name: "Open update 1, history entry 1" }));
    expect(screen.getByText(/Not yet saved in this browser/)).toBeInTheDocument();
  });

  it("requires review of every concurrent saved update before combining ancestry and preserves the author's text", () => {
    const draft = store.getState().createInvestigation("MSFT", { title: "Two readings", workingView: "My considered conclusion" })!;
    const firstId = store.getState().saveUpdate(draft).versionId!, first = store.getState().versions[firstId];
    for (const [id, workingView] of [["branch-a", "First external view"], ["branch-b", "Second external view"]]) {
      localStorage.setItem(INVESTIGATION_VERSION_PREFIX + id, JSON.stringify({ ...first, id, parentVersionIds: [firstId], generation: 2, content: { ...first.content, workingView } }));
    }
    store.getState().hydrate(); selectDraft(draft); render(<InvestigationsSection ticker="MSFT" />);
    const review = within(screen.getByRole("complementary", { name: "Review separate saved updates" }));
    const combine = review.getByRole("button", { name: "Use this draft after reviewing all updates" });
    expect(combine).toBeDisabled();
    fireEvent.click(review.getByRole("checkbox", { name: "I reviewed current update 1" }));
    expect(combine).toBeDisabled();
    fireEvent.click(review.getByRole("checkbox", { name: "I reviewed current update 2" }));
    fireEvent.click(combine);
    expect(store.getState().drafts[draft].content.workingView).toBe("My considered conclusion");
    fireEvent.click(screen.getByRole("button", { name: "Save update" }));
    const selected = store.getState().versions[useInvestigationNavigation.getState().selection!.versionId!];
    expect([[...selected.parentVersionIds].sort(), selected.content.workingView]).toEqual([["branch-a", "branch-b"], "My considered conclusion"]);
  });

  it("does not label retained unconfirmed version bytes as a confirmed saved update", () => {
    const draft = store.getState().createInvestigation("MSFT", { workingView: "Retained original" })!;
    const versionId = store.getState().saveUpdate(draft).versionId!;
    localStorage.setItem(INVESTIGATION_VERSION_PREFIX + versionId, "{broken"); store.getState().hydrate();
    useInvestigationNavigation.getState().select({ investigationId: store.getState().drafts[draft].investigationId, versionId });
    render(<InvestigationsSection ticker="MSFT" />);
    fireEvent.click(screen.getByRole("button", { name: "Export this update" }));
    expect([screen.getByText("Retained original").textContent, vi.mocked(downloadInvestigation).mock.calls[0][1], screen.queryByText("Current saved update")])
      .toEqual(["Retained original", "unconfirmed", null]);
  });
});
