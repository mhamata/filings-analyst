import { useState } from "react";
import { useWorkspaceQuery } from "../documents/queries";
import { openDocument } from "../documents/state";
import { SourceLink } from "../documents/SourceLink";
import type { FilingSearchHit } from "../documents/models";
import "./economic-mentions.css";

export interface EconomicMentionsOut {
  topic: string;
  tickers: string[];
  query: string;
  mentions: FilingSearchHit[];
  source: string;
  is_synthetic: boolean;
  availability: "healthy" | "degraded" | "unavailable";
  checked_at: string;
  message: string;
  coverage_note: string;
  missing_tickers: string[];
  more_available: boolean;
}

const topics = new Set(["rates", "inflation", "consumer", "employment", "manufacturing", "gdp"]);

function MentionResults({ topic, tickers }: { topic: string; tickers: string[] }) {
  const symbols = [...new Set(tickers)].sort().slice(0, 20);
  const query = useWorkspaceQuery<EconomicMentionsOut>(`/api/calendar/economic/mentions?${new URLSearchParams({ topic, tickers: symbols.join(",") })}`, symbols.length > 0);
  const data = !query.isError && query.data?.topic === topic && query.data.tickers.join(",") === symbols.join(",") ? query.data : null;
  if (!symbols.length) return <p>Select companies to find matching filing passages.</p>;
  if (query.isLoading) return <p role="status">Checking indexed filing wording…</p>;
  if (query.isError || data?.availability === "unavailable") return <div role="alert"><p>{query.error instanceof Error ? query.error.message : data?.message ?? "Filing mentions are unavailable."}</p><button type="button" onClick={() => void query.refetch()}>Retry filing mentions</button></div>;
  if (!data) return <p role="status">Waiting for the selected topic and companies.</p>;
  return <div className="economic-mention-results"><p>{data.message}</p>
    {data.mentions.length ? data.mentions.map((hit) => <article key={`${hit.filing.ticker}-${hit.chunk_id}`} aria-label={`${hit.filing.ticker} filing mention`}><header><strong>{hit.filing.ticker}</strong><span>{hit.filing.form} · SEC filed {hit.filing.filing_date}</span></header><p>{hit.section_title}</p><blockquote>{hit.snippet}</blockquote>
      <div className="economic-mention-actions"><button type="button" onClick={() => openDocument({ ticker: hit.filing.ticker, accession: hit.filing.accession, documentId: hit.filing.document_id, chunkId: hit.chunk_id, form: hit.filing.form })}>Read matching passage</button><SourceLink url={hit.filing.source_url} /></div>
    </article>) : <p role="status">No matching wording was found in this bounded source selection. This does not establish absence of exposure.</p>}
    {data.missing_tickers.length > 0 && <p>No matching passage in this view: {data.missing_tickers.join(", ")}</p>}
    <details><summary>Keywords and filing coverage</summary><p>Search wording: {data.query}</p><p>{data.coverage_note}</p>{data.more_available && <p>More matching passages exist beyond the two-per-company display.</p>}<p>{data.source} · Checked {data.checked_at}</p></details>
  </div>;
}

export function EconomicFilingMentions({ topic, tickers }: { topic: string; tickers: string[] }) {
  const [opened, setOpened] = useState(false);
  if (!topics.has(topic)) return null;
  return <details className="economic-filing-mentions" onToggle={(event) => setOpened(event.currentTarget.open)}><summary>Filing mentions · {topic === "gdp" ? "economic growth" : topic}</summary>
    <p>Find keyword matches in selected companies’ indexed filings. A mention is not a verified exposure or prediction.</p>
    {opened && <MentionResults topic={topic} tickers={tickers} />}
  </details>;
}
