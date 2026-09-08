import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
// @ts-expect-error Node WebCrypto is test-only; the production build has no Node typings.
import { webcrypto } from "node:crypto";
import type { EconomicSourceSaveIntent } from "../src/features/research/economicSourceSaveIntent";
import { EconomicAttachAction } from "../src/features/research/EconomicAttachAction";
import { CalendarResearchAction } from "../src/features/research/CalendarResearchAction";
import { createCalendarPreparation } from "../src/features/research/calendarPreparation";
import { snapshotCalendarEvent } from "../src/features/research/calendarSnapshot";
import { createInvestigationStore, INVESTIGATION_DRAFT_PREFIX } from "../src/features/research/investigationStore";
import { useInvestigationNavigation } from "../src/features/research/investigationNavigation";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import type { EconomicReleasesOut } from "../src/features/economic-releases/models";
import type { CalendarOut, EconomicEvent } from "../src/features/calendar/models";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";

let store: ReturnType<typeof createInvestigationStore>;
const saveOriginals = vi.hoisted(() => vi.fn());
const readOriginal = vi.hoisted(() => vi.fn());
vi.mock("../src/features/research/economicSourceAssets", () => ({ saveEconomicSourceAssets: saveOriginals, readEconomicSourceAsset: readOriginal }));
vi.mock("../src/features/research/investigationStore", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/investigationStore")>();
  return { ...original, useInvestigationStore: Object.assign(() => store(), { getState: () => store.getState() }) };
});
const journal = vi.hoisted(() => ({ values: new Map<string, EconomicSourceSaveIntent>(), save: vi.fn(), complete: vi.fn() }));
vi.mock("../src/features/research/economicSourceSaveJournal", () => ({
  saveEconomicSourceSaveIntent: async (intent: EconomicSourceSaveIntent) => { journal.save(intent); journal.values.set(intent.id, structuredClone(intent)); },
  readEconomicSourceSaveIntent: async (id: string) => structuredClone(journal.values.get(id) ?? null),
  completeEconomicSourceSaveIntent: async () => journal.complete(),
}));
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const firstClick = "2026-09-08T12:00:00.000Z";
const ask = vi.fn();
const originalAsk = useChatStore.getState().ask;
type ActionKind = "attachment" | "calendar";
function deferred() {
  let resolve!: () => void, reject!: (error: Error) => void;
  const promise = new Promise<void>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
function source() { return clone(golden.snapshots.find((item) => item.name === "generated-fomc")!.retained) as unknown as EconomicSnapshot; }
function response(snapshot: EconomicSnapshot): EconomicReleasesOut { return { ...snapshot.provenance, releases: [snapshot.release] }; }
function preparation() {
  const event: EconomicEvent = { id: "independent-fomc-schedule", date: "2026-07-29", time: "14:00", title: "FOMC decision", agency: "Federal Reserve", importance: "high", previous: null,
    description: "Generated scheduled event for save-boundary acceptance.", topic: "rates", exposed_tickers: [], source_url: "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm" };
  const data: CalendarOut = { earnings: [], economic: [event], source: "Independent synthetic calendar", availability: "healthy", is_synthetic: true, message: "Generated event", as_of: "2026-07-01", timezone: "America/New_York" };
  return createCalendarPreparation(snapshotCalendarEvent("economic", event, data)!, "Does this policy change my private research conclusion?");
}
function draft() { return store.getState().createInvestigation("MSFT", { title: "Private rates question", question: "PRIVATE_QUESTION_DO_NOT_SEND", calendarPreparations: [preparation()] })!; }
function component(kind: ActionKind, snapshot: EconomicSnapshot) {
  return kind === "attachment" ? <EconomicAttachAction release={snapshot.release} data={response(snapshot)} />
    : <CalendarResearchAction source={{ kind: "economic", release: snapshot.release, data: response(snapshot) }} />;
}
function choose(kind: ActionKind, id: string) {
  fireEvent.click(screen.getByText(kind === "attachment" ? "Attach this release to an investigation" : "Associate this publication with a preparation"));
  fireEvent.change(screen.getByRole("combobox", { name: kind === "attachment" ? "Target investigation" : "Preparation investigation" }), { target: { value: store.getState().drafts[id].investigationId } });
  fireEvent.change(screen.getByRole("combobox", { name: kind === "attachment" ? "Target working draft" : "Preparation working draft" }), { target: { value: `draft:${id}` } });
  if (kind === "calendar") {
    fireEvent.change(screen.getByRole("combobox", { name: "Calendar preparation" }), { target: { value: store.getState().drafts[id].content.calendarPreparations![0].id } });
    fireEvent.change(screen.getByRole("textbox", { name: "My publication association explanation" }), { target: { value: "PRIVATE_ASSOCIATION_DO_NOT_SEND" } });
  }
}
function button(kind: ActionKind) { return screen.getByRole("button", { name: kind === "attachment" ? "Attach research and save originals" : "Associate publication and save originals" }); }
function retained(kind: ActionKind, id: string): EconomicSnapshot | undefined {
  const original = store.getState().drafts[id];
  const result = Object.values(store.getState().drafts).find((item) => item.id !== id && item.investigationId === original.investigationId && (kind === "attachment" ? item.content.attachments.length : item.content.calendarPreparations?.some((entry) => entry.publications.length)));
  const content = (result ?? original).content;
  const snapshot = kind === "attachment" ? content.attachments[0]?.snapshot : content.calendarPreparations?.[0].publications[0]?.snapshot;
  return snapshot?.kind === "economic" ? snapshot.economic : undefined;
}
function records() { return JSON.stringify({ drafts: store.getState().drafts, versions: store.getState().versions }); }
async function started(count = 1) { await waitFor(() => expect(saveOriginals).toHaveBeenCalledTimes(count)); }
async function finish(work: () => void, count = 1) {
  await started(count); readOriginal.mockResolvedValue({ verified: true });
  await act(async () => { work(); await new Promise((resolve) => setTimeout(resolve, 35)); });
}

beforeEach(() => {
  localStorage.clear(); vi.clearAllMocks(); journal.values.clear(); journal.complete.mockResolvedValue(undefined); vi.stubGlobal("crypto", webcrypto); readOriginal.mockResolvedValue(null); vi.useFakeTimers({ toFake: ["Date"] }); vi.setSystemTime(firstClick);
  store = createInvestigationStore(); useInvestigationNavigation.getState().select(null);
  useAppStore.setState({ ticker: "MSFT", watchlist: ["MSFT", "AAPL"] });
  useChatStore.getState().reset(); useChatStore.setState({ ask });
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("Unexpected HTTP request from a source-save action"); }));
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); vi.unstubAllGlobals(); useChatStore.setState({ ask: originalAsk }); });

for (const kind of ["attachment", "calendar"] as const) describe(`${kind} original-source save boundary`, () => {

  it.each(["completion acknowledgement", "original after metadata"])("shows the one retained result when %s fails and prevents another attachment", async (failure) => {
    const id = draft(), snapshot = source(), pending = deferred(); saveOriginals.mockReturnValue(pending.promise);
    render(component(kind, snapshot)); choose(kind, id); const original = JSON.stringify(store.getState().drafts[id]); fireEvent.click(button(kind)); await started();
    if (failure === "completion acknowledgement") journal.complete.mockRejectedValueOnce(new Error("Lost acknowledgement"));
    else {
      const write = Storage.prototype.setItem;
      vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key: string, value: string) {
        write.call(this, key, value);
        if (key.startsWith(INVESTIGATION_DRAFT_PREFIX + "draft-source-save-")) readOriginal.mockRejectedValue(new Error("Original disappeared after metadata"));
      });
    }
    await finish(pending.resolve);
    expect([Object.keys(store.getState().drafts).length, journal.values.size, JSON.stringify(store.getState().drafts[id]), retained(kind, id)?.release])
      .toEqual([2, 1, original, snapshot.release]);
    expect(button(kind)).toBeDisabled();
    expect(screen.getByRole("button", { name: kind === "attachment" ? "Open attached investigation" : "Open prepared investigation" })).toBeEnabled();
    fireEvent.click(button(kind)); expect(journal.values.size).toBe(1);
    expect(screen.getByRole("status").textContent).toMatch(/not confirmed|could not be confirmed/);
  });

  it("offers useful readings without source I/O after the journal itself rejects storage", async () => {
    const id = draft(), snapshot = source(); journal.save.mockImplementationOnce(() => { throw new Error("Journal quota failure"); });
    render(component(kind, snapshot)); choose(kind, id); fireEvent.click(button(kind));
    await screen.findByRole("button", { name: "Keep readings without originals" });
    expect([saveOriginals.mock.calls.length, readOriginal.mock.calls.length, journal.values.size]).toEqual([0, 0, 0]);
    fireEvent.click(screen.getByRole("button", { name: "Keep readings without originals" }));
    await waitFor(() => expect(retained(kind, id)).toBeDefined());
    expect([Object.keys(store.getState().drafts).length, journal.values.size, saveOriginals.mock.calls.length, readOriginal.mock.calls.length]).toEqual([2, 0, 0, 0]);
    expect(screen.getByRole("status").textContent).toContain("No durable source-save recovery attempt was confirmed");
  });

  it("waits for both FOMC originals, suppresses double clicks, and sends only public captures", async () => {
    const id = draft(), snapshot = source(), pending = deferred(); saveOriginals.mockReturnValue(pending.promise);
    render(component(kind, snapshot)); choose(kind, id); const before = records();
    expect([saveOriginals.mock.calls.length, readOriginal.mock.calls.length, ask.mock.calls.length]).toEqual([0, 0, 0]);
    fireEvent.click(button(kind)); fireEvent.click(button(kind));
    await started(); expect(journal.save).toHaveBeenCalledTimes(1);
    expect([records(), saveOriginals.mock.calls, useInvestigationNavigation.getState().selection]).toEqual([before, [[snapshot.release.original_sources!.captures]], null]);
    await finish(pending.resolve);
    expect([retained(kind, id)?.release, retained(kind, id)?.provenance, store.getState().persistence[id], ask.mock.calls.length, vi.mocked(fetch).mock.calls.length])
      .toEqual([snapshot.release, snapshot.provenance, "saved", 0, 0]);
  });

  it("keeps the failed record unchanged and retries the original snapshot and source IDs", async () => {
    const id = draft(), snapshot = source(), first = deferred(), second = deferred(); saveOriginals.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    render(component(kind, snapshot)); choose(kind, id); const before = records(); fireEvent.click(button(kind));
    await finish(() => first.reject(new Error("Source storage quota exceeded"))); readOriginal.mockResolvedValue(null);
    expect([records(), screen.getByRole("status").textContent]).toEqual([before, expect.stringContaining("Your research has not been attached")]);
    vi.setSystemTime("2026-09-08T12:05:00Z"); fireEvent.click(screen.getByRole("button", { name: "Retry saving originals" }));
    await finish(second.resolve, 2);
    expect([retained(kind, id)?.savedAt, retained(kind, id)?.release, saveOriginals.mock.calls])
      .toEqual([firstClick, snapshot.release, [[snapshot.release.original_sources!.captures], [snapshot.release.original_sources!.captures]]]);
  });

  it("keeps readings only after an explicit choice and leaves source availability incomplete", async () => {
    const id = draft(), snapshot = source(), first = deferred(); saveOriginals.mockReturnValue(first.promise);
    render(component(kind, snapshot)); choose(kind, id); fireEvent.click(button(kind)); await finish(() => first.reject(new Error("Original unavailable")));
    fireEvent.click(screen.getByRole("button", { name: "Keep readings without originals" }));
    await waitFor(() => expect(retained(kind, id)).toBeDefined());
    expect([retained(kind, id)?.release, saveOriginals.mock.calls.length, screen.getByRole("status").textContent])
      .toEqual([snapshot.release, 1, expect.stringContaining("does not confirm original files")]);
  });

  it.each(["content", "history", "missing stored draft"])("refuses the attachment when %s changes in another editor during source copying", async (change) => {
    const external = store, id = draft(), snapshot = source(), pending = deferred();
    // The action has no subscription to this separate editor's updates. It must
    // re-read storage after copying, not rely only on a React render or title.
    store = createInvestigationStore(); saveOriginals.mockReturnValue(pending.promise);
    render(component(kind, snapshot)); choose(kind, id); fireEvent.click(button(kind)); await started();
    if (change === "content") external.getState().updateDraft(id, { question: "Later private question" });
    if (change === "history") external.getState().saveUpdate(id);
    if (change === "missing stored draft") localStorage.removeItem(INVESTIGATION_DRAFT_PREFIX + id);
    await finish(pending.resolve);
    expect([retained(kind, id), Object.keys(store.getState().drafts).length, useInvestigationNavigation.getState().selection, screen.getByRole("status").textContent])
      .toEqual([undefined, 1, null, expect.stringContaining("source or destination changed")]);
  });

  it("requires review before the readings-only fallback when unseen sibling history changed during a failed copy", async () => {
    const external = store, id = draft();
    const firstVersion = external.getState().saveUpdate(id).versionId!;
    const sibling = external.getState().reviseVersion(firstVersion)!;
    store = createInvestigationStore();
    const snapshot = source(), pending = deferred(); saveOriginals.mockReturnValue(pending.promise);
    render(component(kind, snapshot)); choose(kind, id); const beforeDrafts = Object.keys(store.getState().drafts).length;
    fireEvent.click(button(kind)); await started();
    // The exact target draft stays unchanged. A separately edited branch gains
    // a new saved head while the file operation fails in this other editor.
    expect(external.getState().updateDraft(sibling, { workingView: "A newer independent conclusion" })).toBe(true);
    external.getState().saveUpdate(sibling);
    await finish(() => pending.reject(new Error("Source copy failed")));
    fireEvent.click(screen.getByRole("button", { name: "Keep readings without originals" }));
    const addedCount = Object.values(store.getState().drafts).reduce((count, entry) => count + (kind === "attachment" ? entry.content.attachments.length
      : entry.content.calendarPreparations?.reduce((sum, item) => sum + item.publications.length, 0) ?? 0), 0);
    expect([addedCount, Object.keys(store.getState().drafts).length, useInvestigationNavigation.getState().selection])
      .toEqual([0, beforeDrafts, null]);
  });

  it("refuses a replaced displayed source while preserving copied assets without creating a draft", async () => {
    const id = draft(), snapshot = source(), pending = deferred(); saveOriginals.mockReturnValue(pending.promise);
    const rendered = render(component(kind, snapshot)); choose(kind, id); const before = records(); fireEvent.click(button(kind));
    await started(); const next = clone(snapshot); next.release.is_latest_release = false;
    rendered.rerender(component(kind, next)); await finish(pending.resolve);
    expect([records(), retained(kind, id), screen.getByRole("status").textContent]).toEqual([before, undefined, expect.stringContaining("source or destination changed")]);
  });

  it("does not commit after its source picker unmounts", async () => {
    const id = draft(), snapshot = source(), pending = deferred(); saveOriginals.mockReturnValue(pending.promise);
    const rendered = render(component(kind, snapshot)); choose(kind, id); const before = records(); fireEvent.click(button(kind));
    await started(); rendered.unmount(); await finish(pending.resolve);
    expect([records(), useInvestigationNavigation.getState().selection]).toEqual([before, null]);
  });

  it("does not claim a confirmed research save when files succeeded but metadata storage fails", async () => {
    const id = draft(), snapshot = source(), pending = deferred(); saveOriginals.mockReturnValue(pending.promise);
    render(component(kind, snapshot)); choose(kind, id); fireEvent.click(button(kind));
    await started(); vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("Full", "QuotaExceededError"); });
    await finish(pending.resolve);
    expect([retained(kind, id)?.release, store.getState().persistence[id], screen.getByRole("status").textContent])
      .toEqual([undefined, "saved", expect.stringContaining("did not confirm this draft save")]);
    expect([...journal.values.values()][0].candidate.content).toEqual(expect.objectContaining({ question: "PRIVATE_QUESTION_DO_NOT_SEND" }));
  });
});

it("keeps a new investigation's private question after a file failure without creating an orphan", async () => {
  const snapshot = source(), pending = deferred(); saveOriginals.mockReturnValue(pending.promise);
  render(component("attachment", snapshot)); fireEvent.click(screen.getByText("Attach this release to an investigation"));
  fireEvent.change(screen.getByRole("combobox", { name: "Target investigation" }), { target: { value: "new" } });
  fireEvent.change(screen.getByRole("textbox", { name: "New investigation title" }), { target: { value: "My unsaved question" } });
  fireEvent.change(screen.getByRole("textbox", { name: "New research question" }), { target: { value: "Private expectation remains here" } });
  fireEvent.click(button("attachment")); await finish(() => pending.reject(new Error("Files unavailable")));
  expect([records(), screen.getByRole("textbox", { name: "New investigation title" }), screen.getByRole("textbox", { name: "New research question" })])
    .toEqual([JSON.stringify({ drafts: {}, versions: {} }), expect.objectContaining({ value: "My unsaved question" }), expect.objectContaining({ value: "Private expectation remains here" })]);
});
