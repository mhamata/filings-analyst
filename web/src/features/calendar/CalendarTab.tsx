// The schedule and company-research actions share the existing watchlist and
// question pipeline. No event text is inserted into the evidence collection.
import { useEffect } from "react";
import { useStore } from "zustand";
import { useChatStore } from "../../state/chat";
import { useAppStore } from "../../state/store";
import { addDays, dateLabel, inWeek, mondayOf, type CalendarKind, type CalendarOut, type EarningsEvent, type EconomicEvent } from "./models";
import { useSavedEvents } from "./savedEvents";
import { useCalendar } from "./useCalendar";
import { useCalendarViewStore } from "./viewState";
import { CalendarDownload } from "./CalendarDownload";
import { EconomicReleaseHistory } from "../economic-releases/EconomicReleaseHistory";
import { ReportedEarningsHistory } from "../reported-earnings/ReportedEarningsHistory";
import type { CalendarCompanyPage } from "./trackedCompanies";
import { useCalendarCompanyPage } from "./companySelection";
import { CalendarCompanyPager } from "./CalendarCompanyPager";
import { CalendarSourceStatus } from "./CalendarSourceStatus";
import { CalendarContextDetails } from "./CalendarContextDetails";
import { CalendarRiskContext } from "./CalendarRiskContext";
import { AnnouncementDetails } from "./AnnouncementDetails";
import { EconomicFilingMentions } from "../economic-mentions/EconomicFilingMentions";
import { useEconomicReleaseState } from "../economic-releases/state";
import type { ReleaseFamily } from "../economic-releases/models";
import { CalendarResearchAction } from "../research/CalendarResearchAction";
import "./calendar.css";

const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
// The API uses the same growth fraction as the company console (0.05 = 5%).
const signed = (value: number) => `${value > 0 ? "+" : ""}${number.format(value * 100)}%`;

// A schedule shortcut must identify a supported publisher and release family.
// Keep the matching rules explicit as more official readings are connected.
function publishedReadingFamily(event: EconomicEvent, synthetic: boolean): ReleaseFamily | null {
  if (synthetic) return null;
  if (event.agency === "DOL" && /(?:jobless|unemployment insurance).*claims/i.test(event.title)) return "jobless_claims";
  if (event.agency === "University of Michigan" && /^Consumer sentiment\b/i.test(event.title)) return "michigan_sentiment";
  if (event.agency === "BLS") {
    if (/^Consumer Price Index\b/i.test(event.title)) return "cpi";
    if (/^Producer Price Index\b/i.test(event.title)) return "ppi";
    if (/^Employment Situation\b/i.test(event.title)) return "employment";
  }
  if (event.agency === "Census") {
    if (/^Advance Monthly Sales for Retail and Food Services\b/i.test(event.title)) return "retail_sales";
    if (/^New Residential Construction\b/i.test(event.title)) return "housing_starts";
    if (/^Advance Report on Durable Goods\b/i.test(event.title)) return "durable_goods";
  }
  // Minutes and other Fed releases are separate from the committee decision.
  if (event.agency === "Federal Reserve" && /^FOMC (?:Meeting|decision)\b/i.test(event.title) && !/minutes/i.test(event.title)) return "fomc";
  if (event.agency === "BEA") {
    if (event.topic === "gdp") return "gdp";
    if (/income.*outlays/i.test(event.title)) return "personal_income";
  }
  return null;
}

function askAbout(ticker: string, question: string) {
  useAppStore.getState().setTicker(ticker);
  useAppStore.getState().setWorkTab("ask");
  useChatStore.getState().setMobile("work");
  void useChatStore.getState().ask(question);
}

function selectCompany(ticker: string) {
  useAppStore.getState().setTicker(ticker);
  useAppStore.getState().setEvidenceOpen(true);
  useChatStore.getState().setEtab("company");
  useChatStore.getState().setMobile("evid");
}

function jumpToEvent(id: string) {
  // Move focus as well as the viewport so keyboard users reach the details.
  const target = document.getElementById(`calendar-${id}`);
  target?.focus({ preventScroll: true });
  target?.scrollIntoView({ behavior: "auto", block: "nearest" });
}

function SaveEvent({ id }: { id: string }) {
  const saved = useSavedEvents((state) => state.ids.includes(id));
  const toggle = useSavedEvents((state) => state.toggle);
  return <button type="button" aria-pressed={saved} onClick={() => toggle(id)}>{saved ? "Saved in this browser" : "Save event"}</button>;
}

function SourceLink({ url, label = "Source announcement ↗" }: { url: string | null; label?: string }) {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "https:" || parsed.username || parsed.password) return null;
  } catch { return null; }
  return <a href={url} target="_blank" rel="noopener noreferrer">{label}</a>;
}

function EarningsCard({ event, synthetic, data, onSelectCompany = selectCompany }: { event: EarningsEvent; synthetic: boolean; data: CalendarOut; onSelectCompany?: (ticker: string) => void }) {
  const streaming = useChatStore((state) => state.streaming);
  return (
    <article className="calendar-event" aria-label={`${event.ticker} earnings on ${dateLabel(event.date)}`}>
      <div className="calendar-when"><time dateTime={event.date}>{dateLabel(event.date)}</time>{event.date_end && <span>through {dateLabel(event.date_end)}</span>}<span>{event.time}</span><span>Eastern Time</span></div>
      <div className="calendar-event-body">
        <div className="calendar-event-heading">
          <button type="button" className="chip mono" aria-label={`Open ${event.ticker} company`} onClick={() => onSelectCompany(event.ticker)}>{event.ticker}</button>
          <h3>{event.company}</h3><span className="badge">{event.fiscal_period}</span>
          <span className={`calendar-badge ${event.status}`}>{synthetic ? "Demo · " : ""}{event.status}</span>
        </div>
        <p className="calendar-context">{event.revenue_b === null && event.eps === null ? "Last-quarter figures are not available for this company." : <>
          {synthetic ? "Synthetic quarter context" : "Last reported quarter"}{event.context_period ? ` · ${event.context_period}` : ""}: {event.revenue_b !== null && <>revenue <strong>${number.format(event.revenue_b)}B</strong>{event.revenue_yoy !== null && ` (${signed(event.revenue_yoy)} y/y)`}</>}{event.revenue_b !== null && event.eps !== null && " · "}{event.eps !== null && <>diluted EPS <strong>${event.eps.toFixed(2)}</strong></>}.
        </>}</p>
        {event.expected_filings && <p className="calendar-context">{event.expected_filings}</p>}
        {event.data_note && <p className="calendar-context">{event.data_note}</p>}
        {event.source_name && <p className="calendar-context">Schedule: {event.source_name}{event.retrieved_at ? ` · Checked ${checkedAt(event.retrieved_at)}` : ""}</p>}
        {!synthetic && <AnnouncementDetails event={event} />}
        {event.context_source_name && <p className="calendar-context">Quarter figures: {event.context_source_name}</p>}
        {/* The legacy new_risks field has no source graph; the lazy heading comparison below retains its exact filing pair. */}
        {event.growth_streak !== null && <p className="calendar-context">Revenue growth streak: {event.growth_streak_basis === "at_least" ? "at least " : ""}{event.growth_streak} quarters</p>}
        <CalendarContextDetails event={event} />
        <CalendarRiskContext ticker={event.ticker} synthetic={synthetic} />
        <div className="calendar-actions">
          <SaveEvent id={event.id} />
          <CalendarDownload event={event} kind="earnings" synthetic={synthetic} />
          <button type="button" disabled={streaming} onClick={() => askAbout(event.ticker, `What changed in ${event.ticker}'s risk factors between its two latest 10-Ks?`)}>Ask what changed</button>
          <button type="button" disabled={streaming} onClick={() => askAbout(event.ticker, `Where does ${event.ticker}'s revenue come from?`)}>Revenue mix</button>
          {event.status === "reported" && <button type="button" disabled={streaming} onClick={() => askAbout(event.ticker, `What did ${event.ticker}'s latest earnings release say?`)}>Ask about earnings</button>}
          <SourceLink url={event.source_url} label={event.announcement ? "Company date announcement ↗" : "Date provider ↗"} />
          {event.context_source_url && <SourceLink url={event.context_source_url} label="Primary quarter source ↗" />}
        </div>
        <CalendarResearchAction source={{ kind: "schedule", eventKind: "earnings", event, data }} />
      </div>
    </article>
  );
}

function EconomicCard({ event, synthetic, data }: { event: EconomicEvent; synthetic: boolean; data: CalendarOut }) {
  const viewStore = useCalendarViewStore();
  const watchlist = useAppStore((state) => state.watchlist);
  const streaming = useChatStore((state) => state.streaming);
  const related = event.exposed_tickers.filter((ticker) => watchlist.includes(ticker));
  const publishedFamily = publishedReadingFamily(event, synthetic);
  return (
    <article className="calendar-event" aria-label={`${event.title} on ${dateLabel(event.date)}`}>
      <div className="calendar-when"><time dateTime={event.date}>{dateLabel(event.date)}</time><span>{event.time ? `${event.time} ET` : "Release time unverified"}</span><span>{event.agency}</span></div>
      <div className="calendar-event-body">
        <div className="calendar-event-heading"><h3>{event.title}</h3><span className={`calendar-badge ${event.importance}`} title={synthetic ? "Example classification" : "Editorial classification by Filings Analyst"}>{event.importance} importance{!synthetic && " · editorial"}</span></div>
        <p className="calendar-context">{event.description}</p>
        <p className="calendar-context">{synthetic ? "Synthetic previous value" : "Previous"}: <strong>{event.previous ?? "Not available"}</strong></p>
        {event.previous_reason && <p className="calendar-context">{event.previous_reason}</p>}
        {!synthetic && <p className="calendar-context">Actual: <strong>{event.actual ?? "Not available"}</strong>{event.actual_reason ? ` · ${event.actual_reason}` : ""}</p>}
        {/* Live sources provide matching passages; only demo fixtures carry example exposure associations. */}
        {synthetic ? <div className="calendar-exposure"><span>Example watchlist exposure</span>{related.length ? related.map((ticker) => (
          <button type="button" className="chip mono" key={ticker} disabled={streaming} aria-label={`Ask about ${ticker} exposure to ${event.topic}`} onClick={() => askAbout(ticker, `What do ${ticker}'s filed risk factors and market-risk disclosures say about ${event.topic}?`)}>{ticker}</button>
        )) : <span className="faint">No matching companies on your watchlist</span>}</div> : <EconomicFilingMentions topic={event.topic} tickers={watchlist} />}
        {event.source_name && <p className="calendar-context">{event.source_name}{event.retrieved_at ? ` · Checked ${checkedAt(event.retrieved_at)}` : ""}</p>}
        <div className="calendar-actions"><SaveEvent id={event.id} /><CalendarDownload event={event} kind="economic" synthetic={synthetic} />{publishedFamily && <button type="button" onClick={() => {
          useEconomicReleaseState.setState({ family: publishedFamily });
          viewStore.setState({ economicView: "published" });
        }}>Inspect earlier published readings</button>}<SourceLink url={event.source_url} label="Agency schedule ↗" /></div>
        <CalendarResearchAction source={{ kind: "schedule", eventKind: "economic", event, data }} />
      </div>
    </article>
  );
}

interface ScheduleItem { id: string; date: string; date_end?: string | null; label: string; time: string | null }

function checkedAt(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Time unavailable" : date.toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" });
}

const onDate = (event: ScheduleItem, date: string) => date >= event.date && date <= (event.date_end ?? event.date);

function CalendarSchedule({ data, companyPage, kind, onSelectCompany }: { data: CalendarOut; companyPage: CalendarCompanyPage; kind: CalendarKind; onSelectCompany?: (ticker: string) => void }) {
  const savedIds = useSavedEvents((state) => state.ids);
  // Shared view state survives research actions that open the Ask tab.
  const store = useCalendarViewStore();
  const view = useStore(store);
  const { highOnly, savedOnly, period, companySelectionIdentity } = view;
  // A membership or mode change can render before the query's reconciliation
  // effect. Old week/focus state must not jump within the newly selected data.
  const aligned = companyPage.runtimeKey === "pending" || companySelectionIdentity === companyPage.identity;
  const selectedWeek = aligned ? view.selectedWeek : null;
  const focusEventId = aligned ? view.focusEventId : null;
  const setHighOnly = (value: boolean) => store.setState({ highOnly: value });
  const setSavedOnly = (value: boolean) => store.setState({ savedOnly: value });
  const setSelectedWeek = (value: string | null) => store.setState({ selectedWeek: value });

  const earnings = data.earnings.filter((event) =>
    companyPage.symbols.includes(event.ticker) &&
    (period === "reported" ? event.status === "reported" : event.status !== "reported" && (event.date_end ?? event.date) >= data.as_of) &&
    (!savedOnly || savedIds.includes(event.id))).sort((a, b) => a.date.localeCompare(b.date) || a.ticker.localeCompare(b.ticker));
  const economic = data.economic.filter((event) => (!highOnly || event.importance === "high") &&
    (!savedOnly || savedIds.includes(event.id))).sort((a, b) => a.date.localeCompare(b.date) || (a.time ?? "99:99").localeCompare(b.time ?? "99:99"));
  const schedule: ScheduleItem[] = kind === "earnings" ? earnings.map((event) => ({ ...event, label: event.ticker })) : economic.map((event) => ({ ...event, label: event.title }));
  const nextScheduled = schedule.find((event) => (event.date_end ?? event.date) >= data.as_of);
  const firstDate = kind === "earnings" && period === "reported" ? schedule.at(-1)?.date : nextScheduled ? [nextScheduled.date, data.as_of].sort().at(-1) : undefined;
  const week = selectedWeek ?? mondayOf(firstDate ?? data.as_of);
  const days = Array.from({ length: 7 }, (_, index) => addDays(week, index));
  const weeklyEarnings = earnings.filter((event) => event.date < addDays(week, 7) && (event.date_end ?? event.date) >= week);
  const weeklyEconomic = economic.filter((event) => inWeek(event.date, week));
  const weeklyCount = kind === "earnings" ? weeklyEarnings.length : weeklyEconomic.length;
  const resetWeek = () => setSelectedWeek(null);
  useEffect(() => {
    if (!focusEventId || !document.getElementById(`calendar-${focusEventId}`)) return;
    jumpToEvent(focusEventId);
    store.setState({ focusEventId: null });
  }, [store, focusEventId, data, kind, week]);

  return (
    <>
      <div className="calendar-toolbar">
        {/* Company and period controls live above source loading so history remains reachable during a schedule outage. */}
        {kind === "economic" && <label><input type="checkbox" checked={highOnly} onChange={(event) => { setHighOnly(event.target.checked); resetWeek(); }} /> High importance only</label>}
        <label><input type="checkbox" checked={savedOnly} onChange={(event) => { setSavedOnly(event.target.checked); resetWeek(); }} /> Saved only</label>
      </div>
      {!data.is_synthetic && kind === "earnings" && <p className="calendar-footnote">Provider estimates may change; a missing date means unavailable coverage for the selected companies.</p>}
      <div className="calendar-week-toolbar">
        <h2 aria-live="polite">Week of {dateLabel(week)}</h2>
        <div className="calendar-actions">
          <button type="button" aria-label="Previous week" onClick={() => setSelectedWeek(addDays(week, -7))}>‹ Prev</button>
          <button type="button" onClick={() => setSelectedWeek(mondayOf(data.as_of))}>{data.is_synthetic ? "Demo date" : "Today"}</button>
          <button type="button" aria-label="Next week" onClick={() => setSelectedWeek(addDays(week, 7))}>Next ›</button>
          <button type="button" disabled={!schedule.length} onClick={resetWeek}>{period === "reported" && kind === "earnings" ? "Latest reported week" : "Next scheduled week"}</button>
        </div>
      </div>
      <div className="calendar-week" aria-label="Week overview">
        {days.map((date) => <div className={`calendar-day ${date === data.as_of ? "reference-day" : ""}`} key={date}>
          <time dateTime={date}>{dateLabel(date, true)}</time>
          {schedule.filter((event) => onDate(event, date)).map((event) => <button type="button" key={event.id} className="calendar-day-event" onClick={() => jumpToEvent(event.id)}><strong>{event.label}</strong><span>{event.date_end ? "Possible date · " : ""}{event.time ?? "Release time unverified"}</span></button>)}
          {!schedule.some((event) => onDate(event, date)) && <span className="calendar-no-events">No events</span>}
        </div>)}
      </div>
      <div className="calendar-list-heading"><h2>{kind === "earnings" ? (period === "reported" ? "Reported earnings" : "Upcoming earnings") : "Economic releases"}</h2><span aria-live="polite">{weeklyCount} {weeklyCount === 1 ? "event" : "events"} this week · {schedule.length} in this schedule</span></div>
      {!weeklyCount && <div className="calendar-empty" role="status"><strong>{!schedule.length ? "No events match these filters." : "No events scheduled for this week."}</strong><p>{!schedule.length ? "Try all companies, change the filters, or save an event first." : "Choose another week or jump to the next scheduled week."}</p></div>}
      {/* Live reported results use the independent indexed-exhibit history below; synthetic demo events retain this week view. */}
      <div className="calendar-event-list">
        {kind === "earnings" ? weeklyEarnings.map((event) => <div id={`calendar-${event.id}`} tabIndex={-1} key={event.id}><EarningsCard event={event} synthetic={data.is_synthetic} data={data} onSelectCompany={onSelectCompany} /></div>) : weeklyEconomic.map((event) => <div id={`calendar-${event.id}`} tabIndex={-1} key={event.id}><EconomicCard event={event} synthetic={data.is_synthetic} data={data} /></div>)}
      </div>
      {/* Preparation controls only save personal research; allowance applies to explicit filing questions. */}
      <p className="calendar-footnote">Times are in Eastern Time (America/New_York). Saved events stay in this browser; email and push reminders are not connected. Questions sent to the filing assistant use your question allowance. Saving a preparation does not send a question.</p>
    </>
  );
}

/** `fixedKind` hosts one calendar (terminal CAL or ECO window): no kind switch
 *  or page header. `onSelectCompany` replaces opening the classic company pane. */
/** `errorRole` lets a host announce a failed calendar load politely (the
 *  terminal reserves role="alert" for command refusals); classic keeps "alert". */
export function CalendarTab({ fixedKind, onSelectCompany, errorRole = "alert" }: { fixedKind?: CalendarKind; onSelectCompany?: (ticker: string) => void; errorRole?: "alert" | "status" } = {}) {
  const store = useCalendarViewStore();
  const view = useStore(store);
  const { economicView, scope, period } = view;
  const kind = fixedKind ?? view.kind;
  const query = useCalendar();
  const companyPage = useCalendarCompanyPage(query.runtimeKey);
  const data = query.data;
  // Reported sources validate their own workspace mode. A schedule outage
  // must not hide them; healthy demo schedules retain their illustrative cards.
  const showReportedHistory = kind === "earnings" && period === "reported" &&
    (query.isError || !(query.runtimeSynthetic ?? data?.is_synthetic));
  return (
    <section className={`view calendar-view${fixedKind ? " calendar-hosted" : ""}`} aria-label={fixedKind ? `${fixedKind === "earnings" ? "Earnings" : "Economic"} calendar` : "Calendar workspace"}>
      {!fixedKind && <header className="calendar-header"><div><span className="calendar-eyebrow">RESEARCH SCHEDULE</span><h1>Calendar</h1><p>Earnings and economic releases, with your watchlist in view.</p></div><span className="badge">Eastern Time</span></header>}
      <div className="calendar-toolbar">{!fixedKind && <div className="seg" role="group" aria-label="Calendar type">
        <button type="button" aria-pressed={kind === "earnings"} onClick={() => store.setState({ kind: "earnings", selectedWeek: null })}>Earnings</button>
        <button type="button" aria-pressed={kind === "economic"} onClick={() => store.setState({ kind: "economic", selectedWeek: null })}>Economic</button>
      </div>}{kind === "economic" && <div className="seg" role="group" aria-label="Economic view">
        <button type="button" aria-pressed={economicView === "schedule"} onClick={() => store.setState({ economicView: "schedule" })}>Schedule</button>
        <button type="button" aria-pressed={economicView === "published"} onClick={() => store.setState({ economicView: "published" })}>Published readings</button>
      </div>}{fixedKind && <span className="badge">Eastern Time</span>}</div>
      {kind === "earnings" && <div className="calendar-toolbar">
        <div className="seg" role="group" aria-label="Calendar companies">
          <button type="button" aria-pressed={scope === "watchlist"} onClick={() => store.setState({ scope: "watchlist", selectedWeek: null })}>Watchlist</button>
          <button type="button" aria-pressed={scope === "all"} onClick={() => store.setState({ scope: "all", selectedWeek: null })}>{data?.is_synthetic ? "All demo companies" : "Tracked companies"}</button>
        </div>
        <label>Period <select aria-label="Earnings period" value={period} onChange={(event) => store.setState({ period: event.target.value as typeof period, selectedWeek: null })}><option value="upcoming">Upcoming</option><option value="reported">Reported</option></select></label>
      </div>}
      {kind === "earnings" && <CalendarCompanyPager page={companyPage} />}
      {showReportedHistory ? <><ReportedEarningsHistory tickers={companyPage.symbols} /><p className="calendar-footnote">History covers the selected companies. Research actions use the normal question allowance.</p></> : kind === "economic" && economicView === "published" ? <EconomicReleaseHistory /> : query.isLoading ? <p className="calendar-empty" role="status">Loading the calendar…</p> : query.isError ? <div className="calendar-empty" role={errorRole}><h2>Calendar unavailable</h2><p>{query.error instanceof Error ? query.error.message : "The calendar could not be loaded."}</p><button type="button" onClick={() => void query.refetch()}>Retry calendar</button></div> : !data ? <p className="calendar-empty" role="status">Waiting for the workspace data mode.</p> : <>
        {/* Source policy and per-feed details now share one compact disclosure. */}
        {/* Hosted calendars (terminal CAL and ECO) can share a page, so each names its own region. */}
        <CalendarSourceStatus data={data} label={fixedKind ? `${fixedKind === "earnings" ? "Earnings" : "Economic"} calendar source status` : undefined} />
        {data.availability === "unavailable" ? <div className="calendar-empty" role="status"><h2>Live calendar sources are unavailable</h2><p>Release dates could not be loaded from the connected sources. Retry to check their availability.</p><button onClick={() => void query.refetch()}>Retry sources</button></div> : <CalendarSchedule key={`${data.source}-${data.is_synthetic}`} data={data} companyPage={companyPage} kind={kind} onSelectCompany={onSelectCompany} />}
      </>}
    </section>
  );
}
