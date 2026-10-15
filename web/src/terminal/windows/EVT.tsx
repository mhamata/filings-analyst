// EVT · Earnings event. The state (upcoming, released, 10-Q filed) is derived
// from the calendar, the indexed 8-K Item 2.02 releases and the indexed
// recent-filings feed against the real clock (eventState.ts). Consensus bar,
// frozen snapshot, implied move and call-live states need external feeds and
// render "not available". Latest-quarter tiles are filed values with evidence.
import type { ReactNode } from "react";

import { useWindowScope } from "../WindowScope";
import { useEarningsCalendar, useIssuerMetrics, useRecentFilings, useReported } from "./dataB";
import { countdownText, deriveEventState, type EventDerivation, type EventPhase } from "./eventState";
import { Empty, EvidenceValue, NotAvailable, Pill, SourceState, change, day, metric, stamp, useNow, useOpenFunction, useOpenInCF } from "./sharedB";

const STEPS: { label: string; phase: EventPhase | null; na?: string }[] = [
  { label: "Upcoming", phase: "upcoming" },
  { label: "Consensus freeze", phase: null, na: "needs an estimates feed" },
  { label: "Released", phase: "released" },
  { label: "Call", phase: null, na: "transcripts are outside the corpus" },
  { label: "T+1 revisions", phase: null, na: "needs an estimates feed" },
  { label: "10-Q filed", phase: "10q" },
];
const ORDER: Record<EventPhase, number> = { none: -1, upcoming: 0, released: 2, "10q": 5 };
export const PHASE_LABEL: Record<EventPhase, string> = { none: "No event in the sources", upcoming: "Upcoming", released: "Released", "10q": "10-Q filed" };

function Steps({ phase }: { phase: EventPhase }) {
  const current = ORDER[phase];
  return (
    <ol className="wb-steps" aria-label={`Event state: ${PHASE_LABEL[phase]}`}>
      {STEPS.map((step, index) => {
        const state = step.na ? "na" : index < current ? "done" : index === current ? "now" : "";
        return <li key={step.label} className={state} aria-current={index === current ? "step" : undefined} title={step.na ? `Not available: ${step.na}` : undefined}>{step.label}</li>;
      })}
    </ol>
  );
}

function Tile({ label, value, foot, tone }: { label: string; value: ReactNode; foot: ReactNode; tone?: "ok" | "flag" | "na" }) {
  return <div className={`wb-tile${tone ? ` ${tone}` : ""}`}><span className="lbl">{label}</span><span className="v">{value}</span><span className="c">{foot}</span></div>;
}

function Upcoming({ state, now, issuer }: { state: EventDerivation; now: Date; issuer: string }) {
  const openSource = useOpenInCF();
  const upcoming = state.upcoming;
  if (!upcoming) return null;
  const left = countdownText(upcoming.target, now);
  return (
    <section role="group" aria-label="Next print">
      <div className="wb-row wb-between">
        <div>
          <div className="wb-h" style={{ margin: 0 }}>Release in</div>
          <div className="wb-countdown" aria-live="off">{left ?? "date reached"}</div>
          <div className="wb-note">{left ? upcoming.targetBasis : "Waiting for an indexed 8-K Item 2.02 release; nothing is shown until it is filed."}</div>
        </div>
        <div className="wb-row" style={{ justifyContent: "flex-end" }}>
          <Pill tone={upcoming.status === "confirmed" ? "ok" : undefined}>{upcoming.status === "confirmed" ? "Date confirmed" : "Date expected, not confirmed"}</Pill>
        </div>
      </div>
      <p className="wb-sub" style={{ margin: "6px 0 0" }}>
        {day(upcoming.date)}{upcoming.dateEnd && upcoming.dateEnd !== upcoming.date ? ` – ${day(upcoming.dateEnd)}` : ""} · {upcoming.time} · {upcoming.fiscalPeriod}
      </p>
      <div className="wb-row" style={{ marginTop: 4 }}>
        {upcoming.sourceName && <span className="wb-pv" title={upcoming.retrievedAt ? `retrieved ${stamp(upcoming.retrievedAt)}` : undefined}>{upcoming.sourceName}</span>}
        {upcoming.announcement && (
          <button type="button" className="wb-pv" onClick={() => openSource({ ticker: issuer, accession: upcoming.announcement!.accession, documentId: upcoming.announcement!.documentId, chunkId: upcoming.announcement!.chunkId })}>
            Company announcement · {upcoming.announcement.form} filed {upcoming.announcement.filingDate}</button>
        )}
      </div>
    </section>
  );
}

function Released({ state, issuer }: { state: EventDerivation; issuer: string }) {
  const openSource = useOpenInCF();
  const metrics = useIssuerMetrics(issuer, "quarterly");
  const release = state.release;
  if (!release) return null;
  const tiles = [["revenue", "Revenue · latest filed quarter"], ["eps", "Diluted EPS · latest filed quarter"]] as const;
  return (
    <section role="group" aria-label="Released">
      <div className="wb-fi">
        <span className="when">{release.date}</span>
        <span className="ttl">{release.title}</span>
        <span className="meta">
          <span className="wb-pv">{release.dateBasis === "release_date" ? "release date" : "SEC filing date"}</span>
          {release.session && <span className="wb-pv">{release.session}</span>}
          {release.fiscalPeriod && <span className="wb-note">{release.fiscalPeriod} (as printed)</span>}
          <button type="button" className="wb-btn" onClick={() => openSource({ ticker: issuer, accession: release.accession, documentId: release.documentId ?? undefined, chunkId: release.chunkId ?? undefined })}>
            Open the release in CF</button>
        </span>
      </div>
      {metrics.isError || metrics.isLoading ? <SourceState query={metrics} what={`${issuer} filed results`} /> : metrics.data && (
        <div className="wb-grid" style={{ marginTop: 8 }}>
          {tiles.map(([key, label]) => {
            const row = metrics.data!.rows.find((entry) => entry.key === key);
            if (!row || row.latest.value === null || row.latest.value === undefined) return <Tile key={key} label={label} value="—" foot={row?.latest.reason ?? "not filed yet"} tone="na" />;
            return (
              <Tile key={key} label={label} tone="ok"
                value={<EvidenceValue id={row.latest.evidence_id} bundle={metrics.data!.bundle}>{metric(row.latest.value, row.display, row.latest.unit)}</EvidenceValue>}
                foot={<>{row.latest.period_label ?? row.latest.period_end} · YoY {change(row.yoy.value, row.yoy.unit)} · vs consensus n/a</>} />
            );
          })}
          <Tile label="Reaction vs implied move" value="n/a" foot="No options-implied move source" tone="na" />
        </div>
      )}
      <p className="wb-note" style={{ marginTop: 6 }}>Tiles show the latest quarter in the filed metrics, which can predate this release until its 10-Q or 8-K facts are indexed.</p>
    </section>
  );
}

function TenQ({ state, issuer }: { state: EventDerivation; issuer: string }) {
  const openSource = useOpenInCF();
  if (state.phase === "10q" && state.tenQ) {
    return (
      <div className="wb-fi" aria-label="10-Q filed">
        <span className="when">{state.tenQ.date}</span>
        <span className="ttl">{state.tenQ.form} filed · accepted {stamp(state.tenQ.acceptedAt)}</span>
        <span className="meta">
          <button type="button" className="wb-btn" onClick={() => openSource({ ticker: issuer, form: "10-Q" })}>Open latest 10-Q in CF</button>
          <span className="wb-note">A 10-Q risk-factor comparison is not available yet; the change view covers 10-K Item 1A only.</span>
        </span>
      </div>
    );
  }
  if (state.release) {
    return <p className="wb-note">10-Q: not in the indexed recent-filings feed since this release{state.undatedTenQ ? ` (${state.undatedTenQ} 10-Q row without an acceptance time is not used)` : ""}.</p>;
  }
  return null;
}

export function EVTWindow() {
  const { issuer } = useWindowScope();
  const openFn = useOpenFunction();
  const now = useNow(30_000);
  const calendar = useEarningsCalendar([issuer]);
  const reported = useReported([issuer]);
  const filings = useRecentFilings(issuer);
  const sources = [
    { query: calendar, what: `${issuer} earnings calendar` },
    { query: reported, what: `${issuer} earnings releases` },
    { query: filings, what: `${issuer} recent filings` },
  ];
  const loading = sources.some((source) => source.query.isLoading);
  const failed = sources.filter((source) => source.query.isError);
  const state = deriveEventState({ issuer, now, calendar: calendar.data?.earnings, reported: reported.data?.events, filings: filings.rows });

  return (
    <div className="wb">
      <div className="wb-row wb-between">
        <span className="wb-big">{issuer} · {PHASE_LABEL[state.phase]}</span>
        <button type="button" className="wb-btn" onClick={() => openFn("NOTE")}>Thesis checklist</button>
      </div>
      <Steps phase={loading ? "none" : state.phase} />
      {failed.map((source) => <SourceState key={source.what} query={source.query} what={source.what} />)}
      {failed.length > 0 && <p className="wb-note">The state below uses only the sources that loaded.</p>}
      {loading ? <p className="wb-state" role="status">Loading {issuer} calendar, releases and filings…</p> : (
        <>
          {state.phase === "none" && <Empty>No scheduled print and no indexed earnings release for {issuer} in the sources. {calendar.data?.message}</Empty>}
          {state.phase === "upcoming" && <Upcoming state={state} now={now} issuer={issuer} />}
          {(state.phase === "released" || state.phase === "10q") && (
            <>
              <Released state={state} issuer={issuer} />
              <TenQ state={state} issuer={issuer} />
              {state.upcoming && <p className="wb-note">Next print: {day(state.upcoming.date)} · {state.upcoming.time} ({state.upcoming.status}).</p>}
            </>
          )}
        </>
      )}
      <NotAvailable title="Consensus bar, frozen snapshot, implied move and live call">
        The pre-print bar and its frozen snapshot need consensus estimates (gate G3); the implied move needs an options feed; the call state
        needs transcripts, which are outside the corpus. None is estimated.
      </NotAvailable>
    </div>
  );
}
