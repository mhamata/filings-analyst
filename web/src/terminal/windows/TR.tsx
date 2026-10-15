// TR · Call transcript. An honest no-source window: earnings-call
// transcripts are outside the corpus by decision (DECISIONS-v1.2 §1: the
// corpus holds SEC-filed 10-K, 10-Q and eligible 8-K material, including
// earnings-release exhibits, and no call transcripts or call Q&A). The useful
// next step is the filed material: the latest earnings release and MD&A.
import { useWindowScope } from "../WindowScope";
import { useReported } from "./dataB";
import { NotAvailable, SourceState, day, useOpenInCF } from "./sharedB";

export function TRWindow() {
  const { issuer } = useWindowScope();
  const openSource = useOpenInCF();
  const reported = useReported([issuer]);
  const latest = reported.data?.events.find((event) => event.ticker.toUpperCase() === issuer) ?? null;

  return (
    <div className="wb">
      <NotAvailable title="Earnings-call transcript">
        Call transcripts are outside the corpus by decision (DECISIONS §1). The corpus holds SEC-filed 10-K, 10-Q and eligible 8-K material,
        including filed earnings-release exhibits; it does not contain earnings-call transcripts or call Q&amp;A. Licensed transcripts would be
        an expansion decision. Nothing from a call is shown or paraphrased for {issuer}.
      </NotAvailable>
      <section role="group" aria-label="Filed material instead of the call">
        <div className="wb-h">Read the filed material instead</div>
        <SourceState query={reported} what={`${issuer} earnings releases`} />
        {!reported.isLoading && !reported.isError && (
          latest ? (
            <div className="wb-fi">
              <span className="when">{day(latest.date)}</span>
              <span className="ttl">{latest.title}{latest.fiscal_period ? ` · ${latest.fiscal_period}` : ""}</span>
              <span className="meta">
                <span className="wb-pv" title={latest.date_note}>{latest.source.form} · {latest.date_basis === "release_date" ? "release date" : "filed"} {latest.date}</span>
                <button type="button" className="wb-btn" onClick={() => openSource({ ticker: issuer, accession: latest.source.accession, documentId: latest.source.document_id, chunkId: latest.chunk_id })}>
                  Open the earnings release in CF
                </button>
              </span>
            </div>
          ) : (
            <p className="wb-note">No indexed earnings release (8-K Item 2.02 exhibit) for {issuer} in the inspected window. {reported.data?.coverage_note}</p>
          )
        )}
        <div className="wb-row" style={{ marginTop: 8 }}>
          <button type="button" className="wb-btn" onClick={() => openSource({ ticker: issuer, form: "10-Q", item: "PI-2" })}>Open latest 10-Q MD&amp;A in CF</button>
          <button type="button" className="wb-btn" onClick={() => openSource({ ticker: issuer, form: "10-K", item: "7" })}>Open latest 10-K MD&amp;A in CF</button>
        </div>
      </section>
    </div>
  );
}
