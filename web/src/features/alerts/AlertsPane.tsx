import { useState } from "react";
import { useRuntime } from "../../api/queries";
import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { openDocument } from "../documents/state";
import { SourceLink } from "../documents/SourceLink";
import { ALERT_KINDS, RULE_LIMIT, type AlertKind } from "./models";
import { checkAlerts } from "./monitor";
import { MoveLocalRules, OwnerNote, ServerInbox, ServerRules, ServerWatchlists, useServerReady } from "./ServerAlerts";
import { useServerInbox } from "./server";
import { useAlertStore } from "./store";
import "./alerts.css";

export function AlertPreview() {
  const runtime = useRuntime();
  const rules = useAlertStore((state) => state.rules);
  const relevant = rules.filter((rule) => rule.synthetic === runtime.data?.is_synthetic);
  const ready = useServerReady();
  const inbox = useServerInbox(ready);
  const serverUnread = inbox.data?.events.filter((event) => !event.read_at).length ?? 0;
  const unread = relevant.reduce((total, rule) => total + rule.notices.filter((notice) => !notice.read).length, 0) + serverUnread;
  const open = () => {
    useAppStore.getState().setEvidenceOpen(true); useChatStore.getState().setEtab("research"); useChatStore.getState().setMobile("evid");
    requestAnimationFrame(() => document.getElementById("research-alerts")?.scrollIntoView({ block: "start" }));
  };
  return <div className="sec alert-preview"><div className="sec-h">Alerts <span className="faint">{relevant.filter((rule) => rule.enabled).length} on</span></div><button type="button" onClick={open}>Manage alerts{unread > 0 && <span className="badge">{unread} unread</span>}</button><p>{ready ? "Server rules run while this app is closed; browser rules check while it is open." : "Source checks while this app is open."}</p></div>;
}

export function AlertsPane({ ticker }: { ticker: string }) {
  const runtime = useRuntime();
  const ready = useServerReady();
  const watchlist = useAppStore((state) => state.watchlist);
  const { rules, checking, storageError, add, toggle, remove, markRead, retry } = useAlertStore();
  const [kind, setKind] = useState<AlertKind>("filing");
  const [keyword, setKeyword] = useState("");
  const [scope, setScope] = useState<"company" | "watchlist">("company");
  const [message, setMessage] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const synthetic = runtime.data?.is_synthetic;
  const currentRules = rules.filter((rule) => rule.synthetic === synthetic && (showAll || rule.ticker === ticker));
  const notices = currentRules.flatMap((rule) => rule.notices.map((notice) => ({ rule, notice }))).sort((a, b) => b.notice.observedAt.localeCompare(a.notice.observedAt));
  const submit = (event: React.FormEvent) => {
    event.preventDefault(); if (synthetic === undefined) return;
    const problem = add(scope === "company" ? [ticker] : watchlist, kind, keyword, synthetic);
    setMessage(problem || "Alert rules saved. The first successful check establishes their baseline.");
  };
  return <section className="alerts-pane" id="research-alerts" aria-label="Saved source alerts"><h3>Alerts</h3>
    <OwnerNote />
    {ready && <><ServerInbox heading="h4" /><ServerRules heading="h4" defaultTicker={ticker} /><ServerWatchlists heading="h4" /><MoveLocalRules synthetic={synthetic} />
      <h4>Rules in this browser</h4></>}
    <p>Checks run about every two minutes while this app is open. The first successful check records existing matches; later checks add newly observed sources below. Closing this app stops checks. Email and Slack delivery are not connected.</p>
    {synthetic && <p className="source-note">Demo rules and notices are synthetic and kept separate from live rules.</p>}
    <form onSubmit={submit} className="alert-form"><label>Alert type<select value={kind} onChange={(event) => setKind(event.target.value as AlertKind)}>{Object.entries(ALERT_KINDS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      {kind === "keyword" && <label>Keyword or phrase<input value={keyword} maxLength={120} required onChange={(event) => setKeyword(event.target.value)} placeholder="export controls" /></label>}
      <label>Companies<select value={scope} onChange={(event) => setScope(event.target.value as "company" | "watchlist")}><option value="company">{ticker}</option><option value="watchlist">Current watchlist ({watchlist.length} companies)</option></select></label>
      <button type="submit" disabled={synthetic === undefined}>Save alert rule</button></form>
    <p className="faint">{rules.length} / {RULE_LIMIT} rules saved in this browser. Watchlist rules use the companies selected when you save.</p>
    {message && <p role="status">{message}</p>}
    {storageError && <div role="alert"><p>{storageError}</p><button type="button" onClick={retry}>Retry saving alerts</button></div>}
    <div className="alert-actions"><label><input type="checkbox" checked={showAll} onChange={(event) => setShowAll(event.target.checked)} />All saved companies</label><button type="button" disabled={synthetic === undefined || checking.length > 0 || !rules.some((rule) => rule.enabled && rule.synthetic === synthetic)} onClick={() => synthetic !== undefined && void checkAlerts(synthetic)}>{checking.length ? "Checking sources…" : "Check now"}</button></div>
    {!currentRules.length && <p>No saved rules for {showAll ? "this data mode" : ticker}.</p>}
    {currentRules.map((rule) => <article className="alert-rule" key={rule.id} aria-label={`${rule.ticker} ${ALERT_KINDS[rule.kind]}`}><div className="alert-heading"><strong>{rule.ticker} · {ALERT_KINDS[rule.kind]}</strong><button type="button" role="switch" aria-checked={rule.enabled} aria-label={`Enable ${rule.ticker} ${ALERT_KINDS[rule.kind]}`} onClick={() => toggle(rule.id)}>{rule.enabled ? "On" : "Paused"}</button></div>
      {rule.keyword && <p>“{rule.keyword}”</p>}<small>{checking.includes(rule.id) ? "Checking sources…" : rule.checkedAt ? `Last successful check ${new Date(rule.checkedAt).toLocaleString()}` : "Waiting for the first successful check"}</small>
      {rule.baseline && <small>{rule.seen.length} source identities observed; baseline saved.</small>}{rule.error && <p role="alert">{rule.error}</p>}
      <details><summary>Coverage and delivery</summary><p>{rule.note}</p><p>The most recent 50 notices per rule are kept in this browser. Newly observed does not necessarily mean newly filed. Checks use source metadata and existing indexed text without generating an AI answer.</p></details>
      <button type="button" onClick={() => remove(rule.id)} aria-label={`Remove ${rule.ticker} ${ALERT_KINDS[rule.kind]} rule`}>Remove rule and its notices</button></article>)}
    <div className="alert-heading"><h4>Observed sources</h4>{notices.some(({ notice }) => !notice.read) && <button type="button" onClick={() => currentRules.forEach((rule) => markRead(rule.id))}>Mark all read</button>}</div>
    {!notices.length && <p>No new sources observed after the saved baseline.</p>}
    {notices.map(({ rule, notice }) => <article className={`alert-notice ${notice.read ? "" : "unread"}`} key={`${rule.id}:${notice.key}`}><span className="chip">{rule.synthetic ? "Synthetic demo" : "Source alert"}{!notice.read && " · Unread"}</span><h4>{notice.title}</h4><small>Observed {new Date(notice.observedAt).toLocaleString()}</small><p>{notice.detail}</p><div className="alert-actions">
      {notice.target && <button type="button" onClick={() => { markRead(rule.id, notice.key); openDocument(notice.target!); }}>Read exact filing source</button>}<SourceLink url={notice.sourceUrl} />{!notice.read && <button type="button" onClick={() => markRead(rule.id, notice.key)}>Mark read</button>}</div></article>)}
  </section>;
}
