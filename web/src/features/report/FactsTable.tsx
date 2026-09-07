// The "Facts used" table: one row per statement cell the answer cited,
// directly or through a computed figure. In the answer card its rows carry
// the anchors the [F#] chips scroll to; in the evidence pane the same rows
// are the navigator, with the open citation highlighted. A row opens its
// citation when the answer actually carries one for that id.
import type { KeyboardEvent, MouseEvent } from "react";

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
  /** Upper-cased markers of the answer's citations; other rows are inert. */
  citationIds?: ReadonlySet<string>;
  onOpen?: (n: string) => void;
}

export function FactsTable({ report, answerId, summary, open = false, anchors = true, current = null, citationIds, onOpen }: FactsTableProps) {
  const rows: ReportSource[] = report.sources ?? [];
  if (!rows.length) return null;
  const currentId = (current ?? "").toUpperCase();
  const canOpen = (id: string) => Boolean(onOpen && citationIds?.has(id.toUpperCase()));
  const onRowKey = (event: KeyboardEvent<HTMLTableRowElement>, id: string) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    onOpen?.(id);
  };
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
              const clickable = canOpen(id);
              const highlighted = id.toUpperCase() === currentId;
              return (
                <tr
                  key={id}
                  id={anchors ? factsRowId(answerId, id) : undefined}
                  className={[highlighted ? "hl" : "", clickable ? "link" : ""].filter(Boolean).join(" ") || undefined}
                  aria-current={highlighted ? "true" : undefined}
                  tabIndex={clickable ? 0 : undefined}
                  onClick={clickable ? () => onOpen?.(id) : undefined}
                  onKeyDown={clickable ? (event) => onRowKey(event, id) : undefined}
                >
                  <td className="id">{id}</td>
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
