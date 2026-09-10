import { useState } from "react";
import { isAssistant, useChatStore } from "../../state/chat";
import { DEFAULT_WORKSPACE_PREFERENCES, saveDefaultWorkspacePreferences, useAppStore } from "../../state/store";
import { saveDefaultWebPreferences, useSettingsStore } from "../../state/settings";
import { useResearchStore } from "../research/store";
import { useHeadlineBookmarks } from "../activity/bookmarks";
import { DEFAULT_CHART_SETTINGS, useChartSettings } from "../charts/state";
import { DEFAULT_CALENDAR_VIEW, useCalendarView } from "../calendar/viewState";
import { useDocumentFindStore } from "../documents/state";
import { DEFAULT_FINANCIAL_VIEW, useFinancialView } from "../financials/state";
import { useGridSelection } from "../grid/state";
import { useDisclosureNavigation } from "../company-disclosures/state";
import { usePreferencePersistence } from "../../lib/preferenceStorage";

function preferencesPending(warnings: Record<string, string>): boolean {
  return Boolean(warnings["fa-web-v1"] || warnings["fa-settings-v1"]);
}

function resetPersistencePending(): boolean {
  return preferencesPending(usePreferencePersistence.getState().warnings)
    || Boolean(useResearchStore.getState().storageError || useHeadlineBookmarks.getState().error);
}

function protectedConversation(state: ReturnType<typeof useChatStore.getState>): boolean {
  return Boolean(state.heldQuestion || state.heldOptions || state.setupNotice || state.setupCode
    || state.messages.some((message) => isAssistant(message) && message.result?.is_synthetic !== true));
}

/** A reset touches only the reviewed presentation state and synthetic snapshots. */
export function resetDemoWorkspace(): boolean {
  if (useChatStore.getState().streaming) return false;
  try {
    useResearchStore.getState().hydrate();
    useHeadlineBookmarks.getState().hydrate();
    for (const pin of useResearchStore.getState().pins.filter((pin) => pin.bundle.is_synthetic)) useResearchStore.getState().removePin(pin.id);
    for (const answer of useResearchStore.getState().answers.filter((answer) => answer.isSynthetic)) useResearchStore.getState().removeAnswer(answer.id);
    for (const bookmark of useHeadlineBookmarks.getState().bookmarks.filter((bookmark) => bookmark.synthetic)) useHeadlineBookmarks.getState().remove(bookmark.id);
    // A live or incomplete answer can survive a runtime-mode change in this tab.
    // Preserve it; demo reset must not silently discard that conversation.
    if (!protectedConversation(useChatStore.getState())) useChatStore.getState().newConversation();
    useAppStore.setState({ ...DEFAULT_WORKSPACE_PREFERENCES, watchlist: [...DEFAULT_WORKSPACE_PREFERENCES.watchlist], workTab: "ask", evidenceOpen: true, evidenceExpanded: false });
    useSettingsStore.setState({ webEnabled: null, webTiers: "all" });
    saveDefaultWorkspacePreferences();
    saveDefaultWebPreferences();
    useChartSettings.setState(structuredClone(DEFAULT_CHART_SETTINGS));
    useCalendarView.setState({ ...DEFAULT_CALENDAR_VIEW });
    useDocumentFindStore.getState().clearSynthetic();
    useDisclosureNavigation.getState().clearSynthetic();
    useFinancialView.setState({ ...DEFAULT_FINANCIAL_VIEW });
    useGridSelection.setState({ selected: null });
    // Preference writes now stay usable in memory when storage fails. Confirm
    // their explicit status, including pending research removals, before
    // reporting that the reviewed reset has been saved.
    return !resetPersistencePending();
  } catch {
    // Unexpected failures may leave only part of the reset applied.
    return false;
  }
}

export function DemoReset() {
  const [review, setReview] = useState(false);
  const [done, setDone] = useState(false);
  const [saveFailed, setSaveFailed] = useState(false);
  const streaming = useChatStore((state) => state.streaming);
  const pins = useResearchStore((state) => state.pins.filter((pin) => pin.bundle.is_synthetic).length);
  const answers = useResearchStore((state) => state.answers.filter((answer) => answer.isSynthetic).length);
  const bookmarks = useHeadlineBookmarks((state) => state.bookmarks.filter((bookmark) => bookmark.synthetic).length);
  const researchError = useResearchStore((state) => state.storageError);
  const bookmarkError = useHeadlineBookmarks((state) => state.error);
  const preferenceError = usePreferencePersistence((state) => preferencesPending(state.warnings));
  const mixedConversation = useChatStore(protectedConversation);
  return <section aria-label="Reset demo workspace">
    <h3>Demo workspace</h3>
    {review ? <>
      <p>Reset the following in this browser:</p>
      <ul><li>The five default watched companies, appearance and chart/calendar controls.</li><li>Financial statement display controls and Grid company choices.</li><li>{pins} synthetic evidence pins, {answers} synthetic saved answers and {bookmarks} synthetic headline bookmarks.</li><li>Saved Find searches and historical disclosure selections in synthetic demo filings.</li><li>{mixedConversation ? "Keep the current conversation and any pending question." : "Clear the current demo conversation."}</li></ul>
      <p className="hint">Personal notes, live saved research, alert rules, saved calendar events and your API key are kept. Appearance and watchlist preferences are shared by this browser's workspace modes. Your question allowance is unchanged.</p>
      <button type="button" disabled={streaming} onClick={() => {
        const saved = resetDemoWorkspace();
        // Known persistence warnings are reactive: a successful explicit retry
        // can clear them. Retain an unexpected partial-reset failure instead.
        setSaveFailed(!saved && !resetPersistencePending()); setReview(false); setDone(true);
      }}>Confirm demo reset</button>{" "}<button type="button" onClick={() => setReview(false)}>Cancel reset</button>
    </> : <button type="button" disabled={streaming} onClick={() => { setReview(true); setDone(false); }}>Reset demo data</button>}
    {streaming && <p className="hint">Wait for the current answer before resetting.</p>}
    {done && <p role="status">{saveFailed || preferenceError || researchError || bookmarkError ? "Some reset changes could not be saved. Keep this tab open; storage messages in Settings, Notes & pins or Company activity offer a save retry." : "Demo workspace reset. Your personal notes and live research are kept."}</p>}
  </section>;
}
