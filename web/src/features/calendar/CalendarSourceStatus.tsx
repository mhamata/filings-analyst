import { SourceLink } from "../documents/SourceLink";
import { dateLabel, type CalendarOut } from "./models";

function checkedAt(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Time unavailable" : date.toLocaleString("en-US", {
    timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric",
    hour: "numeric", minute: "2-digit", timeZoneName: "short",
  });
}

/** Keep source limitations visible without putting the full policy before every week. */
export function CalendarSourceStatus({ data, label = "Calendar source status" }: { data: CalendarOut; label?: string }) {
  const feeds = data.feeds ?? [];
  const available = feeds.filter((feed) => feed.availability === "healthy").length;
  return <section className="calendar-source-status" aria-label={label}>
    <div className="calendar-notice" role="note">
      <strong>{data.is_synthetic ? "DEMO · SYNTHETIC SCHEDULE" : data.source}</strong>
      {data.is_synthetic ? <span>Illustrative dates and figures. Demo reference date: {dateLabel(data.as_of)}.</span>
        : data.availability === "degraded" ? <span>Some sources are unavailable; available events are shown.</span>
        : data.availability === "unavailable" ? <span>Schedule sources are unavailable.</span> : null}
      <details className="calendar-feed-status">
        <summary>Sources and coverage{feeds.length > 0 && ` · ${available} of ${feeds.length} available`}</summary>
        {/* Preserve the complete provider policy here instead of repeating it above the schedule. */}
        <p>{data.message}</p>
        {data.is_synthetic && <p>Source: {data.source}. These are not verified release dates or financial figures.</p>}
        {data.coverage_start && data.coverage_end && <p>Schedule window: {dateLabel(data.coverage_start)}–{dateLabel(data.coverage_end)}</p>}
        {feeds.map((feed) => <div className="calendar-source-feed" key={feed.id}>
          <p><strong>{feed.name} · {feed.availability}</strong><br />{feed.message}</p>
          <p>{feed.event_count} events · Checked {checkedAt(feed.checked_at)}<br /><SourceLink url={feed.source_url} /></p>
        </div>)}
      </details>
    </div>
  </section>;
}
