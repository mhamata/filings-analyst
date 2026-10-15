// Server alert views shared by the classic alerts pane and the terminal ALRT
// window: the research account's inbox, rules with their audit trail,
// watchlists, and the explicit move of browser rules into the account. They
// use the classic token names, which the terminal re-points to v3 values.
import { useQueryClient } from "@tanstack/react-query";
import { useId, useMemo, useState, type FormEvent, type ReactNode } from "react";

import {
  applyRuleAction, createRule, fetchRules, fetchWatchlists, markEventRead, putWatchlist,
  type AlertEvent, type RuleAction, type ServerRule, type ServerWatchlist,
} from "../../api/alerts";
import { SourceLink } from "../documents/SourceLink";
import {
  EIGHT_K_ITEMS, FILING_FORMS, SERVER_RULE_KINDS, alertErrorText, alertKeys, buildRuleDraft, describeParams, emptyRuleForm,
  executeMove, isConflict, planMove, storeEvent, useOwnerStatus, useRecordShown, useRuleChanges, useServerInbox,
  useServerRules, useServerWatchlists, useThesisChecklists, utcText, UNSEEN_CAP, type RuleForm,
} from "./server";
import { useAlertStore } from "./store";
import "./server-alerts.css";

type Heading = "h2" | "h3" | "h4" | "h5";
const below = (heading: Heading): Heading => (heading === "h2" ? "h3" : heading === "h3" ? "h4" : "h5");
type Dict = Record<string, unknown>;
const asDict = (value: unknown): Dict => (value && typeof value === "object" && !Array.isArray(value) ? value as Dict : {});
const asList = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const text = (value: unknown): string => (value === null || value === undefined || value === "" ? "—" : String(value));

// ------------------------------------------------------------- account --

/** The owner state line: what the server offers on this device. */
export function OwnerNote({ children }: { children?: ReactNode }) {
  const owner = useOwnerStatus();
  if (owner.isLoading) return <p className="sa-note" role="status">Checking the research account…</p>;
  if (owner.isError) return <p className="sa-note" role="status">The research account could not be checked: {alertErrorText(owner.error)}</p>;
  if (!owner.data?.enabled) return <p className="sa-note">Research accounts are not enabled on this server, so alerts stay in this browser.</p>;
  if (!owner.data.linked) {
    return <p className="sa-note">This device is not linked to a research account. Create or link one in the account panel to keep rules on the
      server, where they run while this app is closed. {children}</p>;
  }
  return <p className="sa-note">Rules and the inbox below are kept in your research account{owner.data.durable ? "" : " (demo store: lost when the server restarts)"}.
    They run on the server while this app is closed; delivery here is the in-app inbox only.</p>;
}

/** True once the owner is linked and the store is enabled. */
export function useServerReady(): boolean {
  const owner = useOwnerStatus();
  return Boolean(owner.data?.enabled && owner.data.linked);
}

// --------------------------------------------------------------- inbox --

function Explanation({ event }: { event: AlertEvent }) {
  const explanation = asDict(event.explanation);
  const matched = asDict(explanation.matched);
  const rows: ReactNode[] = [];
  if (event.kind === "8k_items" || event.kind === "guidance_disclosure") {
    rows.push(<li key="items">Items matched: {asList(matched.items_matched).map(String).join(", ") || "—"}
      {matched.items_watched !== undefined && <> of watched {asList(matched.items_watched).map(String).join(", ")}</>}</li>);
    if (matched.not_checked) rows.push(<li key="nc">{String(matched.not_checked)}</li>);
  } else if (event.kind === "filing") {
    rows.push(<li key="form">Form {text(matched.form)}; watched forms {asList(matched.forms_watched).map(String).join(", ") || "—"}</li>);
  } else if (event.kind === "figure_revised") {
    for (const [index, entry] of asList(matched.revisions).entries()) {
      const revision = asDict(entry);
      const previous = asDict(revision.previous);
      const revised = asDict(revision.revised);
      rows.push(<li key={`r${index}`}><span className="sa-mono">{text(revision.concept)}</span> ({text(revision.unit)}, {text(revision.period_start)} to {text(revision.period_end)}):
        filed {text(previous.value)} in {text(previous.form)} {text(previous.accession)} ({text(previous.filed)}), then {text(revised.value)} in {text(revised.form)} {text(revised.accession)} ({text(revised.filed)})</li>);
    }
    if (matched.truncated) rows.push(<li key="t">More revisions were found than are listed ({text(matched.revision_count)} in all).</li>);
  } else if (event.kind === "thesis_check_changed") {
    for (const [index, entry] of asList(matched.changes).entries()) {
      const change = asDict(entry);
      rows.push(<li key={`c${index}`}>{text(change.metric)}: {text(change.previous_verdict)} → {text(change.verdict)} (value {text(change.value)} {change.unit ? String(change.unit) : ""},
        period {text(change.period_end)}, {text(change.form)} {text(change.accession)}){change.reason ? `. ${String(change.reason)}` : ""}</li>);
    }
  }
  return (
    <details className="sa-details">
      <summary>What matched and what was checked</summary>
      {rows.length > 0 && <ul>{rows}</ul>}
      <p>Checked: {text(explanation.checked)}</p>
      <p>Checked at {utcText(typeof explanation.checked_at === "string" ? explanation.checked_at : null)}</p>
    </details>
  );
}

function EventRow({ event, Heading }: { event: AlertEvent; Heading: Heading }) {
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const explanation = asDict(event.explanation);
  const rule = asDict(explanation.rule);
  const filing = asDict(explanation.filing);
  const url = event.source_url ?? (typeof filing.url === "string" ? filing.url : null);
  const unread = !event.read_at;
  const read = async () => {
    setBusy(true); setError(null);
    try { storeEvent(client, await markEventRead(event.event_id)); }
    catch (failure) { setError(alertErrorText(failure)); }
    finally { setBusy(false); }
  };
  return (
    <article className={`sa-event${unread ? " unread" : ""}`} aria-label={`${event.title}${unread ? ", unread" : ""}`} data-event-id={event.event_id}>
      <span className="sa-chip">{SERVER_RULE_KINDS[event.kind] ?? event.kind}{unread ? " · Unread" : ""}</span>
      {event.space_id && <span className="sa-chip sa-space">Team space · {event.space_name ?? "unnamed space"}</span>}
      <Heading className="sa-event-title">{event.title}</Heading>
      <dl className="sa-kv">
        <dt>Rule</dt><dd>{typeof rule.label === "string" ? rule.label : `${event.ticker} · ${SERVER_RULE_KINDS[event.kind] ?? event.kind}`}</dd>
        {event.space_id && <><dt>Team space</dt><dd>{event.space_name ?? "unnamed space"} (shared rule; every member receives it)</dd></>}
        <dt>Ticker</dt><dd className="sa-mono">{event.ticker}</dd>
        <dt>Form</dt><dd>{text(event.form)}{event.accession ? <> · <span className="sa-mono">{event.accession}</span></> : null}</dd>
        <dt>Items</dt><dd>{event.items?.length ? event.items.map((item) => EIGHT_K_ITEMS[item] ? `${item} ${EIGHT_K_ITEMS[item]}` : item).join("; ") : "—"}</dd>
        <dt>SEC accepted</dt><dd>{utcText(event.accepted_at)}</dd>
        <dt>Discovered</dt><dd>{utcText(event.discovered_at)}</dd>
        <dt>Alert created</dt><dd>{utcText(event.created_at)}</dd>
        <dt>First shown</dt><dd>{event.shown_at ? `${utcText(event.shown_at)} (${event.shown_channel ?? "web"})` : "not yet"}</dd>
        {event.read_at && <><dt>Read</dt><dd>{utcText(event.read_at)}</dd></>}
      </dl>
      <p className="sa-body">{event.body}</p>
      <Explanation event={event} />
      <div className="sa-actions">
        {url ? <SourceLink url={url} label={`Open the ${event.form ?? "filing"} on SEC.gov ↗`} /> : <span className="sa-note">No filing link was recorded.</span>}
        {unread && <button type="button" disabled={busy} onClick={() => void read()} aria-label={`Mark read: ${event.title}`}>Mark read</button>}
      </div>
      {error && <p role="alert">{error}</p>}
    </article>
  );
}

export function ServerInbox({ heading = "h3", filter, unseenCap = UNSEEN_CAP }: { heading?: Heading; filter?: (event: AlertEvent) => boolean; unseenCap?: number }) {
  const ready = useServerReady();
  const inbox = useServerInbox(ready, unseenCap);
  const events = useMemo(() => inbox.data?.events.filter((event) => !filter || filter(event)), [inbox.data, filter]);
  useRecordShown(events);
  const Heading = heading;
  if (!ready) return null;
  const unread = events?.filter((event) => !event.read_at).length ?? 0;
  return (
    <section className="sa-section" aria-label="Alert inbox">
      <div className="sa-head"><Heading>Inbox</Heading>
        <span className="sa-note">{inbox.data ? `${events?.length ?? 0} alerts · ${unread} unread · refreshed every 60 s while visible` : ""}</span></div>
      {inbox.isLoading && <p className="sa-note" role="status">Loading the inbox…</p>}
      {inbox.isError && <div role="status" className="sa-error">The inbox could not be loaded: {alertErrorText(inbox.error)}{" "}
        <button type="button" onClick={() => void inbox.refetch()}>Retry</button></div>}
      {inbox.data && inbox.data.unseen_not_loaded > 0 && <p className="sa-note" role="status">
        {inbox.data.unseen_not_loaded}{inbox.data.unseen_more ? "+" : ""} more new alert{inbox.data.unseen_not_loaded === 1 && !inbox.data.unseen_more ? "" : "s"} not loaded.
        This refresh reads up to {unseenCap.toLocaleString("en-US")} new alerts; the rest load on the next refresh.</p>}
      {inbox.data && !events?.length && <p className="sa-empty">No alerts yet. Rules match filings accepted after they were created.</p>}
      {events?.map((event) => <EventRow key={event.event_id} event={event} Heading={below(heading)} />)}
    </section>
  );
}

// --------------------------------------------------------------- rules --

function RuleHistory({ rule }: { rule: ServerRule }) {
  const [open, setOpen] = useState(false);
  const changes = useRuleChanges(rule.rule_id, open);
  const id = useId();
  return (
    <div className="sa-history">
      <button type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>{open ? "Hide audit trail" : "Audit trail"}</button>
      {open && <div id={id}>
        {changes.isLoading && <p className="sa-note" role="status">Loading the audit trail…</p>}
        {changes.isError && <p role="status" className="sa-error">The audit trail could not be loaded: {alertErrorText(changes.error)}</p>}
        {changes.data && <ol className="sa-audit" aria-label={`Audit trail for ${rule.ticker} ${SERVER_RULE_KINDS[rule.kind]}`}>
          {changes.data.changes.map((change) => {
            const before = asDict(change.before);
            const after = asDict(change.after);
            return <li key={change.change_id}><b>{change.action}</b> · {utcText(change.changed_at)}
              {change.before ? <> · {text(before.status)} v{text(before.version)} → {text(after.status)} v{text(after.version)}</> : <> · {text(after.status)} v{text(after.version)}</>}
              {change.action === "edit" && <> · {describeParams(rule.kind, asDict(before.params))} → {describeParams(rule.kind, asDict(after.params))}</>}</li>;
          })}
        </ol>}
      </div>}
    </div>
  );
}

function RuleRow({ rule, Heading }: { rule: ServerRule; Heading: Heading }) {
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<{ text: string; conflict: boolean } | null>(null);
  const [confirmWithdraw, setConfirmWithdraw] = useState(false);
  const name = `${rule.ticker} ${SERVER_RULE_KINDS[rule.kind]}`;
  const act = async (action: RuleAction) => {
    setBusy(true); setProblem(null); setConfirmWithdraw(false);
    try {
      await applyRuleAction(rule, action);
      await client.invalidateQueries({ queryKey: alertKeys.rules });
    } catch (failure) {
      setProblem({ text: isConflict(failure) ? "This rule changed elsewhere since it was loaded, so the change was not applied." : alertErrorText(failure), conflict: isConflict(failure) });
    } finally { setBusy(false); }
  };
  return (
    <article className={`sa-rule ${rule.status}`} aria-label={name}>
      <div className="sa-head"><Heading>{rule.ticker} · {SERVER_RULE_KINDS[rule.kind]}</Heading><span className="sa-chip">{rule.status}</span></div>
      <p>{describeParams(rule.kind, rule.params)}</p>
      <p className="sa-note">Matches filings accepted after {utcText(rule.effective_from)} · created {utcText(rule.created_at)} · updated {utcText(rule.updated_at)} · version {rule.version}</p>
      {rule.status !== "withdrawn" && <div className="sa-actions">
        {rule.status === "active"
          ? <button type="button" disabled={busy} onClick={() => void act("pause")} aria-label={`Pause ${name}`}>Pause</button>
          : <button type="button" disabled={busy} onClick={() => void act("resume")} aria-label={`Resume ${name}`}>Resume</button>}
        {confirmWithdraw
          ? <><button type="button" disabled={busy} onClick={() => void act("withdraw")} aria-label={`Confirm withdrawing ${name}`}>Confirm withdraw (final)</button>
            <button type="button" onClick={() => setConfirmWithdraw(false)}>Keep rule</button></>
          : <button type="button" disabled={busy} onClick={() => setConfirmWithdraw(true)} aria-label={`Withdraw ${name}`}>Withdraw</button>}
      </div>}
      {problem && <div role="alert" className="sa-error">{problem.text}{problem.conflict && <> <button type="button" onClick={() => { setProblem(null); void client.invalidateQueries({ queryKey: alertKeys.rules }); }}>Reload rules</button></>}</div>}
      <RuleHistory rule={rule} />
    </article>
  );
}

/** The thesis rule's checklist: a picker over the owner's saved checklists, with typed entry kept as a fallback. */
function ThesisChecklistField({ base, form, update }: { base: string; form: RuleForm; update: (patch: Partial<RuleForm>) => void }) {
  const checklists = useThesisChecklists(true);
  const choices = checklists.data ?? [];
  const picked = choices.some((choice) => choice.lineageId === form.thesisLineageId) ? form.thesisLineageId : "";
  return <>
    <label htmlFor={`${base}-thesis-pick`}>Saved thesis checklist</label>
    <select id={`${base}-thesis-pick`} value={picked} disabled={!choices.length} aria-describedby={`${base}-thesis-hint`}
      onChange={(event) => {
        const choice = choices.find((entry) => entry.lineageId === event.target.value);
        update(choice ? { thesisLineageId: choice.lineageId, ...(choice.subject ? { ticker: choice.subject } : {}) } : { thesisLineageId: "" });
      }}>
      <option value="">{checklists.isLoading ? "Loading saved checklists…" : choices.length ? "Choose a saved checklist" : "No saved checklists"}</option>
      {choices.map((choice) => <option key={choice.lineageId} value={choice.lineageId}>
        {`${choice.subject ?? "No ticker"} · saved ${utcText(choice.savedAt)}${choice.versions > 1 ? ` · ${choice.versions} versions` : ""}`}</option>)}
    </select>
    {checklists.isError && <p className="sa-note" role="status">Saved checklists could not be listed: {alertErrorText(checklists.error)}. Enter the lineage id below.{" "}
      <button type="button" onClick={() => void checklists.refetch()}>Retry</button></p>}
    {checklists.data && !choices.length && <p className="sa-note">Save a checklist from the terminal NOTE window first, or enter a lineage id below.</p>}
    <label htmlFor={`${base}-thesis`}>Or enter the lineage id by hand</label>
    <input id={`${base}-thesis`} value={form.thesisLineageId} spellCheck={false} autoComplete="off" placeholder="thesis-MSFT" aria-describedby={`${base}-thesis-hint`}
      onChange={(event) => update({ thesisLineageId: event.target.value })} />
    <p className="sa-note" id={`${base}-thesis-hint`}>Choosing a checklist also sets the ticker to the checklist's company. The newest saved version of that thesis is re-graded when a new 10-Q or 10-K for the ticker is ingested.</p>
  </>;
}

export function RuleCreateForm({ defaultTicker }: { defaultTicker: string }) {
  const client = useQueryClient();
  const [form, setForm] = useState<RuleForm>(() => emptyRuleForm(defaultTicker));
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const base = useId();
  const update = (patch: Partial<RuleForm>) => setForm((current) => ({ ...current, ...patch }));
  const toggle = (list: string[], value: string) => list.includes(value) ? list.filter((entry) => entry !== value) : [...list, value];
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const built = buildRuleDraft(form);
    if ("error" in built) { setMessage({ text: built.error, error: true }); return; }
    setBusy(true); setMessage(null);
    try {
      const rule = await createRule(built.draft);
      await client.invalidateQueries({ queryKey: alertKeys.rules });
      setMessage({ text: `Rule saved for ${rule.ticker}. It matches filings accepted after ${utcText(rule.effective_from)}.`, error: false });
    } catch (failure) {
      setMessage({ text: alertErrorText(failure), error: true });
    } finally { setBusy(false); }
  };
  return (
    <form className="sa-form" onSubmit={(event) => void submit(event)} aria-label="New server alert rule">
      <label htmlFor={`${base}-ticker`}>Ticker</label>
      <input id={`${base}-ticker`} value={form.ticker} maxLength={10} autoComplete="off" spellCheck={false}
        onChange={(event) => update({ ticker: event.target.value.toUpperCase() })} />
      <label htmlFor={`${base}-kind`}>Rule</label>
      <select id={`${base}-kind`} value={form.kind} onChange={(event) => update({ kind: event.target.value as RuleForm["kind"] })}>
        {Object.entries(SERVER_RULE_KINDS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      {form.kind === "filing" && <fieldset className="sa-fieldset"><legend>Forms</legend>
        {FILING_FORMS.map((value) => <label key={value} className="sa-check"><input type="checkbox" checked={form.forms.includes(value)}
          onChange={() => update({ forms: toggle(form.forms, value) })} />{value}</label>)}
        <label className="sa-check"><input type="checkbox" checked={form.includeAmendments} onChange={(event) => update({ includeAmendments: event.target.checked })} />Include amendments (/A)</label>
      </fieldset>}
      {form.kind === "8k_items" && <fieldset className="sa-fieldset sa-items"><legend>8-K items</legend>
        {Object.entries(EIGHT_K_ITEMS).map(([item, title]) => <label key={item} className="sa-check"><input type="checkbox" checked={form.items.includes(item)}
          onChange={() => update({ items: toggle(form.items, item) })} /><span><b className="sa-mono">{item}</b> {title}</span></label>)}
      </fieldset>}
      {form.kind === "guidance_disclosure" && <p className="sa-note">Fires on an 8-K listing Item 2.02 or 7.01. Such a filing may contain guidance; the guidance itself is not compared.</p>}
      {form.kind === "figure_revised" && <>
        <label htmlFor={`${base}-concepts`}>us-gaap concepts (optional, up to 40)</label>
        <textarea id={`${base}-concepts`} rows={2} value={form.concepts} placeholder="Revenues, NetIncomeLoss" aria-describedby={`${base}-concepts-hint`}
          onChange={(event) => update({ concepts: event.target.value })} />
        <p className="sa-note" id={`${base}-concepts-hint`}>Empty compares the 125 concepts the metrics and statements read. Both filed values and both accessions are shown; no percentage is derived.</p>
      </>}
      {form.kind === "thesis_check_changed" && <ThesisChecklistField base={base} form={form} update={update} />}
      <button type="submit" disabled={busy}>{busy ? "Saving…" : "Save server rule"}</button>
      {message && <p role={message.error ? "alert" : "status"}>{message.text}</p>}
    </form>
  );
}

export function ServerRules({ defaultTicker, heading = "h3" }: { defaultTicker: string; heading?: Heading }) {
  const ready = useServerReady();
  const rules = useServerRules(ready);
  const [showWithdrawn, setShowWithdrawn] = useState(false);
  if (!ready) return null;
  const Heading = heading;
  const visible = rules.data?.rules.filter((rule) => showWithdrawn || rule.status !== "withdrawn") ?? [];
  return (
    <section className="sa-section" aria-label="Server alert rules">
      <div className="sa-head"><Heading>Rules in your research account</Heading>
        <label className="sa-check"><input type="checkbox" checked={showWithdrawn} onChange={(event) => setShowWithdrawn(event.target.checked)} />Show withdrawn</label></div>
      <RuleCreateForm defaultTicker={defaultTicker} />
      {rules.isLoading && <p className="sa-note" role="status">Loading rules…</p>}
      {rules.isError && <div role="status" className="sa-error">Rules could not be loaded: {alertErrorText(rules.error)}{" "}
        <button type="button" onClick={() => void rules.refetch()}>Retry</button></div>}
      {rules.data && !visible.length && <p className="sa-empty">No server rules yet.</p>}
      {visible.map((rule) => <RuleRow key={rule.rule_id} rule={rule} Heading={below(heading)} />)}
    </section>
  );
}

// ---------------------------------------------------------- watchlists --

const parseTickers = (value: string): string[] => [...new Set(value.toUpperCase().split(/[\s,]+/).filter(Boolean))];

interface Draft { id: string; name: string; tickers: string; version: number | null }

function WatchlistEditor({ draft, onDone }: { draft: Draft; onDone: () => void }) {
  const client = useQueryClient();
  const [form, setForm] = useState(draft);
  const [busy, setBusy] = useState(false);
  const [conflict, setConflict] = useState(false);
  const [discarded, setDiscarded] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const base = useId();
  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true); setError(null);
    try {
      await putWatchlist(form.id, { name: form.name.trim(), tickers: parseTickers(form.tickers), version: form.version });
      await client.invalidateQueries({ queryKey: alertKeys.watchlists });
      onDone();
    } catch (failure) {
      if (isConflict(failure)) setConflict(true);
      else setError(alertErrorText(failure));
    } finally { setBusy(false); }
  };
  const reload = async () => {
    const result = await client.fetchQuery({ queryKey: alertKeys.watchlists, queryFn: ({ signal }) => fetchWatchlists(signal), staleTime: 0 });
    const latest = result.watchlists.find((entry) => entry.watchlist_id === form.id);
    setDiscarded(`${form.name} · ${parseTickers(form.tickers).join(", ") || "no tickers"}`);
    if (latest) setForm({ id: latest.watchlist_id, name: latest.name, tickers: latest.tickers.join(", "), version: latest.version });
    setConflict(false);
  };
  return (
    <form className="sa-form" onSubmit={(event) => void save(event)} aria-label={`Edit watchlist ${draft.name || "new"}`}>
      <label htmlFor={`${base}-name`}>Name</label>
      <input id={`${base}-name`} value={form.name} maxLength={80} required onChange={(event) => setForm({ ...form, name: event.target.value })} />
      <label htmlFor={`${base}-tickers`}>Tickers (comma or space separated, up to 200)</label>
      <textarea id={`${base}-tickers`} rows={2} value={form.tickers} onChange={(event) => setForm({ ...form, tickers: event.target.value })} />
      {conflict && <div role="alert" className="sa-error">This watchlist was changed elsewhere after you opened it, so your edit was not saved.
        Reload it to see the latest version, then apply your edit again. <button type="button" onClick={() => void reload()}>Reload watchlist</button></div>}
      {discarded && <p className="sa-note" role="status">Reloaded version {form.version}. Your unsaved edit was: {discarded}</p>}
      {error && <p role="alert">{error}</p>}
      <div className="sa-actions"><button type="submit" disabled={busy || conflict}>{busy ? "Saving…" : "Save watchlist"}</button>
        <button type="button" onClick={onDone}>Cancel</button></div>
    </form>
  );
}

export function ServerWatchlists({ heading = "h3" }: { heading?: Heading }) {
  const ready = useServerReady();
  const watchlists = useServerWatchlists(ready);
  const [editing, setEditing] = useState<Draft | null>(null);
  if (!ready) return null;
  const Heading = heading;
  const Item = below(heading);
  const edit = (list: ServerWatchlist) => setEditing({ id: list.watchlist_id, name: list.name, tickers: list.tickers.join(", "), version: list.version });
  return (
    <section className="sa-section" aria-label="Server watchlists">
      <div className="sa-head"><Heading>Watchlists in your research account</Heading>
        {!editing && <button type="button" onClick={() => setEditing({ id: crypto.randomUUID(), name: "", tickers: "", version: null })}>New watchlist</button>}</div>
      {watchlists.isLoading && <p className="sa-note" role="status">Loading watchlists…</p>}
      {watchlists.isError && <div role="status" className="sa-error">Watchlists could not be loaded: {alertErrorText(watchlists.error)}</div>}
      {editing && <WatchlistEditor key={`${editing.id}:${editing.version}`} draft={editing} onDone={() => setEditing(null)} />}
      {watchlists.data && !watchlists.data.watchlists.length && !editing && <p className="sa-empty">No server watchlists yet.</p>}
      {watchlists.data?.watchlists.map((list) => (
        <article key={list.watchlist_id} className="sa-rule" aria-label={`Watchlist ${list.name}`}>
          <div className="sa-head"><Item className="sa-sub">{list.name}</Item>
            <button type="button" onClick={() => edit(list)} aria-label={`Edit watchlist ${list.name}`}>Edit</button></div>
          <p className="sa-mono">{list.tickers.join(", ") || "No tickers"}</p>
          <p className="sa-note">Version {list.version} · updated {utcText(list.updated_at)}</p>
        </article>
      ))}
    </section>
  );
}

// ----------------------------------------------------- move local rules --

export function MoveLocalRules({ synthetic }: { synthetic: boolean | undefined }) {
  const ready = useServerReady();
  const client = useQueryClient();
  const local = useAlertStore((state) => state.rules);
  const [busy, setBusy] = useState(false);
  const [report, setReport] = useState<string[] | null>(null);
  if (!ready || synthetic === undefined) return null;
  const mine = local.filter((rule) => rule.synthetic === synthetic);
  if (!mine.length) return null;
  const move = async () => {
    setBusy(true); setReport(null);
    try {
      const server = await client.fetchQuery({ queryKey: alertKeys.rules, queryFn: ({ signal }) => fetchRules(signal), staleTime: 0 });
      const plan = planMove(mine, server.rules, synthetic);
      const result = await executeMove(plan, createRule);
      await client.invalidateQueries({ queryKey: alertKeys.rules });
      setReport([
        `${result.created.length} rule${result.created.length === 1 ? "" : "s"} created in your research account${result.created.length ? ` (${result.created.join(", ")})` : ""}.`,
        ...(plan.existing.length ? [`${plan.existing.length} already in the account: ${plan.existing.map((rule) => rule.ticker).join(", ")}.`] : []),
        ...plan.unsupported.map(({ local: rule, reason }) => `${rule.ticker}: ${reason}`),
        ...result.failed.map(({ ticker, message }) => `${ticker} was not moved: ${message}`),
        "Your browser rules are unchanged. Remove them below when you no longer want the in-browser checks.",
      ]);
    } catch (failure) {
      setReport([`Nothing was moved: ${alertErrorText(failure)}`]);
    } finally { setBusy(false); }
  };
  return (
    <div className="sa-move">
      <button type="button" disabled={busy} onClick={() => void move()}>{busy ? "Moving rules…" : "Move my rules to my research account"}</button>
      <p className="sa-note">Creates a server filing rule (8-K, 10-Q and 10-K) for each active “Newly observed filings” rule in this browser. Other browser rule types have no server equivalent and stay here.</p>
      {report && <ul role="status" className="sa-report">{report.map((line) => <li key={line}>{line}</li>)}</ul>}
    </div>
  );
}
