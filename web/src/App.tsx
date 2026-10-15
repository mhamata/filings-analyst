// The three-pane workspace shell: command bar, navigator, workbench (the
// conversation over the composer) and the evidence pane (company console or
// the cited passage). Hotkeys, the settings drawer and the help overlay mount
// here; conversation state lives in state/chat.ts, settings in state/settings.ts.
import { useEffect, useRef } from "react";

import { useRuntime } from "./api/queries";
import { Composer } from "./features/chat/Composer";
import { MessageList } from "./features/chat/MessageList";
import { printConversation } from "./features/chat/print";
import { CalendarTab } from "./features/calendar/CalendarTab";
import { CalendarPreview } from "./features/calendar/CalendarPreview";
import { AlertPreview } from "./features/alerts/AlertsPane";
import { useAlertMonitoring } from "./features/alerts/monitor";
import { ChangesTab } from "./features/changes/ChangesTab";
import { ChartsTab } from "./features/charts/ChartsTab";
import { ReaderSurface } from "./features/documents/ReaderSurface";
import { SearchTab } from "./features/documents/SearchTab";
import { FinancialsTab } from "./features/financials/FinancialsTab";
import { GridTab } from "./features/grid/GridTab";
import { openStandaloneEvidence } from "./features/evidence/open";
import { Console } from "./features/console/Console";
import { IngestControl } from "./features/console/IngestControl";
import { Navigator } from "./features/console/Navigator";
import { EvidencePane } from "./features/evidence/EvidencePane";
import { ReportTab } from "./features/report-tab/ReportTab";
import { ResearchPane } from "./features/research/ResearchPane";
import { HelpOverlay } from "./features/settings/HelpOverlay";
import { SettingsDrawer } from "./features/settings/SettingsDrawer";
import { SymbolSearch } from "./features/symbols/SymbolSearch";
import { bindHotkeys } from "./lib/hotkeys";
import { hideEvidencePane, toggleEvidencePane } from "./lib/panes";
import { navigateTablist } from "./lib/tabs";
import { isAssistant, useChatStore, type EvidenceTab, type MobilePane } from "./state/chat";
import { keyChipLabel, useSettingsStore } from "./state/settings";
import { useAppStore, type WorkTab } from "./state/store";
import { useAppearance } from "./theme/useAppearance";
import { OfflineBanner } from "./features/desktop/OfflineBanner";

const MOBILE_PANES: { pane: MobilePane; label: string }[] = [
  { pane: "nav", label: "Navigator" },
  { pane: "work", label: "Workbench" },
  { pane: "evid", label: "Evidence" },
];

const EVIDENCE_TABS: { tab: EvidenceTab; label: string }[] = [
  { tab: "company", label: "Company" },
  { tab: "evidence", label: "Evidence" },
  { tab: "research", label: "Notes & pins" },
  { tab: "document", label: "Reader" },
];
const etabId = (tab: EvidenceTab): string => `etab-${tab}`;
const etabPanelId = (tab: EvidenceTab): string => `etab-panel-${tab}`;
const wtabId = (tab: WorkTab): string => `wtab-${tab}`;
const wtabPanelId = (tab: WorkTab): string => `wtab-panel-${tab}`;
const WORK_TABS: { tab: WorkTab; label: string }[] = [
  { tab: "ask", label: "Ask" }, { tab: "search", label: "Search" },
  { tab: "document", label: "Document" }, { tab: "report", label: "Report" },
  { tab: "financials", label: "Financials" }, { tab: "calendar", label: "Calendar" },
  { tab: "changes", label: "Changes" },
  { tab: "chart", label: "Chart" },
  { tab: "grid", label: "Grid" },
];

export default function App() {
  const { ticker, theme, density, evidenceOpen, evidenceExpanded, setEvidenceExpanded, settingsOpen, helpOpen, workTab, toggleTheme, toggleDensity, toggleSettings, setSettingsOpen, setHelpOpen, setWorkTab } = useAppStore();
  const runtime = useRuntime();
  useAlertMonitoring(runtime.data?.is_synthetic);
  const mobile = useChatStore((state) => state.mobile);
  const setMobile = useChatStore((state) => state.setMobile);
  const etab = useChatStore((state) => state.etab);
  const setEtab = useChatStore((state) => state.setEtab);
  const evidence = useChatStore((state) => state.evidence);
  const newConversation = useChatStore((state) => state.newConversation);
  const canPrint = useChatStore((state) => !state.streaming && state.messages.some((message) => isAssistant(message) && Boolean(message.result)));
  const questionsAsked = useChatStore((state) => state.questionsAsked);
  const questionLimit = useChatStore((state) => state.questionLimit);
  const configure = useChatStore((state) => state.configure);
  const keyChip = useSettingsStore(keyChipLabel);
  const setWebDefault = useSettingsStore((state) => state.setWebDefault);
  // Moving an exact filing into the side pane restores the user's preceding
  // workspace, so a search, report or comparison can stay beside its source.
  const previousWorkbench = useRef<WorkTab>("ask");
  const pendingReaderFocus = useRef(false);
  useEffect(() => { if (workTab !== "document") previousWorkbench.current = workTab; }, [workTab]);
  const moveReader = (placement: "pane" | "workbench") => {
    pendingReaderFocus.current = true;
    if (placement === "pane") {
      setWorkTab(previousWorkbench.current);
      useAppStore.getState().setEvidenceOpen(true);
      setEtab("document");
      setMobile("evid");
    } else {
      setWorkTab("document");
      setMobile("work");
    }
  };
  useEffect(() => {
    if (!pendingReaderFocus.current) return;
    pendingReaderFocus.current = false;
    const panelId = workTab === "document" ? wtabPanelId("document") : etabPanelId("document");
    document.getElementById(panelId)?.querySelector<HTMLButtonElement>(".reader-placement button")?.focus({ preventScroll: true });
  }, [workTab, etab, mobile]);

  // Appearance follows OS changes only while the user selects Follow system.
  useAppearance(theme, density);

  // The runtime decides the key requirement, the session limit and the web
  // background default; the stores take them once the query resolves.
  const mode = runtime.data;
  const requireUserKey = mode?.require_user_key;
  const limit = mode?.question_limit;
  const webDefault = mode?.web_enrich_default;
  const filingScopeSupported = mode?.filing_scope_supported === true;
  useEffect(() => {
    if (requireUserKey === undefined || limit === undefined || webDefault === undefined) return;
    configure({ requireUserKey, questionLimit: limit, filingScopeSupported });
    setWebDefault(webDefault);
  }, [requireUserKey, limit, webDefault, filingScopeSupported, configure, setWebDefault]);

  // Read the stores at key time so the handler never closes over stale state.
  useEffect(
    () =>
      bindHotkeys({
        toggleEvidence: toggleEvidencePane,
        toggleTheme: () => useAppStore.getState().toggleTheme(),
        toggleDensity: () => useAppStore.getState().toggleDensity(),
        newConversation: () => useChatStore.getState().newConversation(),
        stepEvidence: (delta) => useChatStore.getState().stepEvidence(delta),
        toggleHelp: () => useAppStore.getState().toggleHelp(),
        selectWorkTab: (index) => {
          const selected = WORK_TABS[index];
          if (selected) { useAppStore.getState().setWorkTab(selected.tab); useChatStore.getState().setMobile("work"); }
        },
        escape: () => {
          const app = useAppStore.getState();
          app.setSettingsOpen(false);
          app.setHelpOpen(false);
        },
      }),
    [],
  );

  const modePill = mode
    ? mode.is_synthetic
      ? <span className="pill demo" title={mode.detail}>Demo data · synthetic</span>
      : mode.live_ready
        ? <span className="pill live" title={mode.detail}>Live · XBRL</span>
        : <span className="pill warn" title={mode.detail}>Live · unavailable</span>
    : <span className="pill off">Connecting…</span>;

  return (
    <div className="app app-with-ingest">
      <OfflineBanner />
      <header className="cmdbar">
        <div className="brand" title="Filings Analyst">
          <h1 className="sr-only">Filings Analyst</h1>
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
            <rect x="1" y="8" width="3.2" height="7" rx="1" fill="var(--accent)" />
            <rect x="6.4" y="4" width="3.2" height="11" rx="1" fill="var(--accent)" opacity="0.75" />
            <rect x="11.8" y="1" width="3.2" height="14" rx="1" fill="var(--accent)" opacity="0.5" />
          </svg>
          <span className="brand-wordmark" aria-hidden="true">FILINGS<span className="dot">·</span>ANALYST</span>
        </div>
        <SymbolSearch />
        <div className="cmd-right">
          {/* The v3 terminal (D1) sits beside the classic workspace until it reaches parity. */}
          <a className="open-terminal" href="/terminal" title="Open the v3 terminal workspace">Open terminal</a>
          {modePill}
          <button type="button" className="keychip" title="OpenAI key (bring your own key)" aria-expanded={settingsOpen} onClick={toggleSettings}>{keyChip}</button>
          {/* These duplicate appearance shortcuts yield room to phone search;
              their controls remain available in Settings and through hotkeys. */}
          <button type="button" className="iconbtn header-appearance" title="Toggle theme (T)" aria-label="Toggle theme" onClick={toggleTheme}>◐</button>
          <button type="button" className="iconbtn header-appearance" title="Toggle density (D)" aria-label="Toggle density" onClick={toggleDensity}>▤</button>
          <button type="button" className="iconbtn" title="Show or hide the evidence pane (E)" aria-label="Show or hide the evidence pane" onClick={toggleEvidencePane}>▥</button>
          <button type="button" className="iconbtn" title="Settings" aria-label="Settings" aria-expanded={settingsOpen} onClick={toggleSettings}>⚙</button>
          <button type="button" className="iconbtn" title="Keyboard shortcuts (?)" aria-label="Keyboard shortcuts" aria-expanded={helpOpen} onClick={() => setHelpOpen(true)}>?</button>
        </div>
      </header>

      <IngestControl ticker={ticker} />

      <main className={`panes ${evidenceOpen ? "" : "evidence-closed"} ${evidenceExpanded ? "evidence-expanded" : ""} mobile-${mobile}`}>
        <Navigator calendarPreview={runtime.data ? <CalendarPreview /> : null} alertPreview={runtime.data ? <AlertPreview /> : null} />
        <section className="pane work" aria-label="Workbench">
          {/* A tablist holds tabs only; the actions beside the tabs sit outside it. */}
          <div className="tabs">
            <div className="tablist" role="tablist" aria-label="Workbench" onKeyDown={(event) => navigateTablist(event, (index) => setWorkTab(WORK_TABS[index].tab))}>
              {/* The initial disabled Search placeholder is replaced by source browsing. */}
              {WORK_TABS.map(({ tab, label }) => <button key={tab} type="button" role="tab" id={wtabId(tab)} aria-selected={workTab === tab} aria-controls={wtabPanelId(tab)} tabIndex={workTab === tab ? 0 : -1} className={workTab === tab ? "active" : ""} onClick={() => setWorkTab(tab)}>{label}</button>)}
            </div>
            {workTab === "ask" && <div className="right">
              <button type="button" disabled={!canPrint} title="Print the conversation or save it as a PDF with source references" onClick={printConversation}>Print / PDF</button>
              <button type="button" title="New conversation (Shift+N)" onClick={newConversation}>New conversation</button>
            </div>}
          </div>
          <div className="wtab-panel" role="tabpanel" id={wtabPanelId(workTab)} aria-labelledby={wtabId(workTab)}>
            {workTab === "ask" ? (
              <>
                <MessageList />
                <Composer />
              </>
            ) : workTab === "calendar" ? (
              <CalendarTab />
            ) : workTab === "search" ? (
              <SearchTab />
            ) : workTab === "document" ? (
              <ReaderSurface placement="workbench" onMove={() => moveReader("pane")} />
            ) : workTab === "financials" ? (
              <FinancialsTab onOpenEvidence={(citationId, data) => openStandaloneEvidence({ id: `financials:${data.ticker}:${data.is_synthetic ? "demo" : "live"}`, title: `${data.ticker} financial statements`, ticker: data.ticker, is_synthetic: data.is_synthetic, citations: data.citations }, citationId)} />
            ) : workTab === "changes" ? (
              <ChangesTab />
            ) : workTab === "chart" ? (
              <ChartsTab />
            ) : workTab === "grid" ? (
              <GridTab />
            ) : (
              <ReportTab />
            )}
          </div>
        </section>
        <aside className="pane evid" aria-label="Evidence pane">
          <div className="etabs">
            <div className="tablist" role="tablist" aria-label="Evidence pane" onKeyDown={(event) => navigateTablist(event, (index) => setEtab(EVIDENCE_TABS[index].tab))}>
              {EVIDENCE_TABS.map(({ tab, label }) => (
                <button
                  type="button"
                  key={tab}
                  role="tab"
                  id={etabId(tab)}
                  aria-selected={etab === tab}
                  aria-controls={etabPanelId(tab)}
                  tabIndex={etab === tab ? 0 : -1}
                  className={etab === tab ? "active" : ""}
                  onClick={() => setEtab(tab)}
                >
                  {label}
                  {tab === "evidence" && evidence && <span className="badge" aria-hidden="true">{evidence.n}</span>}
                </button>
              ))}
            </div>
            <button type="button" className="expand-pane" aria-label={evidenceExpanded ? "Restore workspace panes" : "Expand company and research pane"} aria-pressed={evidenceExpanded} title={evidenceExpanded ? "Restore workspace panes" : "Expand company and research pane"} onClick={() => setEvidenceExpanded(!evidenceExpanded)}>⤢</button>
            <button type="button" className="close" onClick={hideEvidencePane} title="Hide pane (E)">Hide</button>
          </div>
          <div className="etab-panel" role="tabpanel" id={etabPanelId(etab)} aria-labelledby={etabId(etab)}>
            {etab === "company" ? <Console /> : etab === "research" ? <ResearchPane /> : etab === "document" ? <ReaderSurface placement="pane" onMove={() => moveReader("workbench")} elsewhere={workTab === "document"} onReturn={() => moveReader("pane")} /> : <EvidencePane />}
          </div>
        </aside>
      </main>

      <footer className="status">
        <span><b>Context</b> {ticker}</span>
        <span>{mode ? mode.label : "…"}</span>
        <span><b>Questions</b> {questionsAsked} / {questionLimit}</span>
        <span className="spacer" />
        <span>Explains SEC filings; not investment advice.</span>
      </footer>

      <nav className="mobiletabs" aria-label="Panes">
        {MOBILE_PANES.map(({ pane, label }) => (
          <button type="button" key={pane} className={mobile === pane ? "active" : ""} aria-pressed={mobile === pane} onClick={() => setMobile(pane)}>{label}</button>
        ))}
      </nav>

      <SettingsDrawer open={settingsOpen} onClose={() => setSettingsOpen(false)} isDemo={!runtime.isError && mode?.is_synthetic === true} />
      <HelpOverlay open={helpOpen} onClose={() => setHelpOpen(false)} />
    </div>
  );
}
