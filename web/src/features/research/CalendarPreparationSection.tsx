import { useId, useState } from "react";
import { SourceLink } from "../documents/SourceLink";
import { openDocument } from "../documents/state";
import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { EconomicAttachment } from "./EconomicAttachment";
import type { EconomicOriginalAccess } from "./EconomicOriginalSources";
import { attachmentTitle } from "./InvestigationAttachment";
import type { InvestigationContent } from "./investigationModels";
import type { CalendarEventSnapshot, ReportedPublicationSnapshot } from "./calendarSnapshot";
import { CALENDAR_QUESTION_LIMIT, CALENDAR_RESEARCH_TEXT_LIMIT, createCalendarQuestion, normalizeCalendarPreparations,
  type CalendarPreparation, type CalendarQuestion, type CalendarPublication } from "./calendarPreparation";
import "./calendar-preparation.css";

export function calendarEventTitle(snapshot: CalendarEventSnapshot): string {
  return snapshot.kind === "earnings" ? `${snapshot.event.ticker} · ${snapshot.event.fiscal_period}` : snapshot.event.title;
}
export function calendarPublicationTitle(publication: CalendarPublication): string {
  return publication.snapshot.kind === "earnings" ? publication.snapshot.reported.event.title : publication.snapshot.economic.release.title;
}

/** Only retained source fields are rendered here. An opening, recovery review,
 * or version inspection must not fetch a replacement schedule or publication. */
export function CalendarEventView({ snapshot }: { snapshot: CalendarEventSnapshot }) {
  const { event, provenance } = snapshot;
  return <div className="calendar-retained-source">
    <h5>{calendarEventTitle(snapshot)}</h5>
    <p>{provenance.is_synthetic ? "Synthetic demo schedule" : "Retained calendar schedule"} · Captured {snapshot.savedAt}</p>
    <dl><div><dt>Scheduled date</dt><dd>{event.date}{snapshot.kind === "earnings" && snapshot.event.date_end && snapshot.event.date_end !== event.date ? ` through ${snapshot.event.date_end} · estimated window` : ""}</dd></div>
      <div><dt>Scheduled time</dt><dd>{event.time || "Time not stated"} · {provenance.timezone}</dd></div>
      <div><dt>Source at capture</dt><dd>{event.source_name || provenance.source} · {provenance.availability}</dd></div>
      <div><dt>Schedule as of</dt><dd>{provenance.as_of}</dd></div></dl>
    {snapshot.kind === "earnings" ? <>
      <p>Issuer: {snapshot.event.ticker} · {snapshot.event.company}. Schedule status: {snapshot.event.status}.</p>
      {snapshot.event.provider_estimate && <p>Retained provider estimate: {snapshot.event.provider_estimate.date}{snapshot.event.provider_estimate.date_end ? ` through ${snapshot.event.provider_estimate.date_end}` : ""} · {snapshot.event.provider_estimate.source_name || "Provider not named"}.</p>}
      {snapshot.event.announcement && <p>Retained announcement: {snapshot.event.announcement.release_date} · {snapshot.event.announcement.release_session}. {snapshot.event.announcement.date_note}</p>}
      {snapshot.event.context_period && <p>Earlier company context: {snapshot.event.context_period}; this is separate from the scheduled period.</p>}
    </> : <><p>Economic publisher: {snapshot.event.agency}. Topic: {snapshot.event.topic}. This publisher remains separate from the investigation company.</p><p>{snapshot.event.description}</p></>}
    {event.data_note && <p className="source-note">{event.data_note}</p>}
    <p className="source-note">This retained schedule does not establish a published result or current schedule. Source links may have changed since capture.</p>
    <SourceLink url={event.source_url} label="Calendar source ↗" />
    <details><summary>Complete captured calendar source</summary><p>{provenance.message}</p><pre>{JSON.stringify(snapshot, null, 2)}</pre></details>
  </div>;
}

function ReportedPublicationView({ reported }: { reported: ReportedPublicationSnapshot }) {
  const { event, provenance } = reported;
  const streaming = useChatStore((state) => state.streaming);
  const scopeSupported = useChatStore((state) => state.filingScopeSupported);
  const [notice, setNotice] = useState<string | null>(null);
  function askRelease() {
    if (useChatStore.getState().streaming || !useChatStore.getState().filingScopeSupported) return;
    useAppStore.getState().setTicker(event.ticker);
    useAppStore.getState().setWorkTab("ask");
    useChatStore.getState().setMobile("work");
    void useChatStore.getState().ask(`What financial results did ${event.ticker} report in the selected filing containing this earnings exhibit? Use the indexed passages in this filing.`, {
      ticker: event.ticker, filingScope: { ticker: event.ticker, accessions: [event.source.accession] },
    });
  }
  return <div className="calendar-retained-source">
    <h5>{event.title}</h5><p>{provenance.is_synthetic ? "Synthetic demo earnings publication" : "Retained indexed earnings exhibit"} · {event.ticker} · {event.company}</p>
    <dl><div><dt>Publication date</dt><dd>{event.release_date || "Release date not stated"}</dd></div>
      <div><dt>Publication time</dt><dd>{event.release_time ? `${event.release_time} · original source field, time unverified` : "Release time not stated"}</dd></div>
      <div><dt>History date basis</dt><dd>{event.date} · {event.date_basis === "release_date" ? "Release date" : "Filing date, not a known release date"}</dd></div>
      <div><dt>Filed</dt><dd>{event.filing_date}</dd></div><div><dt>Fiscal period</dt><dd>{event.fiscal_period || "Not stated"}</dd></div>
      <div><dt>Source identity</dt><dd>{event.source.form} · {event.source.accession} · {event.source.filename} · document {event.source.document_id} · passage {event.chunk_id}</dd></div></dl>
    <p>{event.date_note}</p><blockquote>{event.source_excerpt}</blockquote>
    <p>Captured {reported.savedAt}. Source checked {provenance.checked_at} · {provenance.availability}. This is the retained excerpt, not the complete document or a fresh source check.</p>
    <SourceLink url={event.source.source_url} label="Original earnings exhibit ↗" />
    {event.can_read && <div className="investigation-actions"><button type="button" onClick={() => {
      try { openDocument({ ticker: event.ticker, accession: event.source.accession, documentId: event.source.document_id, chunkId: event.chunk_id, form: event.source.form }); }
      catch { setNotice("The retained exhibit could not open. Its source excerpt and identity remain readable here."); }
    }}>Read exact retained exhibit</button><button type="button" disabled={streaming || !scopeSupported} onClick={askRelease}>Ask about this filing</button></div>}
    {event.can_read && <p className="source-note">Reading requests the identified document. Asking uses the full selected filing and its indexed exhibits; it is a new request, separate from this saved review.</p>}
    {notice && <p role="status">{notice}</p>}
    <details><summary>Complete captured earnings publication</summary><p>{provenance.coverage_note}</p><pre>{JSON.stringify(reported, null, 2)}</pre></details>
  </div>;
}

const reviewLabels: Record<CalendarQuestion["reviewStatus"], string> = { open: "Open", partly_addressed: "Partly addressed", addressed: "Addressed" };
const toggle = (ids: string[], id: string, selected: boolean) => selected ? [...ids, id] : ids.filter((entry) => entry !== id);

function QuestionText({ label, value, onChange }: { label: string; value: string; onChange?: (value: string) => void }) {
  const id = useId();
  return onChange ? <div><label>{label}<textarea rows={3} value={value} maxLength={CALENDAR_RESEARCH_TEXT_LIMIT} aria-describedby={id} onChange={(event) => onChange(event.target.value)} /></label>
    <small id={id}>{value.length.toLocaleString("en-US")} of {CALENDAR_RESEARCH_TEXT_LIMIT.toLocaleString("en-US")} characters</small></div>
    : <div className="calendar-question-text"><strong>{label}</strong><p>{value || "Not recorded."}</p></div>;
}

function PreparationQuestions({ preparation, content, onChange }: {
  preparation: CalendarPreparation; content: InvestigationContent; onChange?: (preparation: CalendarPreparation) => void;
}) {
  const [notice, setNotice] = useState<string | null>(null);
  function patchQuestion(question: CalendarQuestion, patch: Partial<CalendarQuestion>) {
    const next = { ...preparation, questions: preparation.questions.map((entry) => entry.id === question.id ? { ...entry, ...patch } : entry) };
    // A status is a deliberate assessment. Never silently downgrade it when a
    // required explanation or final source link is removed during editing.
    if (!normalizeCalendarPreparations([next], content.attachments)) {
      setNotice("Keep review text and at least one linked publication or review source for an addressed question. Partly addressed also needs what remains. Set status to Open before removing required context."); return;
    }
    setNotice(null); onChange?.(next);
  }
  return <div className="calendar-questions"><h5>Preparation questions · {preparation.questions.length} of {CALENDAR_QUESTION_LIMIT}</h5>
    {!preparation.questions.length && <p>No questions recorded yet. Add what you want to learn before reviewing a later publication.</p>}
    {preparation.questions.map((question, index) => {
      const canReview = Boolean(question.text.trim() && question.review.trim() && (question.publicationIds.length || question.evidenceAttachmentIds.length));
      const change = onChange ? (patch: Partial<CalendarQuestion>) => patchQuestion(question, patch) : undefined;
      return <article key={question.id} className="calendar-question" aria-label={`Preparation question ${index + 1}`}>
        <h6>Question {index + 1}</h6>
        <QuestionText label="Question to investigate" value={question.text} onChange={change && ((text) => change({ text }))} />
        <QuestionText label="My expectation before the event" value={question.expectation} onChange={change && ((expectation) => change({ expectation }))} />
        <fieldset><legend>Prior evidence for this question</legend>
          {!content.attachments.length && <p>No research attachments. Add saved evidence or answers in this investigation.</p>}
          {content.attachments.filter((entry) => onChange || question.priorAttachmentIds.includes(entry.id)).map((entry) => onChange
            ? <label key={entry.id}><input type="checkbox" checked={question.priorAttachmentIds.includes(entry.id)} onChange={(event) => change?.({ priorAttachmentIds: toggle(question.priorAttachmentIds, entry.id, event.target.checked) })} />{attachmentTitle(entry)}</label>
            : <p key={entry.id}>{attachmentTitle(entry)} · {entry.id}</p>)}
          {!onChange && !question.priorAttachmentIds.length && <p>None selected.</p>}
        </fieldset>
        <QuestionText label="My review after the event" value={question.review} onChange={change && ((review) => change({ review }))} />
        <QuestionText label="What remains to investigate" value={question.remaining} onChange={change && ((remaining) => change({ remaining }))} />
        <fieldset><legend>Publications used in my review</legend>
          {!preparation.publications.length && <p>No publications associated. Select a published earnings exhibit or economic release, then choose this exact preparation.</p>}
          {preparation.publications.filter((entry) => onChange || question.publicationIds.includes(entry.id)).map((entry, publicationIndex) => onChange
            ? <label key={entry.id}><input type="checkbox" checked={question.publicationIds.includes(entry.id)} onChange={(event) => change?.({ publicationIds: toggle(question.publicationIds, entry.id, event.target.checked) })} />Publication {publicationIndex + 1}: {calendarPublicationTitle(entry)} · selected {entry.selectedAt}</label>
            : <p key={entry.id}>{calendarPublicationTitle(entry)} · {entry.id}</p>)}
          {!onChange && !question.publicationIds.length && <p>None selected.</p>}
        </fieldset>
        <fieldset><legend>Other evidence used in my review</legend>
          {content.attachments.filter((entry) => onChange || question.evidenceAttachmentIds.includes(entry.id)).map((entry) => onChange
            ? <label key={entry.id}><input type="checkbox" checked={question.evidenceAttachmentIds.includes(entry.id)} onChange={(event) => change?.({ evidenceAttachmentIds: toggle(question.evidenceAttachmentIds, entry.id, event.target.checked) })} />{attachmentTitle(entry)}</label>
            : <p key={entry.id}>{attachmentTitle(entry)} · {entry.id}</p>)}
          {!content.attachments.length || !onChange && !question.evidenceAttachmentIds.length ? <p>None selected.</p> : null}
        </fieldset>
        {onChange ? <label>My review status<select value={question.reviewStatus} onChange={(event) => change?.({ reviewStatus: event.target.value as CalendarQuestion["reviewStatus"] })}>
          {Object.entries(reviewLabels).map(([value, label]) => <option key={value} value={value} disabled={value === "addressed" ? !canReview : value === "partly_addressed" ? !canReview || !question.remaining.trim() : false}>{label}</option>)}
        </select></label> : <p><strong>My review status: {reviewLabels[question.reviewStatus]}</strong></p>}
        <p className="source-note">Your assessment, not source verification. Addressed needs a question, review text and a linked publication or review source. Partly addressed also needs what remains.</p>
        {onChange && <button type="button" onClick={() => onChange({ ...preparation, questions: preparation.questions.filter((entry) => entry.id !== question.id) })}>Remove question from draft</button>}
      </article>;
    })}
    {onChange && <button type="button" disabled={preparation.questions.length >= CALENDAR_QUESTION_LIMIT} onClick={() => onChange({ ...preparation, questions: [...preparation.questions, createCalendarQuestion()] })}>Add preparation question</button>}
    {notice && <p role="status">{notice}</p>}
  </div>;
}

export function CalendarPreparationSection({ content, onChange, originalSourceAccess }: {
  content: InvestigationContent; onChange?: (patch: Partial<InvestigationContent>) => void; originalSourceAccess?: EconomicOriginalAccess;
}) {
  const preparations = content.calendarPreparations ?? [];
  const [notice, setNotice] = useState<string | null>(null);
  function changePreparation(next: CalendarPreparation) {
    const updated = preparations.map((entry) => entry.id === next.id ? next : entry);
    if (!normalizeCalendarPreparations(updated, content.attachments)) {
      setNotice("Keep a written explanation for each publication association and schedule observation. The original source and your last accepted explanation remain unchanged."); return;
    }
    setNotice(null); onChange?.({ calendarPreparations: updated });
  }
  if (!preparations.length && !onChange) return null;
  return <section className="calendar-preparation-section" aria-label="Calendar preparation and follow-through">
    <h4>Calendar preparation and follow-through <span className="badge">{preparations.length}</span></h4>
    <p>Questions, expectations, publication associations and review status are your personal judgment. Original source snapshots stay separate. No automatic event matching, monitoring or reminders are running.</p>
    {!preparations.length && <p>Start from an earnings or economic calendar event and choose this investigation. Later, explicitly associate a published release with the same preparation.</p>}
    {preparations.map((preparation, index) => <article className="calendar-preparation" key={preparation.id} aria-label={`Calendar preparation ${index + 1}: ${calendarEventTitle(preparation.event)}`}>
      <h5>Preparation {index + 1} · {calendarEventTitle(preparation.event)}</h5>
      <details><summary>Original schedule · {preparation.event.event.date}</summary><CalendarEventView snapshot={preparation.event} /></details>
      <PreparationQuestions preparation={preparation} content={content} onChange={onChange && changePreparation} />
      <h5>Associated publications · {preparation.publications.length}</h5>
      {!preparation.publications.length && <p>No publication has been associated. A scheduled date alone does not prove a result was published.</p>}
      {preparation.publications.map((publication, publicationIndex) => <details key={publication.id} className="calendar-publication"><summary>Publication {publicationIndex + 1} · {calendarPublicationTitle(publication)}</summary>
        <p className="source-note">Client association selected {publication.selectedAt}. Event-publication correspondence is not verified.</p>
        <QuestionText label="My association explanation" value={publication.note} onChange={onChange && ((note) => changePreparation({ ...preparation,
          publications: preparation.publications.map((entry) => entry.id === publication.id ? { ...entry, note } : entry) }))} />
        {publication.snapshot.kind === "economic" ? <EconomicAttachment economic={publication.snapshot.economic} originalSourceAccess={originalSourceAccess} /> : <ReportedPublicationView reported={publication.snapshot.reported} />}
      </details>)}
      {preparation.scheduleObservations.length > 0 && <><h5>Later schedule observations · {preparation.scheduleObservations.length}</h5>
        {preparation.scheduleObservations.map((observation, observationIndex) => <details key={observation.id}><summary>Schedule observation {observationIndex + 1} · {observation.snapshot.event.date}</summary>
          <p>Client-selected relationship, noted {observation.notedAt}. The original schedule remains unchanged.</p>
          <QuestionText label="My schedule observation explanation" value={observation.note} onChange={onChange && ((note) => changePreparation({ ...preparation,
            scheduleObservations: preparation.scheduleObservations.map((entry) => entry.id === observation.id ? { ...entry, note } : entry) }))} />
          <CalendarEventView snapshot={observation.snapshot} /></details>)}</>}
    </article>)}
    {notice && <p role="status">{notice}</p>}
  </section>;
}
