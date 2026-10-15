// The v3 terminal shell at /terminal: command line and context ribbon, page
// tabs with the multi-issuer warning, the window workspace, and a status line
// with the runtime trust badge and the window tray, and the AI dock beside the
// workspace. Below 760px it shows one window at a time with a switcher and the
// dock becomes a bottom sheet. Theme is shared with the classic app.
import { useEffect, useMemo, useRef, useState } from "react";

import { useIngested, useRuntime, useSymbols } from "../api/queries";
import { useDialogFocus } from "../features/settings/useDialogFocus";
import { navigateTablist } from "../lib/tabs";
import { useAppStore } from "../state/store";
import { useAppearance } from "../theme/useAppearance";
import { FUNCTIONS, GROUP_NAME, PAGE_DEFS } from "./catalog";
import { CommandBar } from "./CommandBar";
import { AiDock, DockToggle } from "./dock/AiDock";
import { useDockStore } from "./dock/dockStore";
import { effectiveIssuer, issuerWarning, type Density } from "./layout";
import { RULES, SHORTCUTS, SYNTAX } from "./shortcuts";
import { focusedWindow, useTerminalStore, type Toast } from "./store";
import { useMediaQuery } from "./useMediaQuery";
import { useTerminalKeys } from "./useTerminalKeys";
import { Workspace } from "./Workspace";
import { OfflineBanner } from "../features/desktop/OfflineBanner";
import "./terminal-tokens.css";
import "./terminal.css";

const NARROW = "(max-width: 760px)";
const DENSITIES: { value: Density; label: string; name: string }[] = [
  { value: "s", label: "S", name: "S (small text)" },
  { value: "m", label: "M", name: "M (medium text)" },
  { value: "l", label: "L", name: "L (large text)" },
];
const tabId = (page: string) => `tm-tab-${page}`;

export default function Terminal() {
  const theme = useAppStore((state) => state.theme);
  const appDensity = useAppStore((state) => state.density);
  useAppearance(theme, appDensity);
  const density = useTerminalStore((state) => state.density);
  const page = useTerminalStore((state) => state.page);
  const narrow = useMediaQuery(NARROW);
  const dockVisible = useDockStore((state) => state.visible);
  const sheetOpen = useDockStore((state) => state.sheetOpen);
  const commandLine = useRef<HTMLInputElement>(null);
  useTerminalKeys(commandLine, narrow);

  useEffect(() => {
    const previous = document.title;
    document.title = "Filings Analyst · Terminal";
    return () => { document.title = previous; };
  }, []);

  return (
    <div className={`term${narrow ? " narrow" : ""}${!narrow && dockVisible ? " dock-on" : ""}${narrow && sheetOpen ? " sheet-on" : ""}`} data-term-density={density}>
      <OfflineBanner />
      <header className="tm-top">
        <div className="tm-brand">
          <h1 className="sr-only">Filings Analyst terminal</h1>
          <span className="tm-mark" aria-hidden="true">FA</span>
          <span className="tm-brand-name" aria-hidden="true">Filings Analyst</span>
        </div>
        <CommandBar inputRef={commandLine} />
        <ContextRibbon />
        <Tools />
      </header>
      <PagesBar narrow={narrow} />
      {narrow && <WindowList label="Windows on this page" className="tm-mswitch" />}
      <main className={`tm-main${dockVisible || narrow ? "" : " ai-off"}`}>
        <Workspace narrow={narrow} tabId={tabId(page)} />
        <AiDock narrow={narrow} />
      </main>
      <StatusLine />
      <Toasts />
      <HelpSheet />
    </div>
  );
}

function Tools() {
  const density = useTerminalStore((state) => state.density);
  const setDensity = useTerminalStore((state) => state.setDensity);
  return (
    <div className="tm-tools">
      <div className="tm-seg" role="group" aria-label="Text size">
        {DENSITIES.map((entry) => (
          <button key={entry.value} type="button" aria-label={entry.name} aria-pressed={density === entry.value} onClick={() => setDensity(entry.value)}>{entry.label}</button>
        ))}
      </div>
      <DockToggle />
      <button type="button" className="tm-tbtn" aria-label="Switch between light and dark" title="Switch between light and dark" onClick={() => useAppStore.getState().toggleTheme()}>◐</button>
      <button type="button" className="tm-tbtn" aria-label="Keyboard shortcuts" title="Keyboard shortcuts (?)" onClick={() => useTerminalStore.getState().setHelpOpen(true)}>?</button>
      <a className="tm-classic" href="/" aria-label="Open classic workspace">
        <span className="tm-classic-long">Open classic workspace</span><span className="tm-classic-short">Classic</span>
      </a>
    </div>
  );
}

function ContextRibbon() {
  const win = useTerminalStore(focusedWindow);
  const groups = useTerminalStore((state) => state.groups);
  const symbols = useSymbols(true);
  const ingested = useIngested();
  const names = useMemo(() => new Map(symbols.data ?? []), [symbols.data]);
  const indexed = useMemo(() => (ingested.data ? new Set(ingested.data) : null), [ingested.data]);
  if (!win) {
    return <div className="tm-ribbon" role="group" aria-label="Context of the focused window"><span className="tm-rb">No window focused</span></div>;
  }
  const def = FUNCTIONS[win.fn];
  const issuer = effectiveIssuer(win, groups);
  const name = names.get(issuer);
  return (
    <div className="tm-ribbon" role="group" aria-label="Context of the focused window">
      {def.global ? (
        <span className="tm-rb"><span className={`tm-dot ${win.link}`} aria-hidden="true" /><b>ALL issuers</b> rows load into {GROUP_NAME[win.link]} · <b className="mono">{groups[win.link]}</b></span>
      ) : (
        <span className="tm-rb" title={name ?? issuer}>
          <span className={`tm-dot ${win.pin ? "none" : win.link}`} aria-hidden="true" />
          <b className="mono">{issuer}</b>{name ? <span className="tm-rb-name">{name}</span> : null}
          <span>{win.pin ? "· pinned" : `· ${GROUP_NAME[win.link]} group`}</span>
        </span>
      )}
      {!def.global && indexed && <span className="tm-rb">{indexed.has(issuer) ? "In corpus" : "Not indexed in the corpus"}</span>}
      <span className="tm-rb" title="Each window will show the retrieval time of its own data">As of <b className="mono">—</b></span>
    </div>
  );
}

function PagesBar({ narrow }: { narrow: boolean }) {
  const page = useTerminalStore((state) => state.page);
  const layout = useTerminalStore((state) => state.pages[state.page]);
  const groups = useTerminalStore((state) => state.groups);
  const switchPage = useTerminalStore((state) => state.switchPage);
  const warning = issuerWarning(layout.wins, groups);
  return (
    <nav className="tm-pages" aria-label="Workspace pages">
      <div className="tm-tabs" role="tablist" aria-label="Pages" onKeyDown={(event) => navigateTablist(event, (index) => switchPage(PAGE_DEFS[index].id))}>
        {PAGE_DEFS.map((def, index) => (
          <button key={def.id} type="button" role="tab" id={tabId(def.id)} aria-selected={page === def.id} aria-controls="tm-ws"
            tabIndex={page === def.id ? 0 : -1} className="tm-tab" title={`${def.name} (Alt+${index + 1})`} onClick={() => switchPage(def.id)}>
            <span className="tm-n" aria-hidden="true">{index + 1}</span>{def.name} <span className="tm-hint">{def.hint}</span>
          </button>
        ))}
      </div>
      <div className="tm-pages-right">
        {/* Always rendered so the live region exists before it has text. */}
        <span className="tm-warn" role="status">
          {warning && <>{warning.count} issuers on this page: {warning.issuers.map((issuer, index) => (
            <span key={issuer}>{index > 0 ? " · " : ""}<b className="mono">{issuer}</b></span>
          ))}</>}
        </span>
        {!narrow && <>
          <button type="button" className="tm-btn" title="Arrange the windows already open on this page" onClick={() => useTerminalStore.getState().tile()}>Tile open windows</button>
          <button type="button" className="tm-btn" title="Undo the last layout change (Ctrl+Z)" onClick={() => useTerminalStore.getState().undoLast()}>Undo</button>
        </>}
      </div>
    </nav>
  );
}

function WindowList({ label, className }: { label: string; className: string }) {
  const layout = useTerminalStore((state) => state.pages[state.page]);
  const groups = useTerminalStore((state) => state.groups);
  const reveal = useTerminalStore((state) => state.reveal);
  return (
    <nav className={className} aria-label={label}>
      {layout.wins.map((win) => (
        <button key={win.uid} type="button" aria-pressed={win.uid === layout.focus} onClick={() => reveal(win.uid)}>
          <span className={`tm-dot ${win.pin ? "none" : win.link}`} aria-hidden="true" />
          {win.fn}{FUNCTIONS[win.fn].global ? "" : ` ${effectiveIssuer(win, groups)}`}
        </button>
      ))}
    </nav>
  );
}

function TrustBadge() {
  const runtime = useRuntime();
  const mode = runtime.data;
  if (!mode) {
    return runtime.isError
      ? <span className="tm-badge warn">Runtime unavailable</span>
      : <span className="tm-badge off">Connecting…</span>;
  }
  if (mode.is_synthetic) return <span className="tm-badge demo" title={mode.detail}>Demo data · synthetic</span>;
  if (mode.live_ready) return <span className="tm-badge live" title={mode.detail}>Live · XBRL</span>;
  return <span className="tm-badge warn" title={mode.detail}>Live · unavailable</span>;
}

function StatusLine() {
  return (
    <footer className="tm-status">
      <TrustBadge />
      <WindowList label="Open windows" className="tm-tray" />
      <span className="tm-hints"><kbd className="tm-kbd">`</kbd> command · <kbd className="tm-kbd">F6</kbd> next window · <kbd className="tm-kbd">⇧</kbd>+arrows move · <kbd className="tm-kbd">?</kbd> keys</span>
    </footer>
  );
}

function Toasts() {
  const toasts = useTerminalStore((state) => state.toasts);
  return (
    <div className="tm-toasts" aria-live="polite">
      {toasts.map((toast) => <ToastItem key={toast.id} toast={toast} />)}
    </div>
  );
}

function ToastItem({ toast }: { toast: Toast }) {
  const dismiss = useTerminalStore((state) => state.dismissToast);
  useEffect(() => {
    const timer = window.setTimeout(() => dismiss(toast.id), toast.ttl);
    return () => window.clearTimeout(timer);
  }, [dismiss, toast.id, toast.ttl]);
  return (
    <div className={`tm-toast ${toast.tone}`}>
      <div>{toast.text}</div>
      {toast.actions.length > 0 && (
        <div className="tm-row">
          {toast.actions.map((action) => (
            <button key={action.label} type="button" className="tm-btn" onClick={() => { action.run(); dismiss(toast.id); }}>{action.label}</button>
          ))}
        </div>
      )}
    </div>
  );
}

function HelpSheet() {
  const open = useTerminalStore((state) => state.helpOpen);
  const root = useRef<HTMLDivElement>(null);
  const [confirming, setConfirming] = useState(false);
  const close = () => { setConfirming(false); useTerminalStore.getState().setHelpOpen(false); };
  useDialogFocus(open, root, close);
  if (!open) return null;
  return (
    <div className="tm-overlay" onClick={close}>
      <div ref={root} className="tm-sheet" role="dialog" aria-modal="true" aria-labelledby="tm-help-title" onClick={(event) => event.stopPropagation()}>
        <div className="tm-row tm-between">
          <h2 id="tm-help-title">Keyboard</h2>
          <button type="button" className="tm-btn" onClick={close}>Close · Esc</button>
        </div>
        <dl className="tm-keys">
          {SHORTCUTS.map((shortcut) => (
            <div key={shortcut.action}>
              <dt>{shortcut.action}</dt>
              <dd>{shortcut.keys.map((key, index) => <span key={key}>{index > 0 ? " or " : ""}<kbd className="tm-kbd">{key}</kbd></span>)}</dd>
            </div>
          ))}
        </dl>
        <h2>Command syntax</h2>
        <dl className="tm-keys">
          {SYNTAX.map((entry) => (
            <div key={entry.example}><dt className="mono">{entry.example}</dt><dd>{entry.meaning}</dd></div>
          ))}
        </dl>
        <h2>Rules</h2>
        <ul className="tm-rules">{RULES.map((rule) => <li key={rule}>{rule}</li>)}</ul>
        <div className="tm-row tm-reset">
          {confirming ? (
            <>
              <span>Reset all five pages and link groups to the defaults? This cannot be undone.</span>
              <button type="button" className="tm-btn danger" onClick={() => { useTerminalStore.getState().reset(); close(); }}>Reset layout</button>
              <button type="button" className="tm-btn" onClick={() => setConfirming(false)}>Cancel</button>
            </>
          ) : (
            <>
              <button type="button" className="tm-btn" onClick={() => setConfirming(true)}>Reset layout…</button>
              <span className="tm-note">The layout is saved in this browser only.</span>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
