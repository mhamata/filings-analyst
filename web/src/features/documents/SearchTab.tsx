import { useEffect, type FormEvent } from "react";
import { useAppStore } from "../../state/store";
import { useFilingSearch } from "./queries";
import { openDocument, useSearchStore, type SearchScope } from "./state";
import { SourceLink } from "./SourceLink";
import { PassageActions, searchCitation } from "./PassageActions";
import { LiteralHighlights, literalQueryTerms } from "./LiteralHighlights";
import { searchResponseMatches, searchScopeIdentity } from "./searchScope";
import "./documents.css";

export function SearchTab() {
  const { ticker, watchlist } = useAppStore();
  const { text, query, scope, form, item, offset: savedOffset, scopeIdentity } = useSearchStore();
  const tickers = scope === "all" ? null : scope === "watchlist" ? watchlist : [ticker];
  const currentScope = searchScopeIdentity(scope, tickers);
  // Apply the reset before querying or rendering: an effect alone would issue
  // one request for the new company at the old company's page offset.
  const offset = scopeIdentity === currentScope ? savedOffset : 0;
  useEffect(() => {
    if (scopeIdentity !== currentScope) useSearchStore.setState({ scopeIdentity: currentScope, offset: 0 });
  }, [currentScope, scopeIdentity]);
  const search = useFilingSearch(query, tickers, form, item, offset);
  const data = !search.isError && search.data && searchResponseMatches(search.data, query, tickers, form, item, offset) ? search.data : undefined;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    useSearchStore.setState({ query: text.trim(), offset: 0 });
  };
  return <div className="document-view search-view">
    <div className="workspace-heading"><div><span className="eyebrow">Filing library</span><h2>Search the disclosures</h2></div><span className="badge">Passages · no question used</span></div>
    <p className="muted">Find words and phrases in indexed filings. Open a result to read it in its original company and filing.</p>
    <form onSubmit={submit} className="filing-search-form">
      <label className="search-query">Words or phrase<input type="search" maxLength={300} value={text} onChange={(event) => useSearchStore.setState({ text: event.target.value })} placeholder="e.g. tariffs or supply chain" /></label>
      <button type="submit" disabled={!text.trim()}>Search filings</button>
      <div className="document-controls">
        <label>Companies<select value={scope} onChange={(event) => useSearchStore.setState({ scope: event.target.value as SearchScope, offset: 0 })}><option value="company">{ticker}</option><option value="watchlist">Watchlist ({watchlist.length})</option><option value="all">All indexed companies</option></select></label>
        <label>Form<select value={form} onChange={(event) => useSearchStore.setState({ form: event.target.value, item: "", offset: 0 })}><option value="">All forms</option><option>10-K</option><option>10-Q</option><option>8-K</option></select></label>
        <label>Item<input aria-label="Search Item" value={item} maxLength={30} onChange={(event) => useSearchStore.setState({ item: event.target.value.replace(/[^a-zA-Z0-9.-]/g, "").toUpperCase(), offset: 0 })} placeholder="Any (e.g. 1A)" /></label>
      </div>
    </form>
    {!query ? <div className="document-empty">Search risk factors, products, markets, and other disclosures. Results contain the filing’s own text.</div>
      : search.isLoading ? <p role="status">Searching indexed passages…</p>
      : search.isError ? <div role="alert" className="document-empty"><p>{search.error instanceof Error ? search.error.message : "Search is unavailable."}</p><button onClick={() => void search.refetch()}>Retry search</button></div>
      : data && <>
        <p role="status" className="source-note">{data.is_synthetic ? "Synthetic demo passages. " : "Indexed filing passages. "}{data.message}</p>
        {!data.results.length && <div className="document-empty">No passages match in this scope. Widen the scope or the form filter.</div>}
        <div className="search-results">{data.results.map((hit) => <article key={`${hit.filing.accession}-${hit.chunk_id}`} className="search-result">
          <div className="document-meta"><span className="chip">{hit.filing.ticker}</span><strong>{hit.filing.form} · {hit.section_title || hit.section_label}</strong><time>{hit.filing.filing_date}</time></div>
          <p><LiteralHighlights text={hit.snippet} terms={literalQueryTerms(query)} /></p>
          <div className="document-controls"><button onClick={() => openDocument({ ticker: hit.filing.ticker, accession: hit.filing.accession, documentId: hit.filing.document_id, item: hit.section_label, chunkId: hit.chunk_id })}>Read passage in filing</button><SourceLink url={hit.filing.source_url} /></div>
          <small className="muted">{hit.filing.company} · {hit.filing.accession}</small>
          <PassageActions citation={searchCitation(hit)} synthetic={data.is_synthetic} />
        </article>)}</div>
        {(offset > 0 || data.has_more) && <div className="document-controls pagination"><button disabled={!offset} onClick={() => useSearchStore.setState({ offset: Math.max(0, offset - data.limit) })}>Previous results</button><span>Results {offset + (data.results.length ? 1 : 0)}–{offset + data.results.length}</span><button disabled={!data.has_more} onClick={() => useSearchStore.setState({ offset: offset + data.limit })}>Next results</button></div>}
      </>}
    {query && !search.isLoading && !search.isError && !data && <p role="status">Waiting for results matching this search. <button type="button" onClick={() => void search.refetch()}>Retry current search</button></p>}
  </div>;
}
