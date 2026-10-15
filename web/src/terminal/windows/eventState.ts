// EVT event state, derived only from real sources and the real clock
// (phase 3 spec A13, prototype inventory §5.3):
//   upcoming  — the calendar's next scheduled print (date, session, status,
//               and the company filing that announced the date, if any);
//   released  — an 8-K Item 2.02 earnings exhibit in the indexed corpus
//               (/api/calendar/earnings/reported);
//   10-Q filed — a 10-Q in the indexed recent-filings feed accepted on or
//               after that release.
// Consensus freeze, call-live and T+1 revision states need external feeds
// (estimates, transcripts) and are never derived here.
import type { EarningsEvent } from "../../features/calendar/models";
import type { ReportedEarningsEvent } from "../../features/reported-earnings/models";
import type { RecentFiling } from "./dataB";
import { daysBetween, newYorkDate } from "./sharedB";

export type EventPhase = "upcoming" | "released" | "10q" | "none";
export type ReleaseSession = "Before open" | "After close" | "Time unannounced";

/** A release stays the current event for this many days after it is filed. */
export const POST_PRINT_DAYS = 45;
/** An upcoming print this close takes over from a release older than a day. */
export const PRE_PRINT_DAYS = 14;

export interface UpcomingPrint {
  date: string;
  dateEnd: string | null;
  time: EarningsEvent["time"];
  status: EarningsEvent["status"];
  fiscalPeriod: string;
  sourceName: string | null;
  retrievedAt: string | null;
  /** The instant the countdown runs to, and what that instant means. */
  target: Date;
  targetBasis: string;
  /** The indexed company filing that announced this date, when one exists. */
  announcement: { accession: string; documentId: number; chunkId: number; filingDate: string; form: string } | null;
}

export interface ReleaseFact {
  date: string;
  dateBasis: "release_date" | "filing_date";
  session: ReleaseSession | null;
  fiscalPeriod: string | null;
  filingDate: string;
  accession: string;
  documentId: number | null;
  chunkId: number | null;
  item: string | null;
  title: string;
  origin: "indexed 8-K Item 2.02";
}

export interface TenQFact {
  acceptedAt: string;
  date: string;
  form: string;
}

export interface EventDerivation {
  phase: EventPhase;
  today: string;
  upcoming: UpcomingPrint | null;
  release: ReleaseFact | null;
  tenQ: TenQFact | null;
  /** 10-Q rows the feed lists without an acceptance time (not used for state). */
  undatedTenQ: number;
}

export interface EventInputs {
  issuer: string;
  now: Date;
  calendar: readonly EarningsEvent[] | undefined;
  reported: readonly ReportedEarningsEvent[] | undefined;
  filings: readonly RecentFiling[] | undefined;
}

/** The UTC instant of a New York wall-clock time on a date. */
export function newYorkInstant(date: string, hour: number, minute: number): Date {
  const [year, month, dayOfMonth] = date.split("-").map(Number);
  const guess = Date.UTC(year, month - 1, dayOfMonth, hour, minute);
  // Read the New York wall clock at the guess and correct by the difference.
  const parts = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })
    .formatToParts(new Date(guess));
  const value = (type: string) => Number(parts.find((part) => part.type === type)?.value ?? 0);
  const wall = Date.UTC(value("year"), value("month") - 1, value("day"), value("hour"), value("minute"));
  return new Date(guess + (guess - wall));
}

/** Countdown target for a scheduled print and the basis shown with it. */
export function countdownTarget(date: string, time: EarningsEvent["time"]): { target: Date; basis: string } {
  if (time === "Before open") return { target: newYorkInstant(date, 9, 30), basis: "to the 09:30 ET open (before-open release; exact time not published)" };
  if (time === "After close") return { target: newYorkInstant(date, 16, 0), basis: "to the 16:00 ET close (after-close release; exact time not published)" };
  return { target: newYorkInstant(date, 0, 0), basis: "to the start of the release date (time of day not announced)" };
}

function upcomingPrint(events: readonly EarningsEvent[], today: string): UpcomingPrint | null {
  const next = events
    .filter((event) => event.status !== "reported" && event.date >= today)
    .sort((a, b) => a.date.localeCompare(b.date))[0];
  if (!next) return null;
  const { target, basis } = countdownTarget(next.date, next.time);
  return {
    date: next.date, dateEnd: next.date_end ?? next.provider_estimate?.date_end ?? null, time: next.time, status: next.status,
    fiscalPeriod: next.fiscal_period, sourceName: next.source_name ?? next.provider_estimate?.source_name ?? null,
    retrievedAt: next.retrieved_at ?? next.provider_estimate?.retrieved_at ?? null, target, targetBasis: basis,
    announcement: next.announcement?.source_kind === "indexed_sec"
      ? { accession: next.announcement.source.accession, documentId: next.announcement.source.document_id, chunkId: next.announcement.chunk_id,
        filingDate: next.announcement.source.filing_date, form: next.announcement.source.form }
      : null,
  };
}

/** The release session a source states for a release date: the reported
 *  feed's own release time, else a calendar row for the same date whose
 *  session is published. Null when no source states it. */
export function releaseSession(event: Pick<ReportedEarningsEvent, "date" | "date_basis" | "release_time">, calendar: readonly EarningsEvent[]): { session: ReleaseSession; source: string } | null {
  if (event.release_time === "Before open" || event.release_time === "After close") return { session: event.release_time, source: "earnings exhibit" };
  if (event.date_basis !== "release_date") return null;
  const row = calendar.find((entry) => entry.date === event.date && entry.status !== "reported" && (entry.time === "Before open" || entry.time === "After close"));
  if (!row || (row.time !== "Before open" && row.time !== "After close")) return null;
  return { session: row.time, source: row.announcement ? "company announcement" : row.source_name ?? "calendar provider" };
}

/** Earnings releases in the indexed corpus (8-K Item 2.02 exhibits). Calendar
 *  announcements only confirm upcoming dates and are not releases. */
function releases(events: readonly EarningsEvent[], reported: readonly ReportedEarningsEvent[], today: string): ReleaseFact[] {
  return reported
    .filter((event) => event.date <= today)
    .map((event): ReleaseFact => ({ date: event.date, dateBasis: event.date_basis, session: releaseSession(event, events)?.session ?? null,
      fiscalPeriod: event.fiscal_period, filingDate: event.filing_date, accession: event.source.accession, documentId: event.source.document_id,
      chunkId: event.chunk_id, item: null, title: event.title, origin: "indexed 8-K Item 2.02" }))
    .sort((a, b) => b.date.localeCompare(a.date) || b.filingDate.localeCompare(a.filingDate));
}

/** Derive the earnings-event state for one issuer at `now`. */
export function deriveEventState(inputs: EventInputs): EventDerivation {
  const issuer = inputs.issuer.toUpperCase();
  const today = newYorkDate(inputs.now);
  const events = (inputs.calendar ?? []).filter((event) => event.ticker.toUpperCase() === issuer);
  const reported = (inputs.reported ?? []).filter((event) => event.ticker.toUpperCase() === issuer);
  const upcoming = upcomingPrint(events, today);
  const release = releases(events, reported, today)[0] ?? null;

  const tenQs = (inputs.filings ?? []).filter((row) => row.ticker.toUpperCase() === issuer && /^10-Q/.test(row.form));
  const dated = tenQs
    .filter((row) => row.acceptance_datetime && Number.isFinite(Date.parse(row.acceptance_datetime)))
    .map((row) => ({ acceptedAt: row.acceptance_datetime!, date: newYorkDate(new Date(row.acceptance_datetime!)), form: row.form }));
  const tenQ = release
    ? dated.filter((row) => row.date >= release.filingDate && row.date <= today).sort((a, b) => a.date.localeCompare(b.date))[0] ?? null
    : null;

  let phase: EventPhase = "none";
  const sinceRelease = release ? daysBetween(release.date, today) : null;
  const untilPrint = upcoming ? daysBetween(today, upcoming.date) : null;
  const releaseIsCurrent = release !== null && sinceRelease !== null && sinceRelease <= POST_PRINT_DAYS &&
    (untilPrint === null || untilPrint > PRE_PRINT_DAYS || sinceRelease <= 1);
  if (releaseIsCurrent) phase = tenQ ? "10q" : "released";
  else if (upcoming) phase = "upcoming";
  else if (release) phase = tenQ ? "10q" : "released";

  return { phase, today, upcoming, release, tenQ, undatedTenQ: tenQs.length - dated.length };
}

/** "2d 05h 40m" until the target, or null once it has passed. */
export function countdownText(target: Date, now: Date): string | null {
  const ms = target.getTime() - now.getTime();
  if (ms <= 0) return null;
  const minutes = Math.floor(ms / 60_000);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  const rest = minutes % 60;
  return `${days}d ${String(hours).padStart(2, "0")}h ${String(rest).padStart(2, "0")}m`;
}
