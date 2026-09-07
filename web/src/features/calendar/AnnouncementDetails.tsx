import { openDocument } from "../documents/state";
import { SourceLink, safeSourceUrl } from "../documents/SourceLink";
import { dateLabel, type EarningsEvent } from "./models";

/** Keep the company's stated release date separate from a provider estimate. */
export function AnnouncementDetails({ event }: { event: EarningsEvent }) {
  const announcement = event.announcement;
  if (!announcement) return null;
  const source = announcement.source;
  const sourceUrl = safeSourceUrl(source.source_url);
  if (event.status !== "confirmed" || source.ticker !== event.ticker || announcement.release_date !== event.date || announcement.release_session !== event.time
    || event.fiscal_period !== (announcement.fiscal_period ?? "Period unannounced")
    || !source.accession || !Number.isInteger(source.document_id) || source.document_id <= 0 || !Number.isInteger(announcement.chunk_id) || announcement.chunk_id <= 0
    || !sourceUrl || !["www.sec.gov", "sec.gov"].includes(new URL(sourceUrl).hostname) || safeSourceUrl(event.source_url) !== sourceUrl) return <p role="alert">The announcement source does not match this calendar event. Refresh the schedule to verify the date.</p>;
  const estimate = event.provider_estimate;
  const differentDate = estimate && (event.date < estimate.date || event.date > (estimate.date_end ?? estimate.date));
  return <details className="calendar-context-details"><summary>Company announcement and date evidence</summary>
    <p><strong>Company-announced release: {dateLabel(announcement.release_date)}</strong> · {announcement.release_session}</p>
    <p>Printed fiscal period: {announcement.fiscal_period ?? "Not stated"}.</p>
    <blockquote>{announcement.source_excerpt}</blockquote>
    <p>{announcement.date_note}</p>
    <p>{source.form} filed {source.filing_date} · {source.accession}. SEC filing date is separate from the future results date.</p>
    <div className="calendar-actions"><button type="button" onClick={() => openDocument({ ticker: event.ticker, accession: source.accession, documentId: source.document_id, chunkId: announcement.chunk_id, form: source.form })}>Read exact date announcement</button><SourceLink url={source.source_url} /></div>
    {estimate && <section aria-label="Separate provider date estimate"><h4>{differentDate ? "Provider estimate differs" : "Separate provider estimate"}</h4>
      <p>{dateLabel(estimate.date)}{estimate.date_end && estimate.date_end !== estimate.date ? ` through ${dateLabel(estimate.date_end)}` : ""} · {estimate.source_name ?? "Date provider"}. The provider's fiscal period has not been verified.</p>
      {estimate.retrieved_at && <p>Provider checked {new Date(estimate.retrieved_at).toLocaleString("en-US", { timeZone: "UTC" })} UTC.</p>}<SourceLink url={estimate.source_url} />
    </section>}
    <p>Announcement source checked {new Date(announcement.checked_at).toLocaleString("en-US", { timeZone: "UTC" })} UTC. Dates can change; consult the source before the event.</p>
  </details>;
}
