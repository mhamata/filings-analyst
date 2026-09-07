import { addDays, type CalendarKind, type EarningsEvent, type EconomicEvent } from "./models";
import { safeSourceUrl } from "../documents/SourceLink";

const textValue = (value: string) => value.replace(/\\/g, "\\\\").replace(/\r\n|\r|\n/g, "\\n").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, "");
const stamp = (value: Date) => value.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
const dateValue = (value: string) => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || new Date(`${value}T12:00:00Z`).toISOString().slice(0, 10) !== value) throw new Error("This event date cannot be exported.");
  return value.replace(/-/g, "");
};

// RFC 5545 folds at 75 UTF-8 octets, never in the middle of a character.
export function foldCalendarLine(value: string): string {
  const encoder = new TextEncoder();
  let output = "", line = "", length = 0;
  for (const character of value) {
    const size = encoder.encode(character).length;
    if (length + size > 75) { output += `${line}\r\n`; line = " "; length = 1; }
    line += character; length += size;
  }
  return output + line;
}

/** Convert the agency's Eastern wall time to UTC using the date's DST rule. */
export function easternReleaseTime(date: string, time: string): Date {
  dateValue(date);
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) throw new Error("This release time cannot be exported.");
  const wall = Date.parse(`${date}T${time}:00Z`);
  const formatter = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  let guess = wall;
  for (let attempt = 0; attempt < 4; attempt++) {
    const parts = Object.fromEntries(formatter.formatToParts(new Date(guess)).map((part) => [part.type, part.value]));
    const shown = Date.parse(`${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}:00Z`);
    if (shown === wall) return new Date(guess);
    guess += wall - shown;
  }
  throw new Error("The release time falls in a daylight-saving gap. Check the source schedule.");
}

export function eventCalendarFile(event: EarningsEvent | EconomicEvent, kind: CalendarKind, synthetic: boolean, now = new Date()): string {
  const earnings = kind === "earnings" ? event as EarningsEvent : null;
  const economic = kind === "economic" ? event as EconomicEvent : null;
  const title = `${synthetic ? "DEMO · " : ""}${earnings ? `${earnings.ticker} earnings (${earnings.status})` : economic!.title}`;
  const source = safeSourceUrl(event.source_url);
  const timing = earnings ? `${earnings.time}. ${earnings.date_end ? "Possible date range; " : ""}Exact time not supplied; shown as an all-day entry.` :
    `Agency schedule: ${economic!.agency}. ${economic!.time ? `${economic!.time} Eastern Time.` : "Release time unverified; shown as an all-day entry."}`;
  const description = [synthetic ? "SYNTHETIC DEMO EVENT. This is not a real company or agency schedule." : "Schedule snapshot from Filings Analyst.", timing,
    event.source_name ?? "", event.data_note ?? "", event.retrieved_at ? `Source checked ${event.retrieved_at}.` : "",
    "Dates may change. This imported event does not update automatically. Reminder delivery follows your calendar settings.", source ?? ""].filter(Boolean).join("\n");
  const lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Filings Analyst//Calendar Events//EN", "CALSCALE:GREGORIAN", "BEGIN:VEVENT",
    `UID:${synthetic ? "demo" : "live"}-${kind}-${encodeURIComponent(event.id)}@filings-analyst.local`, `DTSTAMP:${stamp(now)}`];
  if (economic && typeof economic.time === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(economic.time)) {
    // A release is a point in time. Do not manufacture a one-hour duration.
    lines.push(`DTSTART:${stamp(easternReleaseTime(event.date, economic.time))}`);
  } else {
    const end = earnings?.date_end ?? event.date;
    dateValue(end);
    if (end < event.date) throw new Error("This event has an invalid date range.");
    lines.push(`DTSTART;VALUE=DATE:${dateValue(event.date)}`, `DTEND;VALUE=DATE:${dateValue(addDays(end, 1))}`);
  }
  lines.push(`SUMMARY:${textValue(title)}`, `DESCRIPTION:${textValue(description)}`, `STATUS:${synthetic || earnings?.status === "expected" ? "TENTATIVE" : "CONFIRMED"}`, "TRANSP:TRANSPARENT");
  if (source) lines.push(`URL:${source}`);
  lines.push("BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-P1D", `DESCRIPTION:${textValue(title)}`, "END:VALARM", "END:VEVENT", "END:VCALENDAR");
  return `${lines.map(foldCalendarLine).join("\r\n")}\r\n`;
}

export function downloadCalendarEvent(event: EarningsEvent | EconomicEvent, kind: CalendarKind, synthetic: boolean): void {
  const content = eventCalendarFile(event, kind, synthetic);
  const url = URL.createObjectURL(new Blob([content], { type: "text/calendar;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `${synthetic ? "demo-" : ""}${kind}-${event.date}.ics`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
