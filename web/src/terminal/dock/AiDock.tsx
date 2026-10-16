// The terminal's AI dock (S3.4): a frosted panel beside the workspace that
// asks the real answer stream about the focused window's issuer, or about a
// locked one. Below 760px it is a bottom sheet, closed by default (off-screen
// and inert), opened by the "Ask AI" button and closed with Esc. It holds the
// terminal's only question box, named "Ask a question". Threads are per
// issuer and live in memory with the shared chat store (D10).
import { useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { useCompany, useFilings, useIngested, useRuntime } from "../../api/queries";
import { DISCLAIMER, SETUP_REQUIRED_TITLE, rowsFor } from "../../features/chat/Composer";
import { SERVICE_UNAVAILABLE_LABEL, failureLabel } from "../../features/chat/stages";
import { KeyPanel } from "../../features/settings/KeyPanel";
import { useChatStore } from "../../state/chat";
import { useSettingsStore, webEnabledOf } from "../../state/settings";
import { FUNCTIONS } from "../catalog";
import { focusedWindow, useTerminalStore } from "../store";
import { askHeldInDock, askInDock, newThreadInDock } from "./actions";
import {
  FAILURE_ROUTES, REFUSAL_ROUTES, WEB_TIER_LABELS, dockContext, placeholderFor, promptsFor, scopeSummary,
  threadFor, threadIssuers, type DockContext,
} from "./context";
import { DockAnswer, QuestionBubble, StreamStatus } from "./DockAnswer";
import { MAX_SCOPE_FILINGS, useDockStore } from "./dockStore";
import "./dock.css";

const NO_ACCESSIONS: readonly string[] = [];
const SCOPE_FILING_ROWS = 8;
export const DOCK_ID = "tm-ai";

/** The dock's issuer and focused window, recomputed from both stores. */
export function useDockContext(): DockContext {
  const win = useTerminalStore(focusedWindow);
  const groups = useTerminalStore((state) => state.groups);
  const follow = useDockStore((state) => state.follow);
  const locked = useDockStore((state) => state.locked);
  return useMemo(() => dockContext({ follow, locked }, win, groups), [follow, locked, win, groups]);
}

/** Wide screens: show or hide the dock column. */
export function DockToggle() {
  const visible = useDockStore((state) => state.visible);
  return (
    <button type="button" className="tm-tbtn tm-ai-toggle" aria-pressed={visible} aria-controls={DOCK_ID}
      title="Show or hide the AI dock" onClick={() => useDockStore.getState().toggle()}>AI</button>
  );
}

/** The runtime decides the key requirement, the question limit, filing-scope
 *  support and the web default, as the classic shell configures them. */
function useConfigureChat(): void {
  const runtime = useRuntime();
  const mode = runtime.data;
  const requireUserKey = mode?.require_user_key;
  const limit = mode?.question_limit;
  const webDefault = mode?.web_enrich_default;
  const filingScopeSupported = mode?.filing_scope_supported === true;
  useEffect(() => {
    if (requireUserKey === undefined || limit === undefined || webDefault === undefined) return;
    useChatStore.getState().configure({ requireUserKey, questionLimit: limit, filingScopeSupported });
    useSettingsStore.getState().setWebDefault(webDefault);
  }, [requireUserKey, limit, webDefault, filingScopeSupported]);
}

function ScopePanel({ issuer, indexed, synthetic }: { issuer: string; indexed: boolean | null; synthetic: boolean }) {
  const filings = useFilings(issuer);
  const accessions = useDockStore((state) => state.scopes[issuer] ?? NO_ACCESSIONS);
  const supported = useChatStore((state) => state.filingScopeSupported);
  const webOn = useSettingsStore(webEnabledOf);
  const webTiers = useSettingsStore((state) => state.webTiers);
  const rows = (filings.data?.filings ?? []).filter((row) => row.accession).slice(0, SCOPE_FILING_ROWS);
  const exact = accessions.length > 0;
  const webBlocked = exact || synthetic;
  return (
    <div id="tm-ai-scope" className="tm-ai-scope" role="group" aria-label="Source scope">
      <p className="tm-note">Applies to new questions. Answers cite only what the scope allows; the server enforces exact filings.</p>
      <label className="tm-ai-opt">
        <input type="radio" name="tm-ai-scope" checked={!exact} onChange={() => useDockStore.getState().clearScope(issuer)} />
        <span>Company corpus · <b className="mono">{issuer}</b> · all indexed filings</span>
      </label>
      <fieldset className="tm-ai-fs">
        <legend>Exact filings · choose 1 or {MAX_SCOPE_FILINGS}</legend>
        {!supported ? <p className="tm-note">This server does not support questions limited to selected filings.</p>
          : indexed === false ? <p className="tm-note">{issuer} is not indexed in the corpus, so its filings cannot be asked about.</p>
            : filings.isLoading ? <p className="tm-note">Loading {issuer} filings…</p>
              : filings.isError ? <p className="tm-note">{issuer} filings could not be loaded.</p>
                : !rows.length ? <p className="tm-note">{filings.data?.message || `No filings listed for ${issuer}.`}</p>
                  : rows.map((row) => {
                    const accession = row.accession!;
                    const checked = accessions.includes(accession);
                    return (
                      <label key={accession} className="tm-ai-opt">
                        <input type="checkbox" checked={checked} disabled={!checked && accessions.length >= MAX_SCOPE_FILINGS}
                          onChange={() => useDockStore.getState().toggleFiling(issuer, accession)} />
                        <span><b>{row.form}</b> · filed {row.filed ?? row.date ?? "date unavailable"} · <span className="mono">{accession}</span></span>
                      </label>
                    );
                  })}
      </fieldset>
      <fieldset className="tm-ai-fs">
        <legend>Web background · never filing evidence</legend>
        <label className="tm-ai-opt">
          <input type="checkbox" checked={webOn && !webBlocked} disabled={webBlocked}
            onChange={(event) => useSettingsStore.getState().setWebEnabled(event.target.checked)} />
          <span>Include web background under answers</span>
        </label>
        {webBlocked && <p className="tm-note">{exact ? "Off for exact-filing questions." : "Demo answers do not search the web."}</p>}
        {webOn && !webBlocked && (Object.keys(WEB_TIER_LABELS) as (keyof typeof WEB_TIER_LABELS)[]).map((tier) => (
          <label key={tier} className="tm-ai-opt sub">
            <input type="radio" name="tm-ai-tiers" checked={webTiers === tier} onChange={() => useSettingsStore.getState().setWebTiers(tier)} />
            <span>{WEB_TIER_LABELS[tier]}</span>
          </label>
        ))}
      </fieldset>
    </div>
  );
}

function SetupBanner({ fn }: { fn: DockContext["fn"] }) {
  const runtime = useRuntime();
  const streaming = useChatStore((state) => state.streaming);
  const heldQuestion = useChatStore((state) => state.heldQuestion);
  const setupNotice = useChatStore((state) => state.setupNotice);
  const setupCode = useChatStore((state) => state.setupCode);
  const limitNotice = useChatStore((state) => state.limitNotice);
  const apiKey = useSettingsStore((state) => state.apiKey);

  // A saved key satisfies a key hold; the notice gives way to "Ask now".
  useEffect(() => {
    if (apiKey && setupCode === "api_key_required") useChatStore.getState().clearSetupNotice();
  }, [apiKey, setupCode]);
  // The backend coming back releases a backend hold, but only on a runtime
  // snapshot fetched after the hold was raised (as the classic composer does).
  const liveReady = runtime.data?.live_ready === true;
  const runtimeAt = runtime.dataUpdatedAt;
  const holdAt = useRef<number | null>(null);
  useEffect(() => {
    if (setupCode !== "backend_unavailable") { holdAt.current = null; return; }
    holdAt.current ??= runtimeAt;
    if (liveReady && runtimeAt > holdAt.current) useChatStore.getState().clearSetupNotice();
  }, [setupCode, liveReady, runtimeAt]);

  const showAskNow = Boolean(heldQuestion) && !setupNotice;
  return (
    <>
      {(setupNotice || heldQuestion) && (
        <div className="tm-ai-banner" role="status">
          {setupNotice && <p><b>{setupCode === "backend_unavailable" ? SERVICE_UNAVAILABLE_LABEL : SETUP_REQUIRED_TITLE}</b> · {setupNotice}</p>}
          {setupNotice && heldQuestion && <p className="tm-note">Your question is kept in the box: “{heldQuestion}”</p>}
          {setupCode === "api_key_required" && <details className="tm-ai-key"><summary>Add an OpenAI key</summary><KeyPanel /></details>}
          {showAskNow && <button type="button" className="tm-btn" disabled={streaming} onClick={() => askHeldInDock(fn)}>Ask now: {heldQuestion}</button>}
        </div>
      )}
      {limitNotice && (
        <div className="tm-ai-banner warn" role="alert">
          <p>{limitNotice}</p>
          <button type="button" className="tm-btn" onClick={() => useChatStore.getState().dismissLimitNotice()}>Dismiss</button>
        </div>
      )}
    </>
  );
}

export function AiDock({ narrow }: { narrow: boolean }) {
  useConfigureChat();
  const context = useDockContext();
  const { issuer, fn } = context;
  const visible = useDockStore((state) => state.visible);
  const sheetOpen = useDockStore((state) => state.sheetOpen);
  const target = useDockStore((state) => state.target);
  const focusRequest = useDockStore((state) => state.focusRequest);
  const stamps = useDockStore((state) => state.stamps);
  const accessions = useDockStore((state) => state.scopes[issuer] ?? NO_ACCESSIONS);
  const messages = useChatStore((state) => state.messages);
  const streaming = useChatStore((state) => state.streaming);
  const heldQuestion = useChatStore((state) => state.heldQuestion);
  const questionsAsked = useChatStore((state) => state.questionsAsked);
  const questionLimit = useChatStore((state) => state.questionLimit);
  const runtime = useRuntime();
  const company = useCompany(issuer);
  const ingested = useIngested();
  const [text, setText] = useState("");
  const [scopeOpen, setScopeOpen] = useState(false);
  const [failure, setFailure] = useState<{ id: string; title: string; text: string } | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const fab = useRef<HTMLButtonElement>(null);
  const threadView = useRef<HTMLDivElement>(null);
  const seenPending = useRef(new Set<string>());
  const messageCount = useRef(messages.length);

  const turns = useMemo(() => threadFor(messages, issuer), [messages, issuer]);
  const others = useMemo(() => threadIssuers(messages).filter((symbol) => symbol !== issuer), [messages, issuer]);
  const last = turns.at(-1)?.answer ?? null;
  const synthetic = runtime.data?.is_synthetic === true;
  const indexed = ingested.data ? ingested.data.includes(issuer) : null;
  // Once a thread has turns, two suggestions leave the answers room.
  const prompts = promptsFor(fn, issuer, company.data?.examples ?? []).slice(0, turns.length ? 2 : undefined);
  const placeholder = placeholderFor(issuer, target, context.uid);
  const coverage = company.data?.coverage;
  const sheetHidden = narrow && !sheetOpen;

  // A narrow screen starts with the sheet closed, including after a resize.
  useEffect(() => { if (narrow) useDockStore.getState().closeSheet(); }, [narrow]);

  // The AI button, Ctrl/Cmd+J and the AI command focus the box.
  useEffect(() => {
    if (focusRequest) box.current?.focus();
  }, [focusRequest]);
  useEffect(() => {
    if (narrow && sheetOpen) box.current?.focus();
  }, [narrow, sheetOpen]);

  // A question asked anywhere (a reader's filing question, a follow-up) shows
  // the dock, and on a narrow screen opens the sheet.
  useEffect(() => {
    if (messages.length > messageCount.current) useDockStore.setState({ visible: true, sheetOpen: true });
    messageCount.current = messages.length;
  }, [messages.length]);

  // A held question (key or backend not ready) goes back into the box.
  useEffect(() => {
    if (heldQuestion) setText((current) => (current.trim() ? current : heldQuestion));
  }, [heldQuestion]);

  // A stream that ends in a service failure gives the question back and says so.
  useEffect(() => {
    if (!last) return;
    if (last.pending) { seenPending.current.add(last.id); return; }
    if (!seenPending.current.has(last.id) || !last.result) return;
    seenPending.current.delete(last.id);
    const route = last.result.route;
    if (!FAILURE_ROUTES.has(route) && route !== "quota_exceeded") return;
    setFailure({ id: last.id, title: failureLabel(route), text: last.result.answer });
    setText((current) => (current.trim() ? current : last.question));
  }, [last]);

  // Follow the newest turn while it streams.
  useEffect(() => {
    const element = threadView.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [turns.length, last, issuer]);

  const closeSheet = () => {
    useDockStore.getState().closeSheet();
    fab.current?.focus();
  };

  const send = (question: string) => {
    if (!question.trim() || streaming) return;
    setFailure(null);
    const outcome = askInDock(question, { issuer, fn, accessions });
    if (outcome === "sent") setText("");
    else if (outcome === "held") setText(question);
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    send(text);
  };
  const onBoxKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    send(text);
  };
  const onDockKey = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key !== "Escape" || !narrow || !sheetOpen) return;
    event.preventDefault();
    closeSheet();
  };

  const def = fn ? FUNCTIONS[fn] : null;
  const name = company.data?.name;
  const badge = !runtime.data ? null : synthetic ? ["demo", "Demo answers"] : runtime.data.live_ready ? ["live", "Verified answers"] : ["warn", "Unavailable"];

  return (
    <>
      {narrow && (
        <button ref={fab} type="button" className="tm-ai-fab" aria-expanded={sheetOpen} aria-controls={DOCK_ID}
          onClick={() => (sheetOpen ? closeSheet() : useDockStore.getState().openSheet())}>Ask AI</button>
      )}
      <aside
        id={DOCK_ID}
        className={`tm-ai${narrow ? " sheet" : ""}${sheetOpen ? " open" : ""}`}
        aria-label="AI research"
        hidden={!narrow && !visible}
        inert={sheetHidden}
        data-state={narrow ? (sheetOpen ? "open" : "closed") : visible ? "shown" : "hidden"}
        onKeyDown={onDockKey}
      >
        <div className="tm-ai-head">
          <span className="tm-fn on">AI</span><b>Research</b>
          {badge && <span className={`tm-badge ${badge[0]}`} title={runtime.data?.detail}>{badge[1]}</span>}
          <span className="tm-ai-head-r">
            <button type="button" className="tm-btn" aria-pressed={!context.locked}
              title="Follow the focused window, or lock the dock to its current issuer"
              onClick={() => (context.locked ? useDockStore.getState().followFocus() : useDockStore.getState().lockTo(issuer))}>
              {context.locked ? `Locked · ${issuer}` : "Follows focus"}
            </button>
            <button type="button" className="tm-tbtn" title={`Start a new ${issuer} thread`} aria-label={`New ${issuer} thread`}
              disabled={streaming || !turns.length} onClick={() => newThreadInDock(issuer)}>＋</button>
            <button type="button" className="tm-tbtn" aria-label={narrow ? "Close the AI sheet" : "Hide the AI dock"}
              onClick={() => (narrow ? closeSheet() : useDockStore.getState().hide())}>×</button>
          </span>
        </div>
        <div className="tm-ai-ctx" role="group" aria-label="Question context">
          <span className="tm-rb" title={name ?? issuer}>
            <span className={`tm-dot ${context.dot}`} aria-hidden="true" />
            <b className="mono">{issuer}</b>{name ? <span className="tm-rb-name">{name}</span> : null}
          </span>
          {def && fn && <span className="tm-rb">From <b className="mono">{fn}</b> {def.title}</span>}
          <span className="tm-rb" title="Newest filing indexed for this issuer">
            {company.data?.indexed === false ? "Not indexed" : <>As of <b className="mono">{coverage?.newest ?? "—"}</b></>}
          </span>
          <button type="button" className="tm-rb tm-rb-btn" aria-expanded={scopeOpen} aria-controls="tm-ai-scope" onClick={() => setScopeOpen(!scopeOpen)}>
            Sources <b>{scopeSummary(accessions)}</b> ▾
          </button>
        </div>
        {scopeOpen && <ScopePanel issuer={issuer} indexed={indexed} synthetic={synthetic} />}
        {others.length > 0 && (
          <div className="tm-ai-threads" role="group" aria-label="Other issuer threads">
            <span className="tm-note">Other threads</span>
            {others.map((symbol) => (
              <button type="button" key={symbol} className="tm-btn mono" onClick={() => useDockStore.getState().lockTo(symbol)}>{symbol}</button>
            ))}
          </div>
        )}
        <div ref={threadView} className="tm-ai-thread" data-issuer={issuer}>
          {turns.length === 0 ? (
            <div className="tm-ai-empty">
              <b>Ask about {issuer}.</b>
              <span>Answers come from {issuer}'s indexed SEC filings, cite the exact passage or cell, and say what they could not find or verify.</span>
            </div>
          ) : turns.map((turn, index) => (
            <div key={turn.answer.id} className="tm-turn">
              {turn.question && <QuestionBubble question={turn.question} stamp={stamps[turn.answer.id]} ticker={turn.answer.ticker} />}
              {turn.answer.pending && !turn.answer.result && <StreamStatus message={turn.answer} />}
              {turn.answer.pending && turn.answer.result && <p className="tm-ai-after" role="status">{turn.answer.label}</p>}
              <span className="sr-only" role="status" aria-live="polite">{turn.answer.pending ? "" : turn.answer.label}</span>
              <DockAnswer message={turn.answer} isLast={index === turns.length - 1} stamp={stamps[turn.answer.id]} fn={fn} />
            </div>
          ))}
        </div>
        {!REFUSAL_ROUTES.has(last?.result?.route ?? "") && prompts.length > 0 && (
          <div className="tm-ai-prompts" role="group" aria-label="Suggested questions">
            {prompts.map((prompt) => <button type="button" key={prompt} disabled={streaming} onClick={() => send(prompt)}>{prompt}</button>)}
          </div>
        )}
        <SetupBanner fn={fn} />
        {failure && (
          <div className="tm-ai-banner err" role="alert">
            <p><b>{failure.title}</b> · {failure.text}</p>
            <p className="tm-note">Your question is back in the box.</p>
            <button type="button" className="tm-btn" onClick={() => setFailure(null)}>Dismiss</button>
          </div>
        )}
        <form className="tm-ai-compose" onSubmit={onSubmit}>
          <textarea
            ref={box}
            rows={Math.max(2, rowsFor(text))}
            value={text}
            placeholder={placeholder}
            aria-label="Ask a question"
            onChange={(event) => setText(event.target.value)}
            onKeyDown={onBoxKey}
          />
          <button type="submit" className="tm-btn pri" disabled={!text.trim() || streaming}>Send</button>
        </form>
        <div className="tm-ai-foot">
          <span>{accessions.length ? scopeSummary(accessions) : `Company corpus · ${issuer}`}</span>
          <span className="mono">Questions {questionsAsked} / {questionLimit}</span>
          <span>{DISCLAIMER}</span>
        </div>
      </aside>
    </>
  );
}
