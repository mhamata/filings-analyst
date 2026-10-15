// N · News & filings feed (prototype R.N) for the window's issuer:
//   Filings  registered SEC filings (/api/watchlist/feed?tickers=); a filing
//            opens in CF when its text is indexed;
//   News     company headlines with their source tier (official, press,
//            community) from /api/companies/{t}/activity/news;
//   Events   8-K items from /api/companies/{t}/activity/events.
// Analyst actions are not offered (no licensed source, and they sit close to
// advice language). Macro releases live in the ECO window.
import type { ReactElement } from "react";

import type { ActivityOut } from "../../features/activity/models";
import { useActivity } from "../../features/activity/useActivity";
import { useWorkspaceQuery } from "../../features/documents/queries";
import { safeSourceUrl } from "../../features/documents/SourceLink";
import type { WatchlistFeedOut } from "../../features/watchlist/models";
import { useWindowScope } from "../WindowScope";
import { openTargetInTerminal } from "./openSource";
import { Empty, Failure, Loading, Seg, sameIssuer, stamp } from "./waKit";

type Kind = "filings" | "news" | "events";
const KINDS = [["filings", "Filings"], ["news", "Company news"], ["events", "8-K events"]] as const;
export const ANALYST_NOTE = "Analyst actions are not offered: no licensed analyst source is connected, and rating changes sit close to investment advice.";
const TIER_LABEL: Record<string, string> = { official: "Official", press: "Press", community: "Community" };

function SourceLinkOut({ url, label }: { url: string | null | undefined; label: string }) {
  const safe = safeSourceUrl(url);
  return safe ? <a href={safe} target="_blank" rel="noopener noreferrer">{label} ↗</a> : null;
}

function Filings({ issuer }: { issuer: string }) {
  const query = useWorkspaceQuery<WatchlistFeedOut>(`/api/watchlist/feed?${new URLSearchParams({ tickers: issuer })}`);
  const data = query.data;
  if (query.isLoading) return <Loading what={`${issuer} filings`} />;
  if (query.isError || !data) return <Failure what={`${issuer} filings`} error={query.error} onRetry={() => void query.refetch()} />;
  if (data.availability === "unavailable") return <Empty title="The filing feed is unavailable.">{data.message}</Empty>;
  const rows = data.filings.filter((filing) => sameIssuer(filing.ticker, issuer) || filing.tickers.some((ticker) => sameIssuer(ticker, issuer)));
  return <>
    {!rows.length ? <Empty title={`No registered filings for ${issuer} in this feed.`}>{data.message}</Empty>
      : <ul className="wa-list wa-feed">{rows.map((filing) => <li key={filing.accession}>
        <span className="form">{filing.form}</span>
        <span className="ttl">{filing.title}</span>
        <time className="when" dateTime={filing.filing_date}>{filing.filing_date}</time>
        <span className="meta">
          {filing.indexed ? <button type="button" className="wa-btn" aria-label={`Open ${filing.ticker} ${filing.form} filed ${filing.filing_date} in CF`} onClick={() => openTargetInTerminal({ ticker: filing.ticker, accession: filing.accession, form: filing.form })}>Open in CF</button>
            : <span className="wa-note">not indexed</span>}
          <span className="wa-note">{filing.freshness || "Freshness unmeasured"}</span>
          <SourceLinkOut url={filing.source_url} label="SEC" />
        </span>
      </li>)}</ul>}
    <p className="wa-note">{data.source} · checked {stamp(data.checked_at)}{data.more_available ? " · older filings are outside this feed" : ""}</p>
  </>;
}

function activityState(query: ReturnType<typeof useActivity>, issuer: string, what: string): ReactElement | ActivityOut {
  if (query.isLoading) return <Loading what={`${issuer} ${what}`} />;
  if (query.isError || !query.data) return <Failure what={`${issuer} ${what}`} error={query.error} onRetry={() => void query.refetch()} />;
  if (query.data.availability === "unavailable") return <Empty title={`${what[0].toUpperCase()}${what.slice(1)} unavailable.`}>{query.data.message}</Empty>;
  return query.data;
}

const isActivity = (value: ReactElement | ActivityOut): value is ActivityOut => "kind" in value && "checked_at" in value;

function News({ issuer }: { issuer: string }) {
  const result = activityState(useActivity(issuer, "news"), issuer, "company news");
  if (!isActivity(result)) return result;
  return <>
    {!result.news.length ? <Empty title={`No company news for ${issuer} from the connected sources.`}>{result.message}</Empty>
      : <ul className="wa-list wa-feed">{result.news.map((item) => <li key={item.id}>
        <span className="form">{TIER_LABEL[item.source_tier] ?? item.source_tier}</span>
        <span className="ttl">{item.title}</span>
        <time className="when" dateTime={item.published_at}>{stamp(item.published_at)}</time>
        <span className="meta"><span className="wa-note">{item.publisher}</span><span className="wa-pill" title={item.classification_note}>{item.category}</span><SourceLinkOut url={item.url} label="Source" /></span>
      </li>)}</ul>}
    <p className="wa-note">{result.source} · checked {stamp(result.checked_at)} · {result.coverage_note}</p>
  </>;
}

function Events({ issuer }: { issuer: string }) {
  const result = activityState(useActivity(issuer, "events"), issuer, "8-K events");
  if (!isActivity(result)) return result;
  return <>
    {!result.events.length ? <Empty title={`No 8-K events for ${issuer} in the filings read.`}>{result.message}</Empty>
      : <ul className="wa-list wa-feed">{result.events.map((event) => <li key={event.id}>
        <span className="form">{event.form}</span>
        <span className="ttl">{event.title}{event.items.length ? ` · ${event.items.map((item) => `${item.code} ${item.label}`).join("; ")}` : ""}</span>
        <time className="when" dateTime={event.filing_date}>{event.filing_date}</time>
        <span className="meta">
          {event.can_read ? <button type="button" className="wa-btn" onClick={() => openTargetInTerminal({ ticker: issuer, accession: event.accession, form: event.form })}>Open in CF</button> : <span className="wa-note">not indexed</span>}
          <SourceLinkOut url={event.source_url} label="SEC" />
        </span>
      </li>)}</ul>}
    <p className="wa-note">{result.source} · {result.filings_read} filings read · checked {stamp(result.checked_at)}</p>
  </>;
}

export function NWindow() {
  const { issuer, st, setSt } = useWindowScope();
  const kind: Kind = KINDS.some(([key]) => key === st.k) ? st.k as Kind : "filings";
  return <div className="wa wa-n">
    <Seg label="Feed" value={kind} options={KINDS} onChange={(value) => setSt({ k: value })} />
    {kind === "filings" ? <Filings issuer={issuer} /> : kind === "news" ? <News issuer={issuer} /> : <Events issuer={issuer} />}
    <p className="wa-note">{ANALYST_NOTE} Macro releases are in the ECO window.</p>
  </div>;
}
