import { useId, useRef, useState } from "react";
import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { openDocument } from "../documents/state";
import { safeSource } from "../charts/models";
import { useHeadlineBookmarks } from "./bookmarks";
import type { ActivityKind, InsiderTransaction, NewsItem } from "./models";
import { useActivity } from "./useActivity";
import "./activity.css";

const number = (value: number | null) => value === null ? "Unknown" : value.toLocaleString("en-US", { maximumFractionDigits: 4 });
const timestamp = (value: string) => new Date(value).toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" }) + " ET";
const names: Record<ActivityKind, string> = { news: "News", events: "Events", insiders: "Insiders" };

function SourceLink({ url, label = "Open source ↗" }: { url: string | null; label?: string }) {
  const href = safeSource(url);
  return href ? <a href={href} target="_blank" rel="noopener noreferrer">{label}</a> : null;
}

function checkHeadline(item: NewsItem) {
  useAppStore.getState().setTicker(item.ticker);
  useAppStore.getState().setWorkTab("ask");
  useChatStore.getState().setMobile("work");
  void useChatStore.getState().ask(`Check this external headline against ${item.ticker}'s filed disclosures: ${JSON.stringify(item.title)}. Identify what the filings support, contradict or leave unknown. Treat the headline as an unverified claim, not as evidence.`);
}

function Headline({ item, synthetic }: { item: NewsItem; synthetic: boolean }) {
  const bookmark = useHeadlineBookmarks();
  const streaming = useChatStore((state) => state.streaming);
  const pinned = bookmark.bookmarks.some((value) => value.item.id === item.id && value.item.ticker === item.ticker && value.synthetic === synthetic);
  return <article className="activity-headline" aria-label={item.title}>
    <time dateTime={item.published_at}>{timestamp(item.published_at)}</time><h4>{safeSource(item.url) ? <a href={safeSource(item.url)} target="_blank" rel="noopener noreferrer">{item.title}</a> : item.title}</h4>
    <p className="activity-meta">{item.publisher} <span className="badge">{synthetic ? "Demo · " : ""}{item.source_tier}</span> <span title={item.classification_note}>{item.category}</span></p>
    <div className="activity-actions"><button type="button" disabled={streaming} onClick={() => checkHeadline(item)}>Check against filings</button><button type="button" aria-pressed={pinned} onClick={() => bookmark.toggle(item, synthetic)}>{pinned ? "Unpin headline" : "Pin headline"}</button></div>
  </article>;
}

// Charts reuse the full filed transaction, including joint owners and footnotes.
export function Transaction({ item }: { item: InsiderTransaction }) {
  return <article className="activity-transaction" aria-label={`${item.transaction_type} filed ${item.filing_date}`}>
    <header><strong>{item.transaction_type} <span className="badge">{item.code ?? "Code unknown"}</span></strong><time>{item.transaction_date ?? "Transaction date unknown"}</time></header>
    <p>{item.owners.map((owner) => `${owner.name}${owner.officer_title || owner.roles.length ? ` · ${owner.officer_title ?? owner.roles.join(", ")}` : ""}`).join("; ")}</p>
    <p className="activity-meta">{item.security_title ?? "Security title unknown"} · {item.security_type === "derivative" ? "Derivative security" : "Non-derivative security"} · {item.acquired_disposed === "A" ? "Acquired" : item.acquired_disposed === "D" ? "Disposed" : "Direction unknown"}</p>
    <dl className="activity-transaction-values"><div><dt>Shares / units</dt><dd>{number(item.shares)}</dd></div><div><dt>Filed price</dt><dd>{number(item.price)}</dd></div><div><dt>Shares × price</dt><dd>{number(item.value)}</dd></div></dl>
    <details><summary>Filing, ownership & footnotes</summary><p>{item.form} filed {item.filing_date} · {item.accession}</p><p>{item.data_note}</p><p>{item.ownership === "D" ? "Direct ownership" : item.ownership === "I" ? "Indirect ownership" : "Ownership form unknown"} · Holdings after transaction: {number(item.shares_after)}</p>
      {item.security_type === "derivative" && <p>Exercise/conversion price: {number(item.exercise_price)} · Underlying: {item.underlying_security ?? "Unknown"} · Underlying shares: {number(item.underlying_shares)}</p>}
      {item.footnotes.length ? <ul>{item.footnotes.map((note, index) => <li key={index}>{note}</li>)}</ul> : <p>No transaction footnotes were supplied.</p>}
      {item.source_fetched_at && <p>Document retrieved {timestamp(item.source_fetched_at)}</p>}<SourceLink url={item.source_url} label="Original Form 4 ↗" />
    </details>
  </article>;
}

export function CompanyActivity({ ticker }: { ticker: string }) {
  const [kind, setKind] = useState<ActivityKind>("news");
  const [filter, setFilter] = useState<"all" | NewsItem["category"]>("all");
  const [savedOnly, setSavedOnly] = useState(false);
  const [code, setCode] = useState("all");
  const tablist = useRef<HTMLDivElement>(null);
  const id = useId();
  const query = useActivity(ticker, kind);
  const bookmarks = useHeadlineBookmarks();
  const data = !query.isError && !query.isLoading && query.data?.availability !== "unavailable" ? query.data : undefined;
  const saved = bookmarks.bookmarks.filter((value) => value.item.ticker === ticker && value.synthetic === query.runtimeSynthetic);
  const headlines = (savedOnly ? saved.map((value) => value.item) : data?.news ?? []).filter((item) => filter === "all" || item.category === filter);
  const transactions = (data?.transactions ?? []).filter((item) => code === "all" || item.code === code);
  return <section className="company-activity" aria-label={`${ticker} company activity`}>
    <div className="activity-title"><span className="eyebrow">COMPANY ACTIVITY</span><div ref={tablist} role="tablist" aria-label="Company activity" onKeyDown={(event) => {
      const order: ActivityKind[] = ["news", "events", "insiders"];
      const next = event.key === "ArrowRight" ? (order.indexOf(kind) + 1) % 3 : event.key === "ArrowLeft" ? (order.indexOf(kind) + 2) % 3 : event.key === "Home" ? 0 : event.key === "End" ? 2 : null;
      if (next === null) return;
      event.preventDefault(); setKind(order[next]); tablist.current?.querySelectorAll<HTMLButtonElement>("button")[next].focus();
    }}>{(["news", "events", "insiders"] as const).map((item) => <button key={item} type="button" role="tab" id={`${id}-${item}`} aria-selected={kind === item} aria-controls={`${id}-panel`} tabIndex={kind === item ? 0 : -1} onClick={() => setKind(item)}>{names[item]}</button>)}</div></div>
    <div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-${kind}`}>
      {kind === "news" && <div className="activity-filters"><div role="group" aria-label="Headline topic">{(["all", "company", "regulatory", "community"] as const).map((item) => <button key={item} type="button" aria-pressed={filter === item} onClick={() => setFilter(item)}>{item[0].toUpperCase() + item.slice(1)}</button>)}</div><label><input type="checkbox" checked={savedOnly} onChange={(event) => setSavedOnly(event.target.checked)} />Pinned headlines ({saved.length})</label></div>}
      {kind === "insiders" && <label className="activity-code-filter">Transaction code<select value={code} onChange={(event) => setCode(event.target.value)}><option value="all">All codes</option><option value="P">P · Purchases</option><option value="S">S · Sales</option><option value="A">A · Grants / awards</option><option value="M">M · Exercises / conversions</option><option value="F">F · Withholding</option></select></label>}
      {query.isError || query.data?.availability === "unavailable" ? <div className="activity-empty" role="alert"><p>{query.error?.message ?? query.data?.message ?? "Activity source is unavailable."}</p><button type="button" onClick={() => void query.refetch()}>Retry {names[kind].toLowerCase()}</button></div> : query.isLoading ? <p role="status" className="activity-empty">Loading {names[kind].toLowerCase()} sources.</p> : !data ? <p role="status">Waiting for the workspace data mode.</p> : <details className="activity-provenance"><summary><strong>{data.is_synthetic ? "DEMO · SYNTHETIC" : data.source}</strong> · source details</summary><p>Checked {timestamp(data.checked_at)}</p><p>{data.message}</p><p>{data.coverage_note}</p><SourceLink url={data.source_url} label={kind === "insiders" ? "All ownership filings on EDGAR ↗" : "Provider feed ↗"} /></details>}
      {data?.availability === "degraded" && <p className="activity-notice">{data.message}</p>}
      {kind === "news" && bookmarks.error && <p role="alert" className="activity-notice">{bookmarks.error} <button type="button" onClick={bookmarks.retry}>Retry bookmark save</button></p>}
      {kind === "news" && (data || savedOnly) && <><p className="activity-note">{savedOnly ? "Pinned in this browser · " : ""}External headline context. Topic filters use headline keywords; claims are checked against filings only when you ask.</p>{headlines.length ? headlines.map((item) => <Headline key={item.id} item={item} synthetic={query.runtimeSynthetic ?? false} />) : <p className="activity-empty">{savedOnly ? "No pinned headlines match this company, mode and filter." : "No provider headlines match this filter."}</p>}</>}
      {kind === "events" && data && (data.events.length ? <div className="activity-events">{data.events.map((event) => <article key={event.id} aria-label={`${event.form} filed ${event.filing_date}`}><header><span className="badge">{event.form}</span><time>{event.filing_date}</time></header><h4>{event.title}</h4>{event.items.length > 0 && <ul>{event.items.map((item) => <li key={item.code}>Item {item.code} · {item.label}</li>)}</ul>}<div className="activity-actions">{event.can_read && <button type="button" onClick={() => openDocument({ ticker, accession: event.accession, form: event.form })}>Read exact filing</button>}<SourceLink url={event.source_url} label="SEC filing ↗" />{!event.can_read && <span className="activity-note">Not indexed for the reader</span>}</div></article>)}</div> : <p className="activity-empty">No matching registered filing events were found.</p>)}
      {kind === "insiders" && data && <><p className="activity-note">{data.filings_read} {data.is_synthetic ? "synthetic" : "selected"} filings · {data.transactions.length} transactions. Partial coverage; no net-buying or selling total. {data.is_synthetic ? "" : "Currency is not declared in Form 4 XML; numeric prices are shown as filed."}</p>{transactions.length ? transactions.map((item) => <Transaction key={item.id} item={item} />) : <p className="activity-empty">No transactions match this code in the selected filings.</p>}</>}
      {data?.more_available && <p className="activity-note">More records exist outside this bounded view. Open the source for additional coverage.</p>}
    </div>
  </section>;
}
