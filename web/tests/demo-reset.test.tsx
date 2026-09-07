import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { SettingsDrawer } from "../src/features/settings/SettingsDrawer";
import { resetDemoWorkspace } from "../src/features/settings/DemoReset";
import { DEFAULT_WORKSPACE_PREFERENCES, useAppStore } from "../src/state/store";
import { useChatStore, type AssistantMessage } from "../src/state/chat";
import { useSettingsStore } from "../src/state/settings";
import { ANSWER_PREFIX, createResearchPin, createResearchStore, useResearchStore } from "../src/features/research/store";
import type { SavedAnswer } from "../src/features/research/answerSnapshot";
import { useHeadlineBookmarks } from "../src/features/activity/bookmarks";
import type { NewsItem } from "../src/features/activity/models";
import { useSavedEvents } from "../src/features/calendar/savedEvents";
import { useDocumentFindStore, useDocumentStore } from "../src/features/documents/state";
import { DEFAULT_FINANCIAL_VIEW, useFinancialView } from "../src/features/financials/state";
import { useGridSelection } from "../src/features/grid/state";
import { disclosureScopeKey, emptyDisclosureNavigation, useDisclosureNavigation } from "../src/features/company-disclosures/state";
import { usePreferencePersistence } from "../src/lib/preferenceStorage";

beforeEach(() => {
  usePreferencePersistence.getState().retry();
  localStorage.clear(); useResearchStore.getState().hydrate(); useHeadlineBookmarks.getState().hydrate();
  // Clearing test storage resembles an external note deletion. Resolve that
  // test-only conflict so one case's protected notes cannot affect the next.
  for (const ticker of Object.keys(useResearchStore.getState().noteConflicts)) useResearchStore.getState().resolveNoteConflict(ticker, "use-saved");
  useAppStore.setState({ watchlist: ["F"], ticker: "F", theme: "light" });
  useChatStore.getState().reset();
  useChatStore.setState({ streaming: false, messages: [], questionsAsked: 7 });
  useSettingsStore.getState().clearKey();
  useDocumentFindStore.setState({ searches: {} });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); useSettingsStore.getState().clearKey(); });

function savedAnswer(isSynthetic: boolean): SavedAnswer {
  return { id: `answer-${crypto.randomUUID()}`, answerId: crypto.randomUUID(), queryId: null, ticker: "AAPL", requestTicker: "AAPL", tickers: ["AAPL"],
    savedAt: "2026-09-07T12:00:00Z", question: "Revenue?", text: "Revenue is ten dollars [F1].", trustLine: "Verified answer", route: "numeric", isSynthetic,
    sourceScope: null, limitations: [], report: null, reportPresentation: null,
    references: [{ citation: { n: "F1", ticker: "AAPL", value: 10, unit: "USD" } }] };
}

it("offers demo reset only when the workspace runtime identifies synthetic mode", () => {
  render(<SettingsDrawer open onClose={() => {}} />);
  expect(screen.queryByRole("button", { name: "Reset demo data" })).not.toBeInTheDocument();
});
it("shows the affected data before confirmation and cancel keeps the watchlist", () => {
  render(<SettingsDrawer open isDemo onClose={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Reset demo data" }));
  expect(screen.getByText(/Personal notes, live saved research/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Cancel reset" }));
  expect(useAppStore.getState().watchlist).toEqual(["F"]);
});
it("restores the reviewed defaults while preserving credentials and question allowance", () => {
  useSettingsStore.getState().setKey("sk-test-placeholder-not-a-real-key");
  render(<SettingsDrawer open isDemo onClose={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Reset demo data" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm demo reset" }));
  expect([useAppStore.getState().watchlist, useChatStore.getState().questionsAsked, useSettingsStore.getState().apiKey]).toEqual([DEFAULT_WORKSPACE_PREFERENCES.watchlist, 7, "sk-test-placeholder-not-a-real-key"]);
});
it("reviews statement and Grid controls before clearing those presentation choices", () => {
  useFinancialView.setState({ kind: "balance", periodKind: "annual", scale: "raw" });
  useGridSelection.setState({ selected: ["F"] });
  render(<SettingsDrawer open isDemo onClose={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Reset demo data" }));
  expect(screen.getByText("Financial statement display controls and Grid company choices.")).toBeVisible();
  expect(useGridSelection.getState().selected).toEqual(["F"]);
  fireEvent.click(screen.getByRole("button", { name: "Confirm demo reset" }));
  expect(useFinancialView.getState()).toEqual(DEFAULT_FINANCIAL_VIEW);
  expect(useGridSelection.getState().selected).toBeNull();
});
it("clears only synthetic historical disclosure choices after the reviewed reset", () => {
  const liveKey = disclosureScopeKey({ ticker: "AAPL", is_synthetic: false });
  const demoKey = disclosureScopeKey({ ticker: "AAPL", is_synthetic: true });
  useDisclosureNavigation.setState({ views: {
    [liveKey]: { ...emptyDisclosureNavigation, accession: "exact-live-annual" },
    [demoKey]: { ...emptyDisclosureNavigation, accession: "demo-annual" },
  } });
  render(<SettingsDrawer open isDemo onClose={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Reset demo data" }));
  expect(screen.getByText(/historical disclosure selections in synthetic demo filings/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Confirm demo reset" }));
  expect(useDisclosureNavigation.getState().views).toEqual({ [liveKey]: { ...emptyDisclosureNavigation, accession: "exact-live-annual" } });
});
it("removes only synthetic saved sources and keeps personal notes and calendar bookmarks", () => {
  const root = { n: "F1", ticker: "AAPL", value: 10, unit: "USD" };
  const live = createResearchPin(root, () => null, false)!;
  useResearchStore.getState().addPin(live);
  useResearchStore.getState().addPin(createResearchPin(root, () => null, true)!);
  useResearchStore.getState().setNote("AAPL", "Personal thesis");
  useSavedEvents.setState({ ids: ["saved-calendar-event"] });
  resetDemoWorkspace();
  expect([useResearchStore.getState().pins.map((pin) => pin.id), useResearchStore.getState().notes.AAPL, useSavedEvents.getState().ids]).toEqual([[live.id], "Personal thesis", ["saved-calendar-event"]]);
});
it("reviews the synthetic saved-answer count before confirmation and cancel preserves every answer", () => {
  const first = savedAnswer(true), second = savedAnswer(true), live = savedAnswer(false);
  for (const answer of [first, second, live]) useResearchStore.getState().addAnswer(answer);
  render(<SettingsDrawer open isDemo onClose={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Reset demo data" }));
  expect(screen.getByText(/2 synthetic saved answers/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Cancel reset" }));
  expect(useResearchStore.getState().answers.map((answer) => answer.id).sort()).toEqual([first.id, second.id, live.id].sort());
});
it("uses answer tombstones on confirmed reset and preserves live answers and notes after reload", () => {
  const synthetic = savedAnswer(true), live = savedAnswer(false);
  useResearchStore.getState().addAnswer(synthetic); useResearchStore.getState().addAnswer(live);
  useResearchStore.getState().setNote("MSFT", "My personal analysis");
  render(<SettingsDrawer open isDemo onClose={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Reset demo data" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm demo reset" }));
  const restored = createResearchStore().getState();
  expect([restored.answers, restored.notes.MSFT, JSON.parse(localStorage.getItem(ANSWER_PREFIX + synthetic.id)!)]).toEqual([
    [live], "My personal analysis", { version: 1, id: synthetic.id, deleted: true },
  ]);
});
it("keeps saved answers untouched while a response is streaming", () => {
  const synthetic = savedAnswer(true); useResearchStore.getState().addAnswer(synthetic);
  useChatStore.setState({ streaming: true }); const write = vi.spyOn(Storage.prototype, "setItem");
  expect([resetDemoWorkspace(), useResearchStore.getState().answers, write.mock.calls.length]).toEqual([false, [synthetic], 0]);
});
it("reports failed saved-answer removal and retries its tombstone without removing a live answer", () => {
  const synthetic = savedAnswer(true), live = savedAnswer(false);
  useResearchStore.getState().addAnswer(synthetic); useResearchStore.getState().addAnswer(live);
  const original = Storage.prototype.setItem;
  const write = vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key, value) {
    if (key === ANSWER_PREFIX + synthetic.id) throw new Error("Answer write blocked");
    original.call(this, key, value);
  });
  render(<SettingsDrawer open isDemo onClose={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Reset demo data" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm demo reset" }));
  expect(screen.getByRole("status")).toHaveTextContent("Some reset changes could not be saved");
  write.mockRestore(); act(() => useResearchStore.getState().retryPersistence());
  expect(createResearchStore().getState().answers).toEqual([live]);
});
it("keeps live headline bookmarks when clearing synthetic examples", () => {
  const item: NewsItem = { id: "example", ticker: "AAPL", title: "Example headline", publisher: "Example", published_at: "2026-09-07T12:00:00Z", url: "https://example.com/article", source_tier: "press", category: "company", classification_note: "Example", related_tickers: ["AAPL"] };
  useHeadlineBookmarks.getState().toggle(item, true); useHeadlineBookmarks.getState().toggle(item, false);
  resetDemoWorkspace();
  expect(useHeadlineBookmarks.getState().bookmarks.map((bookmark) => bookmark.synthetic)).toEqual([false]);
});
it("clears only synthetic Find history and pending navigation while preserving the selected live source", () => {
  const target = { ticker: "AAPL", accession: "0000320193-25-000079", documentId: 7, item: "1A", offset: 200 };
  useDocumentStore.setState({ target });
  const liveKey = JSON.stringify([false, "AAPL", target.accession, 7, "1A"]);
  const demoKey = JSON.stringify([true, "AAPL", "demo-AAPL-10-K-2025", 3201931, "1A"]);
  useDocumentFindStore.getState().update(liveKey, { text: "live research", query: "live research", navigation: 2, originTarget: target });
  useDocumentFindStore.getState().update(demoKey, { text: "demo search", query: "demo search", navigation: 1 });
  const live = useDocumentFindStore.getState().searches[liveKey];
  resetDemoWorkspace();
  expect([useDocumentFindStore.getState().searches, useDocumentStore.getState().target]).toEqual([{ [liveKey]: live }, target]);
});
it("preserves a conversation containing an unfinished or live answer", () => {
  const incomplete = { id: "pending-answer", role: "assistant", result: null } as AssistantMessage;
  useChatStore.setState({ messages: [incomplete] });
  resetDemoWorkspace();
  expect(useChatStore.getState().messages).toEqual([incomplete]);
});
it("preserves a question waiting for credentials through a runtime mode change", () => {
  useChatStore.getState().holdQuestion("My pending research question", "API key required", "api_key_required");
  resetDemoWorkspace();
  expect(useChatStore.getState().heldQuestion).toBe("My pending research question");
});
it("does not recreate a synthetic bookmark deleted by another tab during reset", () => {
  const item: NewsItem = { id: "one", ticker: "AAPL", title: "One", publisher: "Example", published_at: "2026-09-07T12:00:00Z", url: null,
    source_tier: "press", category: "company", classification_note: "Synthetic", related_tickers: ["AAPL"] };
  useHeadlineBookmarks.getState().toggle(item, true);
  useHeadlineBookmarks.getState().toggle({ ...item, id: "two", title: "Two" }, true);
  const [first, second] = useHeadlineBookmarks.getState().bookmarks;
  const original = Storage.prototype.setItem;
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key, value) {
    original.call(this, key, value);
    if (key === `fa-headline-bookmark-v1:${first.id}` && JSON.parse(value).deleted === true) original.call(this, `fa-headline-bookmark-v1:${second.id}`, JSON.stringify({ deleted: true }));
  });
  resetDemoWorkspace();
  expect(useHeadlineBookmarks.getState().bookmarks).toEqual([]);
});
it("blocks reset while an answer is streaming", () => {
  useChatStore.setState({ streaming: true });
  resetDemoWorkspace();
  expect(useAppStore.getState().watchlist).toEqual(["F"]);
});
it("reports blocked preference storage instead of claiming the reset was saved", () => {
  const saved = localStorage.getItem("fa-web-v1");
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Storage denied"); });
  expect(resetDemoWorkspace()).toBe(false);
  expect(useAppStore.getState().watchlist).toEqual(DEFAULT_WORKSPACE_PREFERENCES.watchlist);
  expect(localStorage.getItem("fa-web-v1")).toBe(saved);
});
it("confirms the reset only after preference retry succeeds and keeps personal research and credentials", () => {
  useSettingsStore.getState().setKey("sk-test-placeholder-not-a-real-key");
  useSettingsStore.setState({ webEnabled: true, webTiers: "official" });
  useResearchStore.getState().setNote("MSFT", "Keep my personal research");
  const live = savedAnswer(false); useResearchStore.getState().addAnswer(live);
  const storedWorkspace = localStorage.getItem("fa-web-v1"), storedSettings = localStorage.getItem("fa-settings-v1");
  const write = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Storage denied"); });
  render(<SettingsDrawer open isDemo onClose={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Reset demo data" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm demo reset" }));
  expect(screen.getByRole("status")).toHaveTextContent("Some reset changes could not be saved");
  expect([localStorage.getItem("fa-web-v1"), localStorage.getItem("fa-settings-v1")]).toEqual([storedWorkspace, storedSettings]);
  expect([useAppStore.getState().watchlist, useSettingsStore.getState().webEnabled]).toEqual([DEFAULT_WORKSPACE_PREFERENCES.watchlist, null]);
  fireEvent.click(screen.getByRole("button", { name: "Retry saving preferences" }));
  expect(screen.getByRole("status")).toHaveTextContent("Some reset changes could not be saved");
  write.mockRestore();
  fireEvent.click(screen.getByRole("button", { name: "Retry saving preferences" }));
  expect([usePreferencePersistence.getState().warnings, useResearchStore.getState().storageError, useHeadlineBookmarks.getState().error]).toEqual([{}, null, null]);
  expect(screen.getByRole("status")).toHaveTextContent("Demo workspace reset.");
  expect([JSON.parse(localStorage.getItem("fa-web-v1")!).state.watchlist, JSON.parse(localStorage.getItem("fa-settings-v1")!).state]).toEqual([DEFAULT_WORKSPACE_PREFERENCES.watchlist, { webEnabled: null, webTiers: "all" }]);
  expect([createResearchStore().getState().notes.MSFT, createResearchStore().getState().answers, useSettingsStore.getState().apiKey]).toEqual(["Keep my personal research", [live], "sk-test-placeholder-not-a-real-key"]);
  expect(localStorage.getItem("fa-settings-v1")).not.toContain("sk-test");
});
it("saves the confirmed reset after initially unreadable preferences become accessible", async () => {
  useAppStore.setState({ ...DEFAULT_WORKSPACE_PREFERENCES });
  useSettingsStore.setState({ webEnabled: null, webTiers: "all" });
  const workspace = JSON.stringify({ state: { ...DEFAULT_WORKSPACE_PREFERENCES, theme: "light", watchlist: ["META"] }, version: 0 });
  const settings = JSON.stringify({ state: { webEnabled: true, webTiers: "official" }, version: 0 });
  localStorage.setItem("fa-web-v1", workspace); localStorage.setItem("fa-settings-v1", settings);
  const getItem = Storage.prototype.getItem;
  const read = vi.spyOn(Storage.prototype, "getItem").mockImplementation(function (this: Storage, key) {
    if (key === "fa-web-v1" || key === "fa-settings-v1") throw new Error("Read access denied");
    return getItem.call(this, key);
  });
  await useAppStore.persist.rehydrate(); await useSettingsStore.persist.rehydrate();
  render(<SettingsDrawer open isDemo onClose={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Reset demo data" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm demo reset" }));
  expect(screen.getByRole("status")).toHaveTextContent("Some reset changes could not be saved");
  expect([getItem.call(localStorage, "fa-web-v1"), getItem.call(localStorage, "fa-settings-v1")]).toEqual([workspace, settings]);
  read.mockRestore();
  fireEvent.click(screen.getByRole("button", { name: "Retry saving preferences" }));
  expect(screen.getByRole("status")).toHaveTextContent("Demo workspace reset.");
  await act(async () => { await useAppStore.persist.rehydrate(); await useSettingsStore.persist.rehydrate(); });
  expect([useAppStore.getState().theme, useAppStore.getState().watchlist, useSettingsStore.getState().webEnabled, useSettingsStore.getState().webTiers]).toEqual(["dark", DEFAULT_WORKSPACE_PREFERENCES.watchlist, null, "all"]);
});
