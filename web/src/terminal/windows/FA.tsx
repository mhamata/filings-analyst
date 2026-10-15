// FA · Financial statements (prototype R.FA) on /api/companies/{t}/financials.
// Options: per Q/A/TTM, stmt IS/BS/CF (command word CASH), basis GAAP/ADJ.
// Values are the server's: every cell keeps its evidence id, derived flag and
// formula (hover, focus or select), column headers show start to end dates
// (A12), and the server's data notes are shown. No adjusted basis exists in
// the statement source, so ADJ shows GAAP with a visible notice (A4).
import { useId, useState } from "react";

import type { Citation } from "../../api/answers";
import { StatementCoverageNotice } from "../../features/financials/StatementCoverageNotice";
import {
  financialStatementForView, statementUnit, statementValue, visibleFinancialPeriods,
  type FinancialCell, type FinancialLine, type FinancialPeriod, type FinancialPeriodView, type FinancialScale, type FinancialsOut, type StatementKind,
} from "../../features/financials/models";
import { useFinancials } from "../../features/financials/useFinancials";
import { useWindowScope } from "../WindowScope";
import { openCitationInTerminal, openTargetInTerminal } from "./openSource";
import { Empty, Failure, Loading, Seg, sameIssuer } from "./waKit";

type Per = "Q" | "A" | "TTM";
type Stmt = "IS" | "BS" | "CF";
type Basis = "GAAP" | "ADJ";

const PER_VIEW: Record<Per, FinancialPeriodView> = { Q: "quarter", A: "annual", TTM: "annual_ttm" };
const STMT_KIND: Record<Stmt, StatementKind> = { IS: "income", BS: "balance", CF: "cash_flow" };
const PER_OPTIONS = [["Q", "Quarterly"], ["A", "Annual"], ["TTM", "Annual + TTM"]] as const;
const STMT_OPTIONS = [["IS", "Income"], ["BS", "Balance sheet"], ["CF", "Cash flow"]] as const;
const BASIS_OPTIONS = [["GAAP", "GAAP"], ["ADJ", "Adjusted"]] as const;
const SCALE_OPTIONS = [["millions", "USD m"], ["raw", "Exact"]] as const;

export const ADJUSTED_NOTICE = "Adjusted basis not available: the statement source holds GAAP as-reported XBRL facts only (no issuer-defined non-GAAP basis is stored). Showing GAAP as reported.";

const pick = <T extends string>(value: unknown, allowed: readonly T[], fallback: T): T =>
  typeof value === "string" && (allowed as readonly string[]).includes(value) ? value as T : fallback;

function periodRange(period: FinancialPeriod, balance: boolean): string {
  if (period.start) return `${period.start} to ${period.end}`;
  return period.kind === "ttm" && !balance ? `Ending ${period.end}` : `As of ${period.end}`;
}

/** Every provenance field the server sent for one cell, in one line. */
function cellProvenance(line: FinancialLine, period: FinancialPeriod, cell: FinancialCell): string {
  return [
    `${line.label} · ${period.label}`,
    `${statementValue(cell.value, cell.unit, "raw")} ${cell.unit}`,
    cell.start ? `${cell.start} to ${cell.end}` : `As of ${cell.end}`,
    cell.form ? `${cell.form}${cell.filed ? ` filed ${cell.filed}` : ""}` : null,
    cell.accession ? `accession ${cell.accession}` : null,
    `evidence ${cell.evidence_id}`,
    cell.derived ? `derived${cell.formula ? `: ${cell.formula}` : ""}` : "as filed",
  ].filter(Boolean).join(" · ");
}

interface Selected { line: FinancialLine; period: FinancialPeriod; cell: FinancialCell }

function Inspector({ id, selected, data, pinned }: { id: string; selected: Selected | null; data: FinancialsOut; pinned: boolean }) {
  if (!selected) return <p id={id} className="wa-note" aria-live="polite">Hover, focus or select a value to see its evidence id, period, filing and formula.</p>;
  const { line, period, cell } = selected;
  const citation: Citation | undefined = data.citations.find((entry) => String(entry.n) === cell.evidence_id);
  const openSource = () => {
    if (citation?.accession) openCitationInTerminal(citation);
    else if (cell.accession) openTargetInTerminal({ ticker: data.ticker, accession: cell.accession, form: cell.form ?? undefined });
  };
  return <div id={id} className="wa-inspector" aria-live="polite">
    <span><b>{line.label}</b> · {period.label} · {periodRange(period, line.kind === "instant")}</span>
    <span className="mono">{statementValue(cell.value, cell.unit, "raw")} {cell.unit} · evidence {cell.evidence_id} · {cell.derived ? "derived" : "as filed"}</span>
    {cell.formula && <code>{cell.formula}</code>}
    {cell.inputs.length > 0 && <span>Inputs: <span className="mono">{cell.inputs.join(", ")}</span></span>}
    {cell.derivation_sources.length > 0 && <span>Derived from: {cell.derivation_sources.map((source) => `${source.concept ?? "value"} ${source.start ? `${source.start} to ` : ""}${source.end}${source.form ? ` (${source.form}${source.filed ? ` ${source.filed}` : ""})` : ""}`).join("; ")}</span>}
    <span>{cell.concept ?? "Concept unavailable"}{cell.form ? ` · ${cell.form}` : ""}{cell.filed ? ` · filed ${cell.filed}` : ""}{cell.accession ? ` · ${cell.accession}` : ""}</span>
    {pinned && (citation?.accession || cell.accession) && <span><button type="button" className="wa-btn" onClick={openSource}>Open filing in CF</button></span>}
  </div>;
}

function Statement({ data, per, stmt, scale }: { data: FinancialsOut; per: Per; stmt: Stmt; scale: FinancialScale }) {
  const view = PER_VIEW[per];
  const inspectorId = `${useId().replaceAll(":", "")}-inspector`;
  const statement = financialStatementForView(data, STMT_KIND[stmt], view);
  const [hover, setHover] = useState<Selected | null>(null);
  const [focused, setFocused] = useState<Selected | null>(null);
  const [chosen, setChosen] = useState<Selected | null>(null);
  if (!statement) return <Empty title={`No ${STMT_OPTIONS.find(([key]) => key === stmt)?.[1].toLowerCase()} statement for ${data.ticker}.`}>{data.message}</Empty>;
  const periods = visibleFinancialPeriods(statement, view).reverse();
  if (!periods.length) return <Empty title={`No ${PER_OPTIONS.find(([key]) => key === per)?.[1].toLowerCase()} columns for this statement.`}>{data.message}</Empty>;
  const balance = statement.statement === "balance";
  const isChosen = (line: FinancialLine, period: FinancialPeriod) => chosen?.line.key === line.key && chosen.period.key === period.key;
  return <>
    <StatementCoverageNotice value={data.statement_coverage} ticker={data.ticker} cik={data.cik} scope={statement.statement} />
    {per === "TTM" && <p className="wa-note">{balance ? "The latest balance column is an as-of snapshot; balances are never added over time." : "TTM spans four contiguous quarters as supplied by the server; annual columns are separate filed observations."}{!statement.periods.some((period) => period.kind === "ttm") && " The source supplied no trailing column."}</p>}
    {/* Keyboard focus keeps its cell in the inspector even after the pointer
        leaves the table, so the evidence id never depends on hover (A12). */}
    <div className="wa-tw" role="region" aria-label={`${statement.label} table`} tabIndex={0} onMouseLeave={() => setHover(null)}
      onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setFocused(null); }}>
      <table className="wa-t">
        <caption>{statement.label} · GAAP as reported · {scale === "millions" ? "USD in millions; per-share values and share counts unscaled" : "exact amounts in each row's unit"}</caption>
        <thead><tr><th scope="col">Line item</th>{periods.map((period) => <th scope="col" key={period.key}>{period.label}<small>{periodRange(period, balance)}</small></th>)}</tr></thead>
        <tbody>{statement.lines.map((line) => <tr key={line.key}>
          <th scope="row">{line.label}<small> {statementUnit(line.unit, scale)}</small></th>
          {periods.map((period) => {
            const cell = line.cells[period.key];
            if (!cell) return <td key={period.key}><span className="wa-missing" title={line.missing_reasons?.[period.key] ?? "Not reported for this period"}>—</span></td>;
            const value = statementValue(cell.value, cell.unit, scale);
            const target = { line, period, cell };
            return <td key={period.key}><button type="button" className="wa-cell" aria-pressed={isChosen(line, period)}
              title={cellProvenance(line, period, cell)} aria-label={`${line.label}, ${period.label}: ${value}${cell.derived ? ", derived" : ""}. Evidence ${cell.evidence_id}`}
              aria-describedby={inspectorId} onMouseEnter={() => setHover(target)} onFocus={() => { setHover(null); setFocused(target); }}
              onClick={() => setChosen(isChosen(line, period) ? null : target)}>
              {value}{cell.derived && <small>derived</small>}
            </button></td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>
    <Inspector id={inspectorId} selected={chosen ?? hover ?? focused} data={data} pinned={Boolean(chosen)} />
  </>;
}

export function FAWindow() {
  const { issuer, st, setSt } = useWindowScope();
  const per = pick<Per>(st.per, ["Q", "A", "TTM"], "Q");
  // The command word CASH sets stmt "CF"; accept the long form too.
  const stmt = pick<Stmt>(st.stmt === "CASH" ? "CF" : st.stmt, ["IS", "BS", "CF"], "IS");
  const basis = pick<Basis>(st.basis, ["GAAP", "ADJ"], "GAAP");
  const scale = pick<FinancialScale>(st.scale, ["millions", "raw"], "millions");
  const query = useFinancials(issuer);
  const data = query.isError ? undefined : query.data;
  return <div className="wa wa-fa">
    <div className="wa-toolbar">
      <Seg label="Statement" value={stmt} options={STMT_OPTIONS} onChange={(value) => setSt({ stmt: value })} />
      <Seg label="Periods" value={per} options={PER_OPTIONS} onChange={(value) => setSt({ per: value })} />
      <Seg label="Basis" value={basis} options={BASIS_OPTIONS} onChange={(value) => setSt({ basis: value })} />
      <Seg label="Amounts" value={scale} options={SCALE_OPTIONS} onChange={(value) => setSt({ scale: value })} />
    </div>
    {basis === "ADJ" && <p className="wa-notice" role="note"><b>Adjusted basis not available.</b> {ADJUSTED_NOTICE.replace("Adjusted basis not available: ", "")}</p>}
    {query.isLoading ? <Loading what={`${issuer} statements`} />
      : query.isError || !data ? <Failure what={`${issuer} statements`} error={query.error} onRetry={() => void query.refetch()} />
      : !sameIssuer(data.ticker, issuer) ? <Failure what={`${issuer} statements`} error={new Error("The response does not match this issuer.")} />
      : data.availability === "unavailable" ? <Empty title={`Statements for ${issuer} are unavailable.`}>{data.message}</Empty>
      : <>
        {data.availability === "degraded" && <p className="wa-note" role="status">{data.message}</p>}
        <Statement key={`${stmt}-${per}`} data={data} per={per} stmt={stmt} scale={scale} />
        <details className="wa-defs"><summary>Data notes from the server ({data.notes.length}) · {data.source}</summary>
          {data.notes.length ? <ul>{data.notes.map((note, index) => <li key={index}>{note}</li>)}</ul> : <p>The server sent no data notes for this company.</p>}
        </details>
      </>}
  </div>;
}
