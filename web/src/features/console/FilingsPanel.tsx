// Recent EDGAR filings for the console symbol. Links are only rendered when
// the API returned a safe https sec.gov URL; otherwise the row is text.
import type { FilingsOut } from "../../api/models";
import { formPillClass } from "../../lib/format";

export function FilingsPanel({ ticker, result }: { ticker: string; result: FilingsOut | undefined }) {
  return (
    <section aria-label={`Recent filings for ${ticker}`}>
      <div className="qcap">Recent filings · {ticker} · {result?.source ?? "SEC EDGAR"}</div>
      <div className="fl" style={{ marginTop: 6 }}>
        {result?.filings.length ? (
          result.filings.map((filing, index) => (
            <div className="row" key={`${filing.form}-${filing.filed ?? filing.date ?? index}`}>
              <span className={`fpill ${formPillClass(filing.form)}`}>{filing.form}</span>
              <span className="what">{filing.title ?? "SEC filing"}</span>
              <span className="when">{filing.date ?? filing.filed ?? "Date unavailable"}</span>
              <div className="acts">
                {filing.url ? (
                  <a href={filing.url} target="_blank" rel="noopener noreferrer" aria-label={`Open ${filing.form} filing in a new tab`}>Open filing</a>
                ) : (
                  <span className="faint" style={{ fontSize: 11 }}>{result.is_synthetic ? "Synthetic fixture · no filing link" : "Link unavailable"}</span>
                )}
              </div>
            </div>
          ))
        ) : (
          <div className="empty">{result?.message || "No filings available."}</div>
        )}
      </div>
    </section>
  );
}
