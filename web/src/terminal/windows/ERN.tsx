// ERN · Earnings history. Real actuals and dates only:
//   releases — indexed 8-K Item 2.02 exhibits (/api/calendar/earnings/reported),
//              each opening its passage in CF, with the fiscal period as printed;
//   actuals  — eight filed quarters of revenue, diluted EPS and net income
//              (/api/companies/{t}/metrics?mode=quarterly), each with evidence;
//   next print — the calendar's next scheduled date.
// The next-day move is shown only when a source states the release session,
// and then with the two daily bars (dates and closes) it comes from.
// Estimates and surprise are not available (no estimates source, gate G3;
// surprise rule pending, PENDING-APPROVALS Q1).
import type { ReportedEarningsEvent } from "../../features/reported-earnings/models";
import { useWindowScope } from "../WindowScope";
import { useDailyBars, useEarningsCalendar, useIssuerMetrics, useReported } from "./dataB";
import { deriveEventState, releaseSession } from "./eventState";
import { releaseMove } from "./marketMove";
import { periodColumns, pointsByPeriod } from "./periods";
import { Empty, EvidenceValue, NotAvailable, Pill, SourceState, day, metric, newYorkDate, percent, perShare, useOpenFunction, useOpenInCF } from "./sharedB";

const ACTUAL_ROWS = [["revenue", "Revenue"], ["eps", "Diluted EPS"], ["net_income", "Net income"]] as const;

function Actuals({ issuer }: { issuer: string }) {
  const query = useIssuerMetrics(issuer, "quarterly");
  if (query.isError || query.isLoading) return <SourceState query={query} what={`${issuer} quarterly actuals`} />;
  const data = query.data;
  if (!data) return null;
  const rows = ACTUAL_ROWS.flatMap(([key, label]) => {
    const row = data.rows.find((entry) => entry.key === key);
    return row ? [{ label, row, points: pointsByPeriod(row) }] : [];
  });
  // Quarters newest first, each value matched by its period, never by position.
  const quarters = periodColumns(rows.map((entry) => entry.row));
  if (!rows.length || !quarters.length) return <Empty>No filed quarterly revenue or EPS for {issuer}. {data.message}</Empty>;
  return (
    <div className="wb-tw">
      <table className="wb-t" aria-label="Quarterly actuals">
        <caption className="wb-note">Last {quarters.length} filed {quarters.length === 1 ? "quarter" : "quarters"}, newest first</caption>
        <thead>
          <tr><th scope="col">Quarter</th>{rows.map((entry) => <th scope="col" key={entry.label}>{entry.label}</th>)}<th scope="col">EPS est.</th><th scope="col">Surprise</th></tr>
        </thead>
        <tbody>
          {quarters.map((period) => {
            return (
              <tr key={period.key}>
                <td>{period.label ?? "—"}<small>{period.start && period.end ? `${period.start} to ${period.end}` : period.end ?? ""}</small></td>
                {rows.map(({ label, row, points }) => {
                  const point = points.get(period.key);
                  if (!point || point.value === null || point.value === undefined) return <td key={label} className="na" title={point?.reason ?? "No filed value"}>—</td>;
                  const text = metric(point.value, row.display, point.unit);
                  return <td key={label}><EvidenceValue id={point.evidence_id} bundle={data.bundle} label={`${label}, ${period.label ?? "quarter"}: ${text}`}>{text}</EvidenceValue></td>;
                })}
                <td className="na" title="No estimates source (gate G3)">n/a</td>
                <td className="na" title="Surprise rule pending (PENDING-APPROVALS Q1)">n/a</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function MoveCell({ event, session, bars, today, loading }: {
  event: ReportedEarningsEvent;
  session: ReturnType<typeof releaseSession>;
  bars: Parameters<typeof releaseMove>[0] | undefined;
  today: string;
  loading: boolean;
}) {
  if (!session) return <span className="wb-note" title="No source states whether this release came before the open or after the close.">n/a · release time not stated</span>;
  if (loading) return <span className="wb-note">reading bars…</span>;
  if (!bars) return <span className="wb-note">daily bars unavailable</span>;
  const move = releaseMove(bars, event.date, session.session, today);
  if (!move.ok) return <span className="wb-note" title={move.reason}>n/a · {move.reason}</span>;
  return (
    <span title={`Close ${move.base.date} ${perShare(move.base.close)} → close ${move.reaction.date} ${perShare(move.reaction.close)} · session from ${session.source}`}>
      <b className={move.change >= 0 ? "wb-up" : "wb-down"}>{percent(move.change, 1, true)}</b>
      <small>{move.base.date} {perShare(move.base.close)} → {move.reaction.date} {perShare(move.reaction.close)}</small>
    </span>
  );
}

function Releases({ issuer }: { issuer: string }) {
  const openSource = useOpenInCF();
  const openFn = useOpenFunction();
  const reported = useReported([issuer]);
  const calendar = useEarningsCalendar([issuer]);
  const today = newYorkDate(new Date());
  const events = reported.data?.events.filter((event) => event.ticker.toUpperCase() === issuer) ?? [];
  const sessions = new Map(events.map((event) => [event.id, releaseSession(event, calendar.data?.earnings ?? [])]));
  const wantBars = [...sessions.values()].some(Boolean);
  const bars = useDailyBars(issuer, wantBars);
  const upcoming = deriveEventState({ issuer, now: new Date(), calendar: calendar.data?.earnings, reported: undefined, filings: undefined }).upcoming;
  return (
    <section role="group" aria-label="Earnings releases">
      <div className="wb-h">Earnings releases · indexed 8-K Item 2.02 exhibits {reported.data && <span className="wb-pv" title={reported.data.coverage_note}>{reported.data.source}</span>}</div>
      {calendar.isError ? <SourceState query={calendar} what={`${issuer} earnings calendar`} /> : upcoming && (
        <div className="wb-row" style={{ marginBottom: 6 }}>
          <Pill tone="live">Next print {day(upcoming.date)}{upcoming.dateEnd && upcoming.dateEnd !== upcoming.date ? ` – ${day(upcoming.dateEnd)}` : ""} · {upcoming.time}</Pill>
          <Pill tone={upcoming.status === "confirmed" ? "ok" : undefined}>{upcoming.status === "confirmed" ? "confirmed" : "expected, not confirmed"}</Pill>
          {upcoming.sourceName && <span className="wb-note">{upcoming.sourceName}</span>}
          <button type="button" className="wb-btn" onClick={() => openFn("EVT")}>Open EVT</button>
        </div>
      )}
      {reported.isError || reported.isLoading ? <SourceState query={reported} what={`${issuer} earnings releases`} /> : !events.length ? (
        <Empty>No indexed earnings release for {issuer} in the inspected window. {reported.data?.coverage_note}</Empty>
      ) : (
        <div className="wb-tw">
          <table className="wb-t" aria-label="Earnings releases">
            <thead><tr><th scope="col">Date</th><th scope="col" className="l">Fiscal period (as printed)</th><th scope="col" className="l">Session</th><th scope="col">Next-day move</th><th scope="col" className="l">Source</th></tr></thead>
            <tbody>
              {events.map((event) => {
                const session = sessions.get(event.id) ?? null;
                return (
                  <tr key={event.id}>
                    <td title={event.date_note}>{event.date}<small>{event.date_basis === "release_date" ? "release date" : "SEC filing date"}</small></td>
                    <td className="l wrap">{event.fiscal_period ?? "not printed in the inspected passages"}</td>
                    <td className="l">{session ? `${session.session}` : "not stated"}{session && <small>{session.source}</small>}</td>
                    <td><MoveCell event={event} session={session} bars={bars.data?.bars} today={today} loading={bars.isLoading} /></td>
                    <td className="l"><button type="button" className="wb-pv" title={event.title}
                      onClick={() => openSource({ ticker: issuer, accession: event.source.accession, documentId: event.source.document_id, chunkId: event.chunk_id })}>
                      {event.source.form} filed {event.filing_date}</button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {wantBars && bars.isError && <SourceState query={bars} what={`${issuer} daily bars`} />}
    </section>
  );
}

export function ERNWindow() {
  const { issuer } = useWindowScope();
  return (
    <div className="wb">
      <NotAvailable title="Estimates and surprise">
        There is no consensus estimates source (provider access pending, gate G3), and the surprise rule, including its near-zero
        suppression, awaits approval (PENDING-APPROVALS Q1). Beat counts and surprise percentages are therefore not shown.
      </NotAvailable>
      <Releases issuer={issuer} />
      <section role="group" aria-label="Filed quarterly actuals">
        <div className="wb-h">Filed actuals · by quarter</div>
        <Actuals issuer={issuer} />
      </section>
      <details className="wb-defs">
        <summary>Definitions</summary>
        <p>Next-day move is a market fact from daily split-adjusted closes: for an after-close release, the release-day close to the next
          session&apos;s close; for a before-open release, the prior session&apos;s close to the release-day close. It is shown only when a source
          states the session, always with both bar dates and closes. Actuals are filed GAAP values; quarters are the filing engine&apos;s periods.</p>
      </details>
    </div>
  );
}
