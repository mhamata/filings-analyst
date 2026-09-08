import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { InvestigationTransfer } from "../src/features/research/InvestigationTransferPanel";
import { InvestigationIndex } from "../src/features/research/InvestigationIndex";
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { createInvestigationBackup, downloadInvestigationBackup, INVESTIGATION_RESTORE_PREFIX } from "../src/features/research/investigationTransfer";
import { investigationMarkdown } from "../src/features/research/investigationExport";
import { useInvestigationNavigation } from "../src/features/research/investigationNavigation";
import { useChatStore } from "../src/state/chat";

let store: ReturnType<typeof createInvestigationStore>;
let storage: Storage;
vi.mock("../src/features/research/investigationStore", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/investigationStore")>();
  return { ...original, useInvestigationStore: Object.assign(() => store(), { getState: () => store.getState() }) };
});
vi.mock("../src/features/research/investigationTransfer", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/investigationTransfer")>();
  return { ...original, downloadInvestigationBackup: vi.fn() };
});
function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null, getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => { values.set(key, value); }, removeItem: (key) => { values.delete(key); }, clear: () => values.clear() };
}
function seed() {
  const sourceStorage = memoryStorage(), source = createInvestigationStore(() => sourceStorage);
  const cloud = source.getState().createInvestigation("MSFT", { title: "Cloud thesis", question: "Historical cloud question" })!;
  const first = source.getState().saveUpdate(cloud).versionId!;
  source.getState().updateDraft(cloud, { question: "Later cloud question" });
  const second = source.getState().saveUpdate(cloud).versionId!;
  const apple = source.getState().createInvestigation("AAPL", { title: "Consumer demand", question: "Consumer demand question" })!;
  const ids = [source.getState().drafts[cloud].investigationId, source.getState().drafts[apple].investigationId];
  return { source, sourceStorage, cloud, apple, first, second, ids, backup: createInvestigationBackup(source.getState(), ids) };
}
function show() { render(<InvestigationTransfer />); fireEvent.click(screen.getByText("Back up or restore investigations")); }
async function loadFile(content: string, name = "research.json") {
  const file = new File([content], name, { type: name.endsWith(".json") ? "application/json" : "text/markdown" });
  Object.defineProperty(file, "text", { value: () => Promise.resolve(content) });
  await act(async () => { fireEvent.change(screen.getByLabelText("Investigation recovery file"), { target: { files: [file] } }); });
}
const restore = () => fireEvent.click(screen.getByRole("button", { name: "Restore reviewed investigations" }));
const preview = () => fireEvent.click(screen.getByRole("button", { name: "Preview selected restore" }));

beforeEach(() => {
  vi.clearAllMocks(); localStorage.clear(); storage = memoryStorage(); store = createInvestigationStore(() => storage);
  useInvestigationNavigation.getState().select(null); useChatStore.getState().reset();
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("reviewed investigation backup and restore", () => {
  it("offers restore from the empty investigation library", () => {
    render(<InvestigationIndex />); fireEvent.click(screen.getByText("Back up or restore investigations"));
    expect([screen.getByLabelText("Investigation recovery file"), screen.getByRole("button", { name: "Prepare selected backup" })])
      .toEqual([expect.any(HTMLInputElement), expect.objectContaining({ disabled: true })]);
  });

  it("prepares whole selected investigations and downloads that snapshot after later edits", () => {
    const records = seed(); store = records.source; show();
    const choices = within(screen.getByRole("group", { name: "Investigations to back up" }));
    fireEvent.click(choices.getByRole("checkbox", { name: /MSFT · Cloud thesis/ }));
    fireEvent.click(screen.getByRole("button", { name: "Prepare selected backup" }));
    expect(screen.getByLabelText("Prepared backup review")).toHaveTextContent("1 investigations · 3 records");
    act(() => { store.getState().updateDraft(records.cloud, { question: "Changed after preparation" }); });
    fireEvent.click(screen.getByRole("button", { name: "Download prepared backup" }));
    const downloaded = vi.mocked(downloadInvestigationBackup).mock.calls[0][0];
    expect([downloaded.records.length, downloaded.records.find((item) => item.record.id === records.cloud)?.record.content.question,
      downloaded.records.some((item) => item.record.id === records.apple)]).toEqual([3, "Later cloud question", false]);
    expect(screen.getByLabelText("Prepared backup review")).toHaveTextContent("will not include later edits");
    fireEvent.click(choices.getByRole("checkbox", { name: /AAPL · Consumer demand/ }));
    expect(screen.queryByRole("button", { name: "Download prepared backup" })).not.toBeInTheDocument();
  });

  it("previews counts and exact records before restoring and opening the original draft for inspection", async () => {
    const records = seed(); show(); await loadFile(JSON.stringify(records.backup));
    expect(Object.keys(store.getState().drafts)).toHaveLength(0); preview();
    expect(screen.getByLabelText("Restore preview")).toHaveTextContent("2 investigations · 4 records");
    expect(Object.keys(store.getState().drafts)).toHaveLength(0); restore();
    const recovered = screen.getByLabelText("Restore preview");
    fireEvent.click(within(recovered).getByText("Inspect record details (4)"));
    fireEvent.click(screen.getByRole("button", { name: `Inspect recovered draft: ${records.cloud}` }));
    expect([useInvestigationNavigation.getState().selection, Object.keys(store.getState().drafts).length, useChatStore.getState().questionsAsked])
      .toEqual([{ investigationId: records.ids[0], draftId: records.cloud, inspectDraft: true }, 2, 0]);
    expect(screen.getByText(/complete selected records were restored and read back/)).toBeInTheDocument();
  });

  it("restores only the explicitly retained whole-investigation selection", async () => {
    const records = seed(); show(); await loadFile(JSON.stringify(records.backup));
    fireEvent.click(within(screen.getByRole("group", { name: "Investigations to restore" })).getByRole("checkbox", { name: /AAPL · Consumer demand/ }));
    preview(); restore();
    expect([Object.keys(store.getState().drafts), Object.keys(store.getState().versions).sort()]).toEqual([[records.cloud], [records.first, records.second].sort()]);
  });

  it("clears an actionable preview when its file selection changes and ignores a slower earlier read", async () => {
    const first = seed(), other = seed(); other.backup.records.forEach((item) => { item.record.content.title = "Second file research"; });
    show(); await loadFile(JSON.stringify(first.backup)); preview();
    let finish: (text: string) => void = () => undefined;
    const slow = new File(["pending"], "slow.json"); Object.defineProperty(slow, "text", { value: () => new Promise<string>((resolve) => { finish = resolve; }) });
    fireEvent.change(screen.getByLabelText("Investigation recovery file"), { target: { files: [slow] } });
    expect(screen.queryByRole("button", { name: "Restore reviewed investigations" })).not.toBeInTheDocument();
    await loadFile(JSON.stringify(other.backup), "second.json");
    await act(async () => { finish(JSON.stringify(first.backup)); });
    preview(); restore();
    expect(Object.values(store.getState().drafts).map((item) => item.content.title)).toEqual(["Second file research", "Second file research"]);
  });

  it("clears a stale restore review when the imported investigation choices change", async () => {
    const records = seed(); show(); await loadFile(JSON.stringify(records.backup)); preview();
    fireEvent.click(within(screen.getByRole("group", { name: "Investigations to restore" })).getByRole("checkbox", { name: /AAPL · Consumer demand/ }));
    expect(screen.queryByRole("button", { name: "Restore reviewed investigations" })).not.toBeInTheDocument();
    expect(Object.keys(store.getState().drafts)).toHaveLength(0);
  });

  it("retains existing research after malformed or oversized input", async () => {
    const id = store.getState().createInvestigation("MSFT", { question: "Keep my existing research" })!; show(); await loadFile("{invalid");
    expect(screen.getByText(/incomplete or invalid JSON/)).toBeInTheDocument();
    const large = new File([], "large.json"); Object.defineProperty(large, "size", { value: 25_000_001 });
    fireEvent.change(screen.getByLabelText("Investigation recovery file"), { target: { files: [large] } });
    expect([store.getState().drafts[id].content.question, screen.queryByRole("button", { name: "Restore reviewed investigations" })])
      .toEqual(["Keep my existing research", null]);
    expect(screen.getByText(/exceeds the 25 MB recovery limit/)).toBeInTheDocument();
  });

  it("shows conflicting IDs and prevents restore instead of replacing existing content", async () => {
    const records = seed(); store = records.source;
    store.getState().updateDraft(records.cloud, { question: "Conflicting existing question" }); show(); await loadFile(JSON.stringify(records.backup)); preview();
    expect(screen.getByRole("button", { name: "Restore reviewed investigations" })).toBeDisabled();
    expect(screen.getByLabelText("Restore preview")).toHaveTextContent(`Conflicting record IDs: ${records.cloud}`);
    expect(store.getState().drafts[records.cloud].content.question).toBe("Conflicting existing question");
  });

  it("requires another preview and explicit action when destination research changes after review", async () => {
    const records = seed(); show(); await loadFile(JSON.stringify(records.backup)); preview();
    act(() => { store.getState().createInvestigation("MSFT", { title: "A separate concurrent investigation" }); });
    // A change in this selected investigation's identity scope, not an unrelated
    // company question, invalidates the reviewed destination signature.
    const external = createInvestigationStore(() => storage);
    external.getState().restoreBackup(external.getState().previewRestore({ ...records.backup, records: [records.backup.records.find((item) => item.record.id === records.apple)!] }, [records.ids[1]]));
    restore();
    expect(screen.getByText(/changed after this preview/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restore reviewed investigations" })).not.toBeInTheDocument();
    preview();
    expect(store.getState().drafts[records.cloud]).toBeUndefined();
    restore(); expect(store.getState().drafts[records.cloud].content.question).toBe("Later cloud question");
  });

  it("retries the same reviewed object after a failed write and confirms only complete readback", async () => {
    const records = seed(); show(); await loadFile(JSON.stringify(records.backup)); preview();
    const action = vi.spyOn(store.getState(), "restoreBackup");
    const write = storage.setItem.bind(storage);
    const failure = vi.spyOn(storage, "setItem").mockImplementation((key, value) => { if (key.startsWith(INVESTIGATION_RESTORE_PREFIX)) throw new Error("Quota"); write(key, value); });
    restore(); expect(screen.getByText(/Restore could not be confirmed/)).toBeInTheDocument();
    expect(Object.keys(store.getState().drafts)).toHaveLength(0);
    failure.mockRestore(); fireEvent.click(screen.getByRole("button", { name: "Retry reviewed restore" }));
    expect([action.mock.calls.length, action.mock.calls[0][0] === action.mock.calls[1][0], Object.keys(store.getState().drafts).length]).toEqual([2, true, 2]);
  });

  it("labels legacy single-record recovery and missing parents without claiming complete history", async () => {
    const records = seed(), record = records.source.getState().versions[records.second]; show();
    await loadFile(investigationMarkdown(record, "saved"), "old-export.md"); preview();
    expect(screen.getByText(/Single-record recovery; this file does not contain a whole investigation history/)).toBeInTheDocument();
    expect(screen.getByLabelText("Restore preview")).toHaveTextContent(`Missing parent updates: ${records.first}`);
    restore(); expect(screen.getByText(/selected records were recovered and read back, but parent history is incomplete/)).toBeInTheDocument();
    expect(store.getState().versions[records.second].createdAt).toBe(record.createdAt);
  });

  it("does not open a changed recovered draft as if it were the original imported record", async () => {
    // Exact duplicate recovery can include a draft already owned by this
    // editor. A later local edit must not masquerade as the imported snapshot.
    const records = seed(); store = records.source; show(); await loadFile(JSON.stringify(records.backup)); preview(); restore();
    act(() => { store.getState().updateDraft(records.cloud, { question: "Changed after restore" }); });
    fireEvent.click(within(screen.getByLabelText("Restore preview")).getByText("Inspect record details (4)"));
    fireEvent.click(screen.getByRole("button", { name: `Inspect recovered draft: ${records.cloud}` }));
    expect(useInvestigationNavigation.getState().selection).toBeNull();
  });
});
