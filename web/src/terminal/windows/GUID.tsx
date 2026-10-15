// GUID · Guidance tracker. No structured guidance source exists, so this
// window does not pretend to track ranges. It lists filed passages that a
// full-text search for "guidance" finds in this issuer's 8-K earnings-release
// exhibits (/api/search, 8-K, Exhibit 99 documents only), clearly labelled as
// search results, each opening its passage in CF.
import { useWindowScope } from "../WindowScope";
import { useGuidanceSearch } from "./dataB";
import { Empty, NotAvailable, SourceState, day, useOpenInCF } from "./sharedB";

export function GUIDWindow() {
  const { issuer } = useWindowScope();
  const openSource = useOpenInCF();
  const search = useGuidanceSearch(issuer);
  const hits = search.hits ?? [];
  return (
    <div className="wb">
      <NotAvailable title="Structured guidance tracking">
        No source extracts guidance ranges, midpoints or outcomes, and consensus at issue needs an estimates provider (gate G3). Below are
        filed passages that mention guidance; read them in CF to see the company&apos;s own wording.
      </NotAvailable>
      <section role="group" aria-label="Guidance passages">
        <div className="wb-h">Search results · “guidance” in {issuer} 8-K earnings-release exhibits (Ex 99)</div>
        {search.isError || search.isLoading ? <SourceState query={search} what={`${issuer} guidance passages`} /> : !hits.length ? (
          <Empty>No 8-K earnings-release passage mentioning guidance was found for {issuer}. {search.data?.message} A missing result does not
            establish that the company gave no guidance.</Empty>
        ) : (
          <ul className="wb-feed">
            {hits.map((hit) => (
              <li className="wb-fi" key={`${hit.filing.accession}-${hit.chunk_id}`}>
                <span className="when">{day(hit.filing.filing_date)}</span>
                <span className="ttl">{hit.section_title}</span>
                <blockquote>{hit.snippet}</blockquote>
                <span className="meta">
                  <span className="wb-pv" title={hit.filing.filename}>{hit.filing.form} · {hit.filing.filename}</span>
                  <button type="button" className="wb-btn" onClick={() => openSource({ ticker: issuer, accession: hit.filing.accession, documentId: hit.filing.document_id, item: hit.section_label, chunkId: hit.chunk_id })}>
                    Open passage in CF
                  </button>
                </span>
              </li>
            ))}
          </ul>
        )}
        {search.data?.has_more && <p className="wb-note">More matches exist beyond the first 50 search results; narrow the search in CF.</p>}
        <p className="wb-note">Ranked by full-text relevance, then filing date. Search results are passages, not extracted guidance figures.</p>
      </section>
    </div>
  );
}
