// The "Facts used" table: one row per statement cell the answer cited,
// directly or through a computed figure. In the answer card its rows carry
// the anchors the [F#] chips scroll to; in the evidence pane the same rows
// are the navigator, with the open citation highlighted. A row opens its cell
// when the pane can show it: the row is the mouse target and the button in
// its id cell the keyboard and screen-reader one, so the row stays a row and
// the Open link stays a link of its own.
import type { MouseEvent } from "react";

import type { Report, ReportSource } from "../../api/answers";
import { FACTS_COLUMNS, FACTS_OPEN_LABEL, factsFilingText, factsPeriod, factsRowId, formatValue } from "../../lib/report";

export interface FactsTableProps {
  report: Report;
  answerId: string;
  summary: string;
  /** Open by default (the evidence pane); the answer card keeps it collapsed. */
  open?: boolean;
  /** Give rows the src-{answerId}-{id} anchors; only one table per answer may. */
  anchors?: boolean;
  /** The citation shown in the evidence pane, highlighted here. */
  current?: string | null;
  /** Whether the pane can show the cell behind an id; other rows are inert. */
  canOpen?: (id: string) => boolean;
  onOpen?: (n: string) => void;
}

export function FactsTable({ report, answerId, summary, open = false, anchors = true, current = null, canOpen, onOpen }: FactsTableProps) {
  const rows: ReportSource[] = report.sources ?? [];
  if (!rows.length) return null;
  const currentId = (current ?? "").toUpperCase();
  const opens = (id: string) => Boolean(onOpen) && (canOpen ? canOpen(id) : true);
  // The Open link is its own action; it must not also open the evidence pane.
  const stopRow = (event: MouseEvent) => event.stopPropagation();
  return (
    <details className="facts" open={open} data-testid="facts">
      <summary>{summary}</summary>
      <div className="scroll">
        <table className="tbl facts-table">
          <thead>
            <tr>{FACTS_COLUMNS.map((column) => <th key={column} className={column === "Value" ? "num" : ""}>{column}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const id = row.evidence_id;
              const clickable = opens(id);
              const highlighted = id.toUpperCase() === currentId;
              // The button's Enter and Space clicks bubble to the row's handler.
              return (
                <tr
                  key={id}
                  id={anchors ? factsRowId(answerId, id) : undefined}
                  className={[highlighted ? "hl" : "", clickable ? "link" : ""].filter(Boolean).join(" ") || undefined}
                  aria-current={highlighted ? "true" : undefined}
                  onClick={clickable ? () => onOpen?.(id) : undefined}
                >
                  <td className="id">
                    {clickable ? <button type="button" className="idbtn" aria-label={`Open ${id} in the evidence pane`}>{id}</button> : id}
                  </td>
                  <td>{row.label}</td>
                  <td>{factsPeriod(row)}</td>
                  <td className="num">{formatValue(row.value, row.unit)}</td>
                  <td className="filing">
                    {factsFilingText(row)}
                    {row.accession && <span className="acc">{row.accession}</span>}
                    {row.url && (
                      <a href={row.url} target="_blank" rel="noopener noreferrer" aria-label={`Open the filing behind ${id} in a new tab`} onClick={stopRow}>
                        {FACTS_OPEN_LABEL}
                      </a>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </details>
  );
}
