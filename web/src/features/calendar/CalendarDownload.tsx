import { useState } from "react";
import { downloadCalendarEvent } from "./export";
import type { CalendarKind, EarningsEvent, EconomicEvent } from "./models";

export function CalendarDownload({ event, kind, synthetic }: { event: EarningsEvent | EconomicEvent; kind: CalendarKind; synthetic: boolean }) {
  const [notice, setNotice] = useState("");
  return <><button type="button" title="Download an event with a one-day reminder for your calendar" onClick={() => {
    try { downloadCalendarEvent(event, kind, synthetic); setNotice("Import the downloaded file into your calendar to use its one-day reminder. Dates won’t update automatically."); }
    catch (error) { setNotice(error instanceof Error ? error.message : "The calendar file could not be downloaded."); }
  }}>Add to calendar</button>{notice && <span className="calendar-download-note" role="status">{notice}</span>}</>;
}
