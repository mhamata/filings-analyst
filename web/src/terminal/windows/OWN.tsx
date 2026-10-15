// OWN · Holders & insiders. Ownership facts and disclosed holders come from
// /api/companies/{t}/ownership exactly as printed in the filings; insider
// transactions from Form 4 rows (/api/companies/{t}/activity/insiders); short
// interest only as the delayed market-statistics row. 13F institutional
// holders have no source in this product and say so.
import { ownershipBundle, ownershipValue, type OwnershipOut } from "../../features/ownership/models";
import { useWindowScope } from "../WindowScope";
import { useInsiders, useIssuerOwnership, useIssuerStats } from "./dataB";
import { sourceHost } from "./provenance";
import { Empty, Evidence, NotAvailable, SourceLink, SourceState, exact, perShare, safeUrl, stamp, useOpenInCF } from "./sharedB";

const INSIDER_ROWS = 12;

function Holders({ data, issuer }: { data: OwnershipOut; issuer: string }) {
  const openSource = useOpenInCF();
  const holders = data.holders ?? [];
  if (!holders.length) return <Empty>No holder table is extracted from {issuer}&apos;s proxy or annual filings. {data.holder_notes?.join(" ")}</Empty>;
  const disclosures = new Map(data.disclosures.map((disclosure) => [disclosure.id, disclosure]));
  return (
    <div className="wb-tw">
      <table className="wb-t" aria-label="Disclosed holders">
        <thead><tr><th scope="col">Holder (as printed)</th><th scope="col">Shares</th><th scope="col">Ownership</th><th scope="col" className="l">Source</th></tr></thead>
        <tbody>
          {holders.map((holder) => {
            const disclosure = disclosures.get(holder.disclosure_id);
            return (
              <tr key={holder.id}>
                <td className="wrap">{holder.holder_name_as_printed}{holder.share_class_as_printed && <small>{holder.share_class_as_printed}</small>}</td>
                <td>{holder.shares_as_printed ?? "—"}</td>
                <td>{holder.ownership_as_printed ?? "—"}</td>
                <td className="l">{disclosure ? (disclosure.can_read
                  ? <button type="button" className="wb-pv" title={disclosure.as_of_text} onClick={() => openSource({ ticker: issuer, accession: disclosure.accession })}>{disclosure.form} {disclosure.filed}</button>
                  : <SourceLink url={disclosure.source_url}>{disclosure.form} {disclosure.filed}</SourceLink>) : "—"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function OwnershipFacts({ issuer }: { issuer: string }) {
  const query = useIssuerOwnership(issuer);
  if (query.isError || query.isLoading) return <SourceState query={query} what={`${issuer} ownership disclosures`} />;
  const data = query.data;
  if (!data) return null;
  const bundle = ownershipBundle(data);
  return (
    <>
      <section role="group" aria-label="Ownership facts">
        <div className="wb-h">Ownership and share facts · filed <span className="wb-pv" title={data.message}>{data.source}</span></div>
        {!data.metrics.length ? <Empty>No ownership facts are filed for {issuer}. {data.message}</Empty> : (
          <dl className="wb-kv">
            {data.metrics.map((item) => (
              <div key={item.id} style={{ display: "contents" }}>
                <dt>{item.label}{item.period_label && <span className="wb-note"> · {item.period_label}</span>}</dt>
                <dd title={item.reason ?? undefined}>{ownershipValue(item)} {item.evidence_id && <Evidence id={item.evidence_id} bundle={bundle} />}
                  {item.reason && (item.value === null && item.display_value === null) && <small>{item.reason}</small>}</dd>
              </div>
            ))}
          </dl>
        )}
      </section>
      <section role="group" aria-label="Disclosed holders">
        <div className="wb-h">Holders · as printed in the filings</div>
        <Holders data={data} issuer={issuer} />
      </section>
    </>
  );
}

function ShortInterest({ issuer }: { issuer: string }) {
  const query = useIssuerStats(issuer);
  if (query.isError || query.isLoading) return <SourceState query={query} what={`${issuer} delayed market statistics`} />;
  const rows = query.data?.rows.filter((row) => /^(Short interest|Shares short)/i.test(row.label)) ?? [];
  // The provider is named by its host; the server puts the figure's own
  // settlement date in the row label ("· as of YYYY-MM-DD"), and a row
  // without one says so instead of borrowing the retrieval time (A12).
  const host = sourceHost(query.data?.source_url) ?? "market-data provider";
  return (
    <section role="group" aria-label="Short interest">
      <div className="wb-h">Short interest · delayed market data, display only
        {query.data?.retrieved_at && <span className="wb-pv">retrieved {stamp(query.data.retrieved_at)}</span>}
        {safeUrl(query.data?.source_url) ? <SourceLink url={query.data?.source_url}>{host} ↗</SourceLink> : <span className="wb-pv">{host}</span>}
      </div>
      {!rows.length ? <Empty>The delayed statistics for {issuer} have no short-interest row.</Empty> : (
        <dl className="wb-kv">{rows.map((row) => (
          <div key={row.label} style={{ display: "contents" }}>
            <dt>{row.label}{!/\bas of\b/i.test(row.label) && <span className="wb-note"> · figure date not stated by the provider</span>}</dt>
            <dd>{row.value}<small>{host}{query.data?.is_synthetic ? " · demo statistics" : ""}</small></dd>
          </div>
        ))}</dl>
      )}
    </section>
  );
}

function Insiders({ issuer }: { issuer: string }) {
  const query = useInsiders(issuer);
  if (query.isError || query.isLoading) return <SourceState query={query} what={`${issuer} Form 4 transactions`} />;
  const data = query.data;
  if (!data) return null;
  const rows = data.transactions.slice(0, INSIDER_ROWS);
  return (
    <section role="group" aria-label="Insider transactions">
      <div className="wb-h">Insider transactions · Form 4 <span className="wb-pv" title={data.coverage_note}>{data.source}</span></div>
      {!rows.length ? <Empty>No Form 4 transactions in the inspected filings for {issuer}. {data.message}</Empty> : (
        <div className="wb-tw">
          <table className="wb-t" aria-label="Form 4 transactions">
            <thead><tr><th scope="col">Date</th><th scope="col" className="l">Owner</th><th scope="col" className="l">Type</th><th scope="col">Shares</th><th scope="col">Price</th><th scope="col" className="l">Filing</th></tr></thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>{row.transaction_date ?? row.filing_date}{row.transaction_date && <small>filed {row.filing_date}</small>}</td>
                  <td className="l wrap">{row.owners.map((owner) => owner.name).join(", ") || "—"}<small>{row.owners.map((owner) => owner.officer_title ?? owner.roles.join(", ")).filter(Boolean).join("; ")}</small></td>
                  <td className="l">{row.transaction_type}{row.code && <small>code {row.code}{row.acquired_disposed ? ` · ${row.acquired_disposed === "A" ? "acquired" : "disposed"}` : ""}</small>}</td>
                  <td>{row.shares === null ? "—" : exact(row.shares)}</td>
                  <td>{row.price === null ? "—" : `${perShare(row.price)}${row.price_currency && row.price_currency !== "USD" ? ` ${row.price_currency}` : ""}`}</td>
                  <td className="l"><SourceLink url={row.source_url}>Form {row.form}</SourceLink></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data.transactions.length > INSIDER_ROWS && <p className="wb-note">Showing the latest {INSIDER_ROWS} of {data.transactions.length} transactions read.</p>}
    </section>
  );
}

export function OWNWindow() {
  const { issuer } = useWindowScope();
  return (
    <div className="wb">
      <OwnershipFacts issuer={issuer} />
      <NotAvailable title="13F institutional holders">
        Quarterly 13F holdings and their changes have no source in this product. Holders above are only those printed in {issuer}&apos;s own filings.
      </NotAvailable>
      <ShortInterest issuer={issuer} />
      <Insiders issuer={issuer} />
    </div>
  );
}
