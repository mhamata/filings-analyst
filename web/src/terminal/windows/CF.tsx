// CF · Filings & sources (prototype R.CF). Three views of one issuer:
//   Reader   the existing document reader (DocumentTab) bound to the single
//            documents target (D8), with its in-filing find, Item jump,
//            passage highlight and the 10-K Item 1A comparison it already has;
//   Index    indexed filings from the filing database (readable here) and the
//            SEC EDGAR recent-filings list (read here when indexed);
//   Changes  the filing-wording comparison in a chosen scope (10-K risk
//            factors, 10-K MD&A, or a 10-Q's risk factors against its previous
//            disclosure), labelled with that scope's exact limits.
// openCitationInTerminal / openTargetInTerminal (openSource.ts) set the target
// and open this window; the reader then scrolls to and marks the passage.
import { useEffect, useRef } from "react";

import { useFeed, useFilings } from "../../api/queries";
import type { FilingRow } from "../../api/models";
import { ChangeCard, readSectionLabel } from "../../features/changes/ChangesTab";
import {
  CHANGE_SCOPE_IDS, CHANGE_SCOPES, DEFAULT_CHANGE_SCOPE, isChangeScopeId, matchesScope, notRepeatedNote, rowLabels, sectionOf,
  type ChangeScopeId, type ChangesOut,
} from "../../features/changes/models";
import { useChanges } from "../../features/changes/useChanges";
import { DocumentTab } from "../../features/documents/DocumentTab";
import { safeSourceUrl } from "../../features/documents/SourceLink";
import { useDocumentStore } from "../../features/documents/state";
import { useWindowScope } from "../WindowScope";
import { CoverageSourceNote, FilingCoverageState, useFilingCoverage } from "./cfCoverage";
import { openTargetInTerminal } from "./openSource";
import { Empty, Failure, Loading, Seg, sameIssuer } from "./waKit";

type View = "reader" | "index" | "changes";
const VIEWS = [["reader", "Reader"], ["index", "Filing index"], ["changes", "Filing changes"]] as const;
const SCOPE_OPTIONS = CHANGE_SCOPE_IDS.map((id) => [id, CHANGE_SCOPES[id].label] as const);
/** Each scope's note says what is and is not compared (shown above the result). */
export const CHANGES_SCOPE: Record<ChangeScopeId, string> = {
  "10-K-1A": CHANGE_SCOPES["10-K-1A"].note, "10-K-7": CHANGE_SCOPES["10-K-7"].note, "10-Q-1A": CHANGE_SCOPES["10-Q-1A"].note,
};

/** Keep the single reader on this window's issuer. Only an issuer change (or
 *  a first mount on a target for another company) resets it to the latest
 *  10-K; a citation already pins CF to its own issuer, so it is kept. */
function useReaderIssuer(issuer: string): boolean {
  const target = useDocumentStore((state) => state.target);
  const synced = useRef<string | null>(null);
  const matches = Boolean(target && sameIssuer(target.ticker, issuer));
  useEffect(() => {
    if (synced.current === issuer) return;
    synced.current = issuer;
    const current = useDocumentStore.getState().target;
    if (!current || !sameIssuer(current.ticker, issuer)) useDocumentStore.getState().setTarget({ ticker: issuer, form: "10-K" });
  }, [issuer]);
  return matches || synced.current === issuer;
}

function Reader({ issuer }: { issuer: string }) {
  const ready = useReaderIssuer(issuer);
  if (!ready) return <Loading what={`${issuer}'s latest 10-K`} />;
  return <DocumentTab />;
}

function readable(row: FilingRow, issuer: string): boolean {
  return Boolean(row.accession) && (!row.ticker || sameIssuer(row.ticker, issuer));
}

function FilingIndex({ issuer, onRead }: { issuer: string; onRead: () => void }) {
  const indexed = useFeed(issuer);
  const coverage = useFilingCoverage(issuer);
  const edgar = useFilings(issuer);
  // The demo feed is not scoped by ticker; keep only this issuer's rows.
  const indexedRows = (indexed.data?.filings ?? []).filter((row) => readable(row, issuer));
  // Readable when the indexed feed lists it or the coverage row says the corpus
  // indexed it (the feed is a recent window; coverage covers every registered filing).
  const indexedSet = new Set([...indexedRows.map((row) => row.accession),
    ...(coverage.data?.filings ?? []).filter((filing) => filing.state === "indexed").map((filing) => filing.accession)]);
  const read = (row: FilingRow) => {
    if (!row.accession) return;
    openTargetInTerminal({ ticker: issuer, accession: row.accession, form: row.form });
    onRead();
  };
  const rowView = (row: FilingRow, canRead: boolean) => {
    const url = safeSourceUrl(row.url);
    return <li key={`${row.accession ?? row.title}-${row.form}`}>
      <span className="form">{row.form}</span>
      <span className="ttl">{row.title || row.what || "Filing"}</span>
      <span className="when">{row.filed ?? row.date ?? row.when ?? "date unavailable"}</span>
      <span className="acts">
        {canRead ? <button type="button" className="wa-btn" aria-label={`Read ${issuer} ${row.form} ${row.accession}`} onClick={() => read(row)}>Read</button> : <span className="wa-note">not indexed</span>}
        {row.accession && <span className="wa-note mono">{row.accession}</span>}
        {url && <a href={url} target="_blank" rel="noopener noreferrer">SEC ↗</a>}
        {row.freshness && <span className="wa-note">{row.freshness}</span>}
        <FilingCoverageState lookup={coverage} accession={row.accession} form={row.form} />
      </span>
    </li>;
  };
  return <div className="wa">
    <span className="wa-h">Indexed in the corpus · readable here</span>
    <CoverageSourceNote lookup={coverage} />
    {indexed.isLoading ? <Loading what="indexed filings" />
      : indexed.isError ? <Failure what="Indexed filings" error={indexed.error} onRetry={() => void indexed.refetch()} />
      : indexed.data?.availability === "unavailable" ? <Empty title="The indexed-filing feed is unavailable.">{indexed.data.message}</Empty>
      : !indexedRows.length ? <Empty title={`No indexed filings for ${issuer}.`}>The reader needs indexed filing text; the SEC list below still links to each original.</Empty>
      : <ul className="wa-list">{indexedRows.map((row) => rowView(row, true))}</ul>}
    {indexed.data && <p className="wa-note">{indexed.data.source}</p>}
    <span className="wa-h">SEC EDGAR recent filings</span>
    {edgar.isLoading ? <Loading what="SEC filing list" />
      : edgar.isError ? <Failure what="SEC filing list" error={edgar.error} onRetry={() => void edgar.refetch()} />
      : edgar.data?.availability === "unavailable" ? <Empty title="The SEC filing list is unavailable.">{edgar.data.message}</Empty>
      : !edgar.data?.filings.length ? <Empty title={`No recent SEC filings listed for ${issuer}.`} />
      : <ul className="wa-list">{edgar.data.filings.map((row) => rowView(row, Boolean(row.accession && indexedSet.has(row.accession))))}</ul>}
    {edgar.data && <p className="wa-note">{edgar.data.source}</p>}
  </div>;
}

/** "these two 10-Ks", "these two 10-Qs", or "these two filings" when a 10-Q is
 *  compared with a 10-K: the forms come from the response, never a constant. */
function pairName(data: ChangesOut): string {
  return data.latest && data.prior && data.latest.form === data.prior.form ? `these two ${data.latest.form}s` : "these two filings";
}

function Changes({ issuer, onRead, scope, onScope }: { issuer: string; onRead: () => void; scope: ChangeScopeId; onScope: (scope: ChangeScopeId) => void }) {
  const query = useChanges(issuer, undefined, scope);
  const data = query.data;
  const wording = CHANGE_SCOPES[scope];
  const read = (accession: string, documentId: number | null | undefined, form: string) => {
    openTargetInTerminal({ ticker: issuer, accession, documentId: documentId ?? undefined, item: sectionOf(scope, form) });
    onRead();
  };
  const what = `${wording.section} ${wording.unit} comparison`;
  return <div className="wa">
    <Seg label="Comparison scope" value={scope} options={SCOPE_OPTIONS} onChange={onScope} />
    <p className="wa-note" role="note">{CHANGES_SCOPE[scope]}</p>
    {query.isLoading ? <Loading what={`the ${what}`} />
      : query.isError ? <Failure what={`The ${wording.section} comparison`} error={query.error} onRetry={() => void query.refetch()} />
      : !data || !sameIssuer(data.ticker, issuer) ? <Loading what={`${issuer}'s comparison`} />
      : !matchesScope(data, scope) ? <Empty title={`The server did not return the ${wording.label} comparison.`}>No other comparison has been substituted.</Empty>
      : <>
        <p className="wa-note"><b>{data.source}</b> · {data.message}</p>
        <div className="wa-cols2">{(["prior", "latest"] as const).map((side) => {
          const filing = data[side];
          const title = side === "prior" ? "Prior" : "Latest";
          return <div className="wa-card" key={side}>
            <span className="wa-h">{filing ? `${title} ${filing.form}` : `${title} filing`}</span>
            {filing ? <>
              <span className="wa-sub">Period ended <b className="mono">{filing.report_date ?? "unavailable"}</b> · filed {filing.filing_date}</span>
              <span className="wa-note mono">{filing.accession}</span>
              <span><button type="button" className="wa-btn" onClick={() => read(filing.accession, filing.document_id, filing.form)}>{readSectionLabel(side, scope, filing.form)}</button></span>
            </> : <span className="wa-note">No {side} indexed filing.</span>}
          </div>;
        })}</div>
        <p className="wa-note">{data.method}</p>
        {notRepeatedNote(data) && <p className="wa-note">{notRepeatedNote(data)}</p>}
        {!data.comparison_available ? <Empty title={`No ${wording.unit} comparison is available for this company.`} />
          : !data.rows.some((row) => row.status !== "unchanged") ? <Empty title={`No added, removed or reworded ${wording.units} between ${pairName(data)}.`} />
          : <div className="changes-list">{data.rows.filter((row) => row.status !== "unchanged").map((row) => <ChangeCard key={row.id} row={row} ticker={data.ticker}
              labels={rowLabels(data)} scope={scope} filings={data.prior && data.latest ? { prior: data.prior.accession, latest: data.latest.accession } : null} />)}</div>}
      </>}
  </div>;
}

export function CFWindow() {
  const { issuer, st, setSt } = useWindowScope();
  const view: View = VIEWS.some(([key]) => key === st.view) ? st.view as View : "reader";
  const scope: ChangeScopeId = isChangeScopeId(st.scope) ? st.scope : DEFAULT_CHANGE_SCOPE;
  const toReader = () => setSt({ view: "reader" });
  return <div className="wa wa-cf">
    <Seg label="Filings view" value={view} options={VIEWS} onChange={(value) => setSt({ view: value })} />
    {/* The body scrolls on its own; it is a keyboard stop so a list without
        buttons (or one still loading) can still be scrolled (axe scrollable-region-focusable). */}
    <div className="wa-cf-body" tabIndex={0} role="region" aria-label={`${VIEWS.find(([key]) => key === view)?.[1] ?? "Filings"} · ${issuer}`}>
      {view === "reader" ? <Reader issuer={issuer} /> : view === "index" ? <FilingIndex issuer={issuer} onRead={toReader} /> : <Changes issuer={issuer} onRead={toReader} scope={scope} onScope={(next) => setSt({ scope: next })} />}
    </div>
  </div>;
}
