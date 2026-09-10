import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { dateLabel, mondayOf, type CalendarKind, type CalendarOut } from "./models";
import { useCalendar } from "./useCalendar";
import { useCalendarView } from "./viewState";
import { useCalendarCompanyPage } from "./companySelection";

interface PreviewEvent { id: string; kind: CalendarKind; title: string; date: string; dateEnd?: string | null; time: string | null; status: string; ticker?: string }

export function upcomingPreview(data: CalendarOut, watchlist: string[]): PreviewEvent[] {
  const earnings: PreviewEvent[] = data.earnings.filter((event) => watchlist.includes(event.ticker) && event.status !== "reported" && (event.date_end ?? event.date) >= data.as_of)
    .map((event) => ({ id: event.id, kind: "earnings", title: `${event.ticker} earnings`, ticker: event.ticker, date: event.date, dateEnd: event.date_end, time: event.time, status: event.status }));
  const economic: PreviewEvent[] = data.economic.filter((event) => event.date >= data.as_of)
    .map((event) => ({ id: event.id, kind: "economic", title: event.title, date: event.date, time: event.time, status: event.agency }));
  // Known release times sort chronologically within a day. A coarse earnings
  // session never acquires a made-up hour just to position it in this preview.
  const timeOrder = (event: PreviewEvent) => event.time && /^\d{2}:\d{2}$/.test(event.time) ? event.time : "99:99";
  return [...earnings, ...economic].sort((left, right) => left.date.localeCompare(right.date) || timeOrder(left).localeCompare(timeOrder(right)) || left.title.localeCompare(right.title)).slice(0, 4);
}

export function CalendarPreview() {
  const query = useCalendar();
  const companyPage = useCalendarCompanyPage(query.runtimeKey);
  const data = !query.isError && query.data?.availability !== "unavailable" ? query.data : undefined;
  const events = data ? upcomingPreview(data, companyPage.symbols) : [];
  const open = (event?: PreviewEvent) => {
    if (event && data) {
      if (event.ticker) useAppStore.getState().setTicker(event.ticker);
      // These candidates already belong to this page. Preserve its group and
      // identity so a tracked-only company remains reachable after the jump.
      useCalendarView.setState({ kind: event.kind, economicView: "schedule", scope: companyPage.scope, highOnly: false, savedOnly: false, period: "upcoming",
        companySelectionIdentity: companyPage.identity,
        selectedWeek: mondayOf(event.date < data.as_of ? data.as_of : event.date), focusEventId: event.id });
    }
    useAppStore.getState().setWorkTab("calendar");
    useChatStore.getState().setMobile("work");
  };
  return <section className="sec calendar-preview" aria-label="Upcoming calendar preview">
    <div className="sec-h">Coming up <button type="button" onClick={() => open()}>Calendar</button></div>
    {data?.is_synthetic && <p className="faint">Synthetic demo schedule</p>}
    <p className="faint">{companyPage.pool.length ? `Earnings: companies ${companyPage.start + 1}–${companyPage.start + companyPage.symbols.length} of ${companyPage.pool.length} ${companyPage.scope === "watchlist" ? "watched" : "tracked"}.` : "No earnings companies selected."} Economic events use the connected schedule.</p>
    {events.map((event) => <button type="button" key={event.id} className="calendar-preview-event" title={event.title} onClick={() => open(event)}>
      <strong>{event.title}</strong><span>{dateLabel(event.date, true)}{event.dateEnd ? `–${dateLabel(event.dateEnd, true)}` : ""} · {event.time ?? "Release time unverified"}</span><small>{event.status}{event.kind === "economic" && event.time ? " · Eastern Time" : ""}</small>
    </button>)}
    {!events.length && <p className="faint">{query.isLoading ? "Loading schedules…" : !data ? "Schedules unavailable. Open Calendar for source status." : "No upcoming events for this company selection or the connected economic schedule."}</p>}
    {data?.availability === "degraded" && <p className="faint">Some sources are unavailable. See Calendar for coverage.</p>}
  </section>;
}
