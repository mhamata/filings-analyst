// EE · Estimates & revisions. An honest no-source window: consensus,
// dispersion and revisions need a licensed estimates provider, and that
// access is pending (gate G3, docs/handoffs/PENDING-APPROVALS.md). The window
// says so and points at what the filings do supply for the same issuer.
import { useWindowScope } from "../WindowScope";
import { NotAvailable, useOpenFunction } from "./sharedB";

export function EEWindow() {
  const { issuer } = useWindowScope();
  const open = useOpenFunction();
  return (
    <div className="wb">
      <NotAvailable title="Consensus estimates and revisions">
        Consensus EPS and revenue, the estimate distribution, revision trends and the frozen pre-release snapshot come from a licensed
        estimates provider. This product&apos;s sources are SEC filings plus delayed market data, and estimates-provider access is pending
        (gate G3). Nothing is estimated or substituted for {issuer}.
      </NotAvailable>
      <section role="group" aria-label="What the sources supply instead">
        <div className="wb-h">What the sources supply for {issuer}</div>
        <ul className="wb-feed">
          <li className="wb-fi"><span className="when">FA · KPI</span><span className="ttl">Filed results by quarter, each value with its evidence id and period dates.</span>
            <span className="meta"><button type="button" className="wb-btn" onClick={() => open("KPI")}>Open KPI</button><button type="button" className="wb-btn" onClick={() => open("FA")}>Open FA</button></span></li>
          <li className="wb-fi"><span className="when">ERN</span><span className="ttl">Earnings release dates from indexed 8-K Item 2.02 exhibits and quarterly actuals.</span>
            <span className="meta"><button type="button" className="wb-btn" onClick={() => open("ERN")}>Open ERN</button></span></li>
          <li className="wb-fi"><span className="when">GUID</span><span className="ttl">Guidance passages the company filed in earnings-release exhibits (search results, not a structured record).</span>
            <span className="meta"><button type="button" className="wb-btn" onClick={() => open("GUID")}>Open GUID</button></span></li>
        </ul>
      </section>
      <details className="wb-defs">
        <summary>Why no surprise or revision figures</summary>
        <p>A surprise needs an estimate and an approved formula. Neither exists yet: there is no estimates source (gate G3) and the surprise rule,
          including its near-zero suppression, awaits approval (PENDING-APPROVALS Q1). Revisions need dated estimate history from the same provider.</p>
      </details>
    </div>
  );
}
