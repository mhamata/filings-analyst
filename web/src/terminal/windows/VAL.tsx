// VAL · Valuation. Every multiple is the server's value with its formula,
// inputs and their dates (/api/companies/{t}/valuation-performance). The EV
// bridge is shown exactly as the server defines it inside EV / EBITDA, input
// by input, and is never summed here. The "N days apart" flag compares only
// the server's own dates. NTM multiples, multiple history and peer medians of
// market multiples have no source and say so; filed-metric peer medians come
// from /api/companies/{t}/metrics?peers=.
import { Fragment, useState } from "react";

import { useAppStore } from "../../state/store";
import type { CompanyMetricRow, CompanyMetricsOut, ValuationPerformanceOut } from "../../features/company-metrics/models";
import { useWindowScope } from "../WindowScope";
import { useIssuerMetrics, useIssuerValuation } from "./dataB";
import { inputsProvenance } from "./provenance";
import {
  Empty, Evidence, NotAvailable, Pill, SourceLink, SourceState, daysBetween, exact, metric, money, multiple, percent, perShare, safeUrl, stamp,
} from "./sharedB";

type Figure = ValuationPerformanceOut["valuations"][number];
type Input = Figure["inputs"][number];

/** Days apart above which the quote and the balance sheet are flagged. */
export const STALE_DAYS = 60;
const PEER_ROWS = ["fcf_margin", "op_margin", "net_margin", "debt_ebitda", "roe"];

const figureValue = (figure: Figure) => (figure.display === "percent" ? percent(figure.value, 2) : multiple(figure.value));

function inputValue(input: Input): string {
  if (input.value === null || input.value === undefined) return "—";
  if (input.unit.includes("/share")) return perShare(input.value);
  if (input.unit === "USD") return money(input.value);
  return `${exact(input.value)} ${input.unit}`;
}

function InputDate({ input }: { input: Input }) {
  if (input.source_kind === "market") return <>{input.observed_at ? `observed ${stamp(input.observed_at)}` : "observation time unavailable"}</>;
  if (!input.period_end) return <>period unavailable</>;
  return <>{input.period_start ? `${input.period_start} to ${input.period_end}` : `as of ${input.period_end}`}</>;
}

function InputSource({ input, data }: { input: Input; data: ValuationPerformanceOut }) {
  if (input.source_kind === "market") {
    return safeUrl(input.source_url) ? <SourceLink url={input.source_url}>{data.market.source}</SourceLink> : <span className="wb-pv">{data.market.source}</span>;
  }
  if (!input.evidence_id) return <span className="wb-pv">no evidence id</span>;
  return <Evidence id={input.evidence_id} bundle={data.filing_bundle} />;
}

function InputsTable({ figure, data }: { figure: Figure; data: ValuationPerformanceOut }) {
  return (
    <div className="wb-tw">
      <table className="wb-t" aria-label={`${figure.label} inputs`}>
        <thead><tr><th scope="col">Input</th><th scope="col">Value</th><th scope="col" className="l">As of</th><th scope="col" className="l">Source</th></tr></thead>
        <tbody>
          {figure.inputs.map((input) => (
            <tr key={input.label}>
              <td>{input.label}{input.source_kind === "derived" && <small>derived</small>}</td>
              <td title={input.value === null || input.value === undefined ? undefined : `${exact(input.value)} ${input.unit}`}>{inputValue(input)}</td>
              <td className="l"><InputDate input={input} /></td>
              <td className="l"><InputSource input={input} data={data} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Whole days between the market observation and the balance-sheet date. */
export function quoteBalanceGap(figure: Figure | undefined): { days: number; observed: string; balance: string } | null {
  if (!figure) return null;
  const observed = figure.inputs.find((input) => input.source_kind === "market" && input.observed_at)?.observed_at;
  const balances = figure.inputs.filter((input) => input.source_kind !== "market" && !input.period_start && input.period_end).map((input) => input.period_end!);
  if (!observed || !balances.length) return null;
  const balance = balances.sort()[0];
  const days = daysBetween(balance, observed.slice(0, 10));
  return days === null ? null : { days: Math.abs(days), observed: observed.slice(0, 10), balance };
}

/** The EV bridge's four inputs, matched by what each one is rather than by
 *  its position, so a new or reordered server input is never mislabelled
 *  with a sign. Null when the inputs are not exactly these four. */
export function bridgeInputs(figure: Figure): { cap: Input; debt: Input; cash: Input; ebitda: Input } | null {
  const find = (test: (input: Input) => boolean) => figure.inputs.filter(test);
  const cap = find((input) => input.source_kind === "market" && /market cap/i.test(input.label));
  const debt = find((input) => input.source_kind !== "market" && /debt/i.test(input.label));
  const cash = find((input) => input.source_kind !== "market" && /cash/i.test(input.label));
  const ebitda = find((input) => input.source_kind !== "market" && /ebitda/i.test(input.label));
  if (figure.inputs.length !== 4 || [cap, debt, cash, ebitda].some((matches) => matches.length !== 1)) return null;
  return { cap: cap[0], debt: debt[0], cash: cash[0], ebitda: ebitda[0] };
}

function EvBridge({ data }: { data: ValuationPerformanceOut }) {
  const figure = data.valuations.find((entry) => entry.key === "ev_ebitda");
  if (!figure) return <Empty>The server returned no EV / EBITDA figure, so there is no bridge to show.</Empty>;
  const roles = bridgeInputs(figure);
  if (!roles) {
    return (
      <section role="group" aria-label="Enterprise value bridge">
        <div className="wb-h">Enterprise value bridge · inputs as the server lists them</div>
        <p className="wb-note">The server&apos;s EV / EBITDA inputs are not the four this window knows (market cap, debt, cash, EBITDA), so they are listed without bridge signs. Formula: {figure.formula}.</p>
        <InputsTable figure={figure} data={data} />
      </section>
    );
  }
  const { cap, debt, cash, ebitda } = roles;
  const gap = quoteBalanceGap(figure);
  const row = (sign: string, input: Input | undefined) => input && (
    <tr key={input.label}>
      <td>{sign} {input.label}</td><td>{inputValue(input)}</td><td className="l"><InputDate input={input} /></td><td className="l"><InputSource input={input} data={data} /></td>
    </tr>
  );
  return (
    <section role="group" aria-label="Enterprise value bridge">
      <div className="wb-h">Enterprise value bridge · as the server defines it
        {gap ? <Pill tone={gap.days > STALE_DAYS ? "flag" : undefined} title={`Market observation ${gap.observed}; balance sheet ${gap.balance}`}>
          Quote and balance sheet {gap.days} days apart</Pill> : <Pill tone="na">input dates unavailable</Pill>}
      </div>
      <div className="wb-tw">
        <table className="wb-t" aria-label="Enterprise value bridge">
          <thead><tr><th scope="col">Input</th><th scope="col">Value</th><th scope="col" className="l">As of</th><th scope="col" className="l">Source</th></tr></thead>
          <tbody>
            {row("", cap)}{row("+", debt)}{row("−", cash)}
            <tr className="sum"><td>= Enterprise value</td><td className="na" colSpan={3}>Not published as a separate figure; the server uses it only inside EV / EBITDA.</td></tr>
            {row("÷", ebitda)}
            <tr className="sum"><td>= EV / EBITDA</td><td>{figureValue(figure)}</td><td className="l wrap" colSpan={2}>{figure.reason ?? figure.formula}</td></tr>
          </tbody>
        </table>
      </div>
      <p className="wb-note">Formula: {figure.formula}. This definition excludes minority interest, preferred stock and leases; a fuller enterprise value awaits approval (PENDING-APPROVALS Q2).</p>
    </section>
  );
}

function PeerMedianRow({ row, data }: { row: CompanyMetricRow; data: CompanyMetricsOut }) {
  const [open, setOpen] = useState(false);
  const median = row.median;
  const members = median?.members ?? [];
  const detailId = `val-peers-${row.key}`;
  return (
    <Fragment>
      <tr>
        <td>{row.label}<small>{row.latest.period_label ?? row.latest.period_end ?? ""}</small></td>
        <td>{metric(row.latest.value, row.display, row.latest.unit)} <Evidence id={row.latest.evidence_id} bundle={data.bundle} /></td>
        <td title={median?.reason ?? median?.convention ?? undefined}>{median && median.count ? <>
          {metric(median.value, row.display, row.latest.unit)}
          <small className="wb-src">{median.convention} · peer periods to {data.peer_reference_period_end ?? "date unavailable"}</small>
        </> : median?.reason ? <>unassessed<small className="wb-src">{median.reason}</small></> : "—"}</td>
        <td>{members.length ? (
          <button type="button" className="wb-linkbtn" aria-expanded={open} aria-controls={detailId}
            aria-label={`${median?.count ?? 0} peers in the ${row.label} median: show each peer's value, period and evidence`} onClick={() => setOpen(!open)}>{median?.count ?? 0}</button>
        ) : median?.count ?? 0}</td>
      </tr>
      {open && (
        <tr id={detailId}>
          <td className="l wrap" colSpan={4}>
            <ul className="wb-members">
              {members.map((member) => (
                <li key={member.ticker}><b className="wb-mono">{member.ticker}</b> {metric(member.value, row.display, row.latest.unit)} · period end {member.period_end}{" "}
                  <Evidence id={member.evidence_id} bundle={member.bundle} label={`${member.ticker} ${member.evidence_id}`} /></li>
              ))}
            </ul>
            {(median?.excluded?.length ?? 0) > 0 && <small className="wb-src">Excluded: {median!.excluded!.map((entry) => entry.ticker).join(", ")}</small>}
          </td>
        </tr>
      )}
    </Fragment>
  );
}

function PeerContext({ issuer }: { issuer: string }) {
  const watchlist = useAppStore((state) => state.watchlist);
  const peers = [...new Set(watchlist.map((symbol) => symbol.toUpperCase()))].filter((symbol) => symbol !== issuer).slice(0, 20);
  const query = useIssuerMetrics(issuer, "ttm", peers);
  const rows = query.data?.rows.filter((row) => PEER_ROWS.includes(row.key)) ?? [];
  return (
    <section role="group" aria-label="Peer medians of filed metrics">
      <div className="wb-h">Peer context · filed TTM metrics, watchlist peers <span>{peers.length ? peers.join(", ") : "none"}</span></div>
      {query.isError || query.isLoading ? <SourceState query={query} what={`${issuer} peer metrics`} /> : !peers.length ? (
        <Empty>Add companies to the watchlist to compare filed metrics with peers.</Empty>
      ) : (
        <div className="wb-tw">
          <table className="wb-t" aria-label="Peer medians">
            <thead><tr><th scope="col">Metric</th><th scope="col">{issuer}</th><th scope="col">Peer median</th><th scope="col">Peers</th></tr></thead>
            <tbody>
              {query.data && rows.map((row) => <PeerMedianRow key={row.key} row={row} data={query.data!} />)}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function VALWindow() {
  const { issuer, st, setSt } = useWindowScope();
  const query = useIssuerValuation(issuer);
  const data = query.data;
  const selectedKey = typeof st.m === "string" ? st.m : "pe";
  const selected = data?.valuations.find((figure) => figure.key === selectedKey) ?? data?.valuations[0];
  return (
    <div className="wb">
      {query.isError || query.isLoading ? <SourceState query={query} what={`${issuer} valuation`} /> : data && (
        <>
          <div className="wb-row wb-sub">
            <span>Price {data.market.price === null || data.market.price === undefined ? "unavailable" : `${perShare(data.market.price)} ${data.market.currency ?? ""}`}</span>
            <span>· Market cap {money(data.market.market_cap)}</span>
            <span className="wb-pv" title={data.market.message}>{data.market.observed_at ? `quote ${stamp(data.market.observed_at)}` : "observation time unavailable"}</span>
            <SourceLink url={data.market.source_url}>{data.market.source}</SourceLink>
          </div>
          {!data.valuations.length ? <Empty>No valuation figures were returned for {issuer}. {data.message}</Empty> : (
            <div className="wb-tw">
              <table className="wb-t" aria-label="Valuation multiples">
                <thead>
                  <tr><th scope="col">Multiple</th><th scope="col">Now</th><th scope="col">NTM</th><th scope="col">5y range</th><th scope="col">Peer median</th></tr>
                </thead>
                <tbody>
                  {data.valuations.map((figure) => (
                    <tr key={figure.key} className={`click${figure.key === selected?.key ? " sel" : ""}`} onClick={() => setSt({ m: figure.key })}>
                      <td><button type="button" className="wb-linkbtn" aria-pressed={figure.key === selected?.key} onClick={(event) => { event.stopPropagation(); setSt({ m: figure.key }); }}>{figure.label}</button></td>
                      <td title={figure.reason ?? figure.formula}>{figure.value === null || figure.value === undefined ? <span className="wb-note">unavailable</span> : <>
                        {figureValue(figure)}
                        {/* Sources and dates of every input, visible for unselected rows too (A12). */}
                        <small className="wb-src">{inputsProvenance(figure.inputs)}</small>
                      </>}</td>
                      <td className="na" title="No consensus estimates source">n/a</td>
                      <td className="na" title="No point-in-time fundamentals history">n/a</td>
                      <td className="na" title="Peer medians exist only for filed metrics">n/a</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {selected && (
            <section role="group" aria-label={`${selected.label} formula and inputs`}>
              <div className="wb-h">{selected.label} · formula and inputs</div>
              <p className="wb-note">{selected.formula}{selected.reason ? ` · Unavailable: ${selected.reason}` : ""}</p>
              <InputsTable figure={selected} data={data} />
            </section>
          )}
          <EvBridge data={data} />
          <p className="wb-note">{data.message}</p>
        </>
      )}
      <NotAvailable title="NTM multiples and 5-year multiple history">
        Forward (NTM) multiples need consensus estimates, and a multiple history needs point-in-time fundamentals; neither is in this
        product&apos;s sources. Market multiples also have no peer-median source.
      </NotAvailable>
      <PeerContext issuer={issuer} />
    </div>
  );
}
