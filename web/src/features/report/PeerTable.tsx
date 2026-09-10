// Side by side: one column per company, one row per measure both carry for
// their latest quarter. A company without the measure shows a dash.
import type { PeerCompany, PeerRow } from "../../api/answers";
import { MISSING_VALUE, PEER_MEASURE_COLUMN, peerValueText } from "../../lib/report";
import { CitationChip } from "../chat/CitationChip";
import type { EarningsResolver } from "../financials/earningsMeaning";
import { peerRowComparisonText, peerValueEarningsText } from "./peerEarnings";

export interface PeerTableProps {
  rows: PeerRow[];
  companies: PeerCompany[];
  title: string;
  answerId: string;
  /** Whether the evidence pane can show the cell behind an id. */
  canOpen: (id: string) => boolean;
  resolve?: EarningsResolver;
}

export function PeerTable({ rows, companies, title, answerId, canOpen, resolve }: PeerTableProps) {
  return (
    <>
      <div className="rt">{title}</div>
      <div className="scroll">
        <table className="tbl peer">
          <thead>
            <tr>
              <th>{PEER_MEASURE_COLUMN}</th>
              {companies.map((company) => (
                <th key={company.ticker} className="num">
                  {company.ticker}
                  <span className="period">{company.latest_label}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.metric}>
                <td className="line">{row.label || row.metric}{peerRowComparisonText(row, resolve) && <p className="peer-earnings-note">{peerRowComparisonText(row, resolve)}</p>}</td>
                {companies.map((company) => {
                  const value = row.values.find((candidate) => candidate.ticker === company.ticker);
                  return (
                    <td key={company.ticker} className="num">
                      {value ? (
                        <>
                          {peerValueText(value)}
                          {value.evidence_id && <CitationChip marker={value.evidence_id} target={value.evidence_id} answerId={answerId} canOpen={canOpen(value.evidence_id)} />}
                          {peerValueEarningsText(value, resolve) && <details><summary>Earnings basis</summary><p className="peer-earnings-note">{peerValueEarningsText(value, resolve)}</p></details>}
                        </>
                      ) : (
                        <span className="flat">{MISSING_VALUE}</span>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
