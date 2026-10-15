// KPI · Operating metrics. Standard filed metrics by quarter from
// /api/companies/{t}/metrics?mode=quarterly (each value with its evidence id
// and period dates) plus the company's own operating-metric tables and
// narrative metrics from /api/companies/{t}/disclosures, cells as printed.
// There is no consensus column: no estimates source exists (gate G3).
// Quarters run newest first behind a sticky metric column, matched by period;
// the chart below stays chronological.
import { useState } from "react";

import type { CompanyMetricRow, CompanyMetricsOut } from "../../features/company-metrics/models";
import { useWindowScope } from "../WindowScope";
import { useIssuerDisclosures, useIssuerMetrics } from "./dataB";
import { periodColumns, pointsByPeriod, type PeriodColumn } from "./periods";
import { Empty, Evidence, NotAvailable, Pill, PrintedTable, SourceState, change, metric } from "./sharedB";

type Point = CompanyMetricRow["history"][number];

function Bars({ row }: { row: CompanyMetricRow }) {
  const points = row.history;
  const known = points.map((point) => (point.value !== null && point.value !== undefined && Number.isFinite(point.value) ? point.value : null));
  const values = known.filter((value): value is number => value !== null);
  if (values.length < 2) return <p className="wb-note">Fewer than two filed quarters; no chart.</p>;
  const width = 440;
  const height = 96;
  const low = Math.min(0, ...values);
  const high = Math.max(0, ...values);
  const span = high - low || 1;
  const slot = width / points.length;
  const zero = height - 16 - ((0 - low) / span) * (height - 30);
  return (
    <svg className="wb-bars" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${row.label} by quarter`}>
      {points.map((point, index) => {
        const value = known[index];
        const label = point.period_label ?? point.period_end ?? "";
        if (value === null) return <text key={index} className="q" x={index * slot + slot / 2} y={height - 3} textAnchor="middle">{label}</text>;
        const top = height - 16 - ((value - low) / span) * (height - 30);
        return (
          <g key={index}>
            <rect className={index === points.length - 1 ? "cur" : undefined} x={index * slot + 4} y={Math.min(top, zero)} width={slot - 8} height={Math.max(1, Math.abs(zero - top))} />
            <text x={index * slot + slot / 2} y={Math.min(top, zero) - 3} textAnchor="middle">{metric(value, row.display, point.unit)}</text>
            <text className="q" x={index * slot + slot / 2} y={height - 3} textAnchor="middle">{label}</text>
          </g>
        );
      })}
    </svg>
  );
}

/** A value's period, kind and evidence id, as one readable phrase. */
function cellDescription(point: Point): string {
  const dates = point.period_start ? `${point.period_start} to ${point.period_end}` : `as of ${point.period_end ?? "date unavailable"}`;
  return `${dates}, ${point.kind}${point.evidence_id ? `, evidence ${point.evidence_id}` : ", no evidence id"}`;
}

interface Inspected { row: CompanyMetricRow; column: PeriodColumn; point: Point }

/** The focused or hovered value with its evidence badge (opens CF), period and kind. */
function CellInspector({ inspected, bundle }: { inspected: Inspected | null; bundle: CompanyMetricsOut["bundle"] }) {
  if (!inspected) return <p className="wb-inspect" aria-live="polite">Hover or focus a value to see its evidence id, period and kind.</p>;
  const { row, column, point } = inspected;
  return (
    <p className="wb-inspect" aria-live="polite">
      <b>{row.label}</b><span>{column.label ?? "period"}</span><span className="wb-mono">{metric(point.value, row.display, point.unit)}</span>
      <span>{cellDescription(point)}</span><Evidence id={point.evidence_id} bundle={bundle} />
    </p>
  );
}

function StandardMetrics({ issuer }: { issuer: string }) {
  const { st, setSt } = useWindowScope();
  const query = useIssuerMetrics(issuer, "quarterly");
  const [inspected, setInspected] = useState<Inspected | null>(null);
  if (query.isError || query.isLoading) return <SourceState query={query} what={`${issuer} quarterly metrics`} />;
  const data = query.data;
  if (!data) return null;
  const rows = data.rows.filter((row) => row.history.some((point) => point.value !== null && point.value !== undefined));
  if (!rows.length) return <Empty>No filed quarterly metrics for {issuer}. {data.message}</Empty>;
  // Newest quarter first, matched by period, so a narrow window shows the latest quarter.
  const columns = periodColumns(rows);
  const selected = rows.find((row) => row.key === st.m) ?? rows[0];
  let group = "";
  return (
    <section role="group" aria-label="Filed metrics by quarter">
      <div className="wb-h">Filed metrics · last {columns.length} quarters, newest first <span className="wb-pv" title={data.message}>{data.source}</span></div>
      <div className="wb-tw">
        <table className="wb-t wb-sticky" aria-label="Quarterly metrics">
          <thead>
            <tr><th scope="col">Metric</th><th scope="col">YoY<small>latest vs year-ago</small></th>
              {columns.map((column) => <th scope="col" key={column.key}>{column.label ?? "—"}<small>{column.end ?? ""}</small></th>)}</tr>
          </thead>
          <tbody>
            {rows.flatMap((row) => {
              const lines = [];
              if (row.group !== group) {
                group = row.group;
                lines.push(<tr key={`g-${row.group}`}><td className="wb-h" colSpan={columns.length + 2} style={{ paddingTop: 8 }}>{row.group}</td></tr>);
              }
              const points = pointsByPeriod(row);
              const hasYoy = row.yoy.value !== null && row.yoy.value !== undefined;
              lines.push(
                <tr key={row.key} className={`click${row.key === selected.key ? " sel" : ""}`} onClick={() => setSt({ m: row.key })}>
                  <td><button type="button" className="wb-linkbtn" aria-pressed={row.key === selected.key} title={row.definition}
                    onClick={(event) => { event.stopPropagation(); setSt({ m: row.key }); }}>{row.label}</button></td>
                  <td title={row.yoy.reason ?? undefined}>{change(row.yoy.value, row.yoy.unit)}
                    {/* The compared periods and the change's own evidence id (A12). */}
                    {hasYoy && <small className="wb-src">{row.latest.period_label ?? row.latest.period_end ?? "latest"} vs {row.prior?.period_label ?? row.prior?.period_end ?? "year-ago quarter"}</small>}
                    {hasYoy && <Evidence id={row.yoy.evidence_id} bundle={data.bundle} />}
                    {!hasYoy && row.yoy.reason && <small className="wb-src">{row.yoy.reason}</small>}</td>
                  {columns.map((column) => {
                    const point = points.get(column.key);
                    if (!point || point.value === null || point.value === undefined) {
                      return <td key={column.key} className="na" title={point?.reason ?? "No filed value"}>—</td>;
                    }
                    const text = metric(point.value, row.display, point.unit);
                    const target = { row, column, point };
                    return <td key={column.key}><button type="button" className="wb-cell"
                      aria-pressed={inspected?.row.key === row.key && inspected.column.key === column.key}
                      aria-label={`${row.label}, ${column.label ?? "period"}: ${text}. ${cellDescription(point)}`}
                      onFocus={() => setInspected(target)} onMouseEnter={() => setInspected(target)}>{text}</button></td>;
                  })}
                </tr>,
              );
              return lines;
            })}
          </tbody>
        </table>
      </div>
      <CellInspector inspected={inspected} bundle={data.bundle} />
      <div className="wb-row wb-between" style={{ marginTop: 8 }}>
        <span className="wb-h" style={{ margin: 0 }}>{selected.label} · select a row to chart</span>
        <span className="wb-row">
          <span className="wb-note">Latest {metric(selected.latest.value, selected.display, selected.latest.unit)}{selected.latest.period_label ? ` · ${selected.latest.period_label}` : ""}</span>
          <Evidence id={selected.latest.evidence_id} bundle={data.bundle} />
        </span>
      </div>
      <Bars row={selected} />
      <details className="wb-defs"><summary>Definition</summary><p>{selected.definition}</p></details>
    </section>
  );
}

function CompanyKpis({ issuer }: { issuer: string }) {
  const query = useIssuerDisclosures(issuer);
  if (query.isError || query.isLoading) return <SourceState query={query} what={`${issuer} operating-metric disclosures`} />;
  const data = query.data;
  if (!data) return null;
  const tables = data.tables.filter((table) => table.category === "operating_metrics");
  const narrative = (data.narrative_metrics ?? []).filter((item) => item.status === "available");
  return (
    <section role="group" aria-label="Company operating metrics">
      <div className="wb-h">Company KPIs · as printed in filings</div>
      {!tables.length && !narrative.length && <Empty>No company-specific operating-metric table or narrative metric is extracted for {issuer}. {data.message}</Empty>}
      {narrative.length > 0 && (
        <div className="wb-tw">
          <table className="wb-t" aria-label="Narrative metrics">
            <thead><tr><th scope="col">Metric</th><th scope="col">As printed</th><th scope="col" className="l">Period</th><th scope="col" className="l">Source</th></tr></thead>
            <tbody>
              {narrative.map((item) => (
                <tr key={item.id}><td className="wrap">{item.label}</td><td>{item.printed}</td><td className="l">{item.period_label}</td>
                  <td className="l"><Evidence id={item.evidence_id} bundle={item.bundle} label={`${item.filing.form} ${item.filing.filing_date}`} /></td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {tables.slice(0, 3).map((table) => (
        <div key={table.id} style={{ marginTop: 8 }}>
          <div className="wb-row wb-sub">{table.title}
            <Evidence id={table.evidence_id} bundle={table.bundle} label={`${table.filing.form} ${table.filing.filing_date}`} />
            {!table.layout_verified && <Pill tone="flag">layout unverified</Pill>}
          </div>
          <PrintedTable table={table} />
        </div>
      ))}
    </section>
  );
}

export function KPIWindow() {
  const { issuer } = useWindowScope();
  return (
    <div className="wb">
      <StandardMetrics issuer={issuer} />
      <CompanyKpis issuer={issuer} />
      <NotAvailable title="Consensus for KPIs">
        No consensus column is shown: KPI and metric estimates need a licensed estimates provider, and access is pending (gate G3).
      </NotAvailable>
    </div>
  );
}
