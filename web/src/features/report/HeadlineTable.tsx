// The headline table: each line's latest quarter against the year-ago
// quarter, a delta arrow, a marker chip per cell and a "derived" tag on
// computed figures. The title is the presentation's words.
import type { HeadlineRow } from "../../api/answers";
import {
  DERIVED_TAG,
  HEADLINE_CHANGE_COLUMN,
  HEADLINE_LINE_COLUMN,
  MISSING_VALUE,
  changeText,
  formatValue,
  headlineLabels,
  isDerivedId,
} from "../../lib/report";
import { CitationChip } from "../chat/CitationChip";

export interface HeadlineTableProps {
  rows: HeadlineRow[];
  title: string;
  answerId: string;
  /** Whether the evidence pane can show the cell behind an id. */
  canOpen: (id: string) => boolean;
}

export function HeadlineTable({ rows, title, answerId, canOpen }: HeadlineTableProps) {
  const { latest, prior } = headlineLabels(rows);
  return (
    <>
      <div className="rt">{title}</div>
      <div className="scroll">
        <table className="tbl headline">
          <thead>
            <tr>
              <th>{HEADLINE_LINE_COLUMN}</th>
              <th className="num">{latest}</th>
              <th className="num">{prior}</th>
              <th className="num">{HEADLINE_CHANGE_COLUMN}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const change = changeText(row.change);
              return (
                <tr key={row.key}>
                  <td className="line">
                    {row.label}
                    {isDerivedId(row.latest?.evidence_id) && <span className="tag">{DERIVED_TAG}</span>}
                  </td>
                  <td className="num">
                    {formatValue(row.latest?.value, row.latest?.unit ?? "")}
                    {row.latest?.evidence_id && <CitationChip marker={row.latest.evidence_id} target={row.latest.evidence_id} answerId={answerId} canOpen={canOpen(row.latest.evidence_id)} />}
                  </td>
                  <td className="num">
                    {row.prior ? formatValue(row.prior.value, row.prior.unit) : MISSING_VALUE}
                    {row.prior?.evidence_id && <CitationChip marker={row.prior.evidence_id} target={row.prior.evidence_id} answerId={answerId} canOpen={canOpen(row.prior.evidence_id)} />}
                  </td>
                  <td className="num"><span className={change.direction}>{change.text}</span></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
