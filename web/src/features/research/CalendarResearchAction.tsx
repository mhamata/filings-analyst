import { useState } from "react";
import { useAppStore } from "../../state/store";
import type { CalendarOut, EarningsEvent, EconomicEvent } from "../calendar/models";
import type { EconomicRelease, EconomicReleasesOut } from "../economic-releases/models";
import type { ReportedEarningsEvent, ReportedEarningsOut } from "../reported-earnings/models";
import { snapshotCalendarEvent, snapshotReportedPublication, type CalendarEventSnapshot } from "./calendarSnapshot";
import { snapshotEconomicRelease } from "./economicSnapshot";
import { economicSourceSaveContext, investigationDestinationSignature, useEconomicSourceSave } from "./useEconomicSourceSave";
import { associateCalendarPublication, calendarPublicationProblem, calendarScheduleProblem, createCalendarPreparation,
  recordCalendarScheduleObservation, CALENDAR_RESEARCH_TEXT_LIMIT, CALENDAR_PREPARATION_LIMIT, type CalendarPublicationSnapshot } from "./calendarPreparation";
import { calendarEventTitle } from "./CalendarPreparationSection";
import { emptyInvestigationContent, investigationSchemaVersion, investigationViews, normalizeInvestigationDraft,
  INVESTIGATION_TITLE_LIMIT, type InvestigationContent, type InvestigationDraft, type InvestigationVersion } from "./investigationModels";
import { openInvestigation } from "./investigationNavigation";
import { useInvestigationStore } from "./investigationStore";
import "./calendar-preparation.css";

export type CalendarResearchSource =
  | { kind: "schedule"; eventKind: "earnings"; event: EarningsEvent; data: CalendarOut }
  | { kind: "schedule"; eventKind: "economic"; event: EconomicEvent; data: CalendarOut }
  | { kind: "earnings"; event: ReportedEarningsEvent; data: ReportedEarningsOut }
  | { kind: "economic"; release: EconomicRelease; data: EconomicReleasesOut };

/** A source opens an explicit destination picker. Neither the latest draft nor
 * date proximity chooses a research question or publication relationship. */
export function CalendarResearchAction({ source }: { source: CalendarResearchSource }) {
  const state = useInvestigationStore();
  const { ticker, watchlist } = useAppStore();
  const fixedCompany = source.kind === "earnings" || source.kind === "schedule" && source.eventKind === "earnings" ? source.event.ticker : null;
  const [chosenCompany, setCompany] = useState(ticker);
  const company = fixedCompany ?? chosenCompany;
  const [investigationId, setInvestigationId] = useState("");
  const [target, setTarget] = useState("");
  const [preparationId, setPreparationId] = useState("");
  const [title, setTitle] = useState("");
  const [question, setQuestion] = useState("");
  const [note, setNote] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [completed, setCompleted] = useState<InvestigationDraft | null>(null);
  const scheduleMode = source.kind === "schedule", newInvestigation = investigationId === "new";
  const views = investigationViews(state.drafts, state.versions);
  const companies = [...new Set([ticker, ...watchlist, ...views.map((view) => view.ticker)])].sort();
  const companyViews = views.filter((view) => view.ticker === company);
  const investigation = companyViews.find((view) => view.id === investigationId);
  const targetRecord = target.startsWith("draft:") ? state.drafts[target.slice(6)] : target.startsWith("version:") ? state.versions[target.slice(8)] : null;
  const targetValid = targetRecord?.ticker === company && targetRecord.investigationId === investigationId;
  const preparations = targetValid ? targetRecord?.content.calendarPreparations ?? [] : [];
  const newPreparation = scheduleMode && (newInvestigation || preparationId === "new");
  const canAttach = Boolean(company && (newInvestigation ? scheduleMode && title.trim() : targetValid)
    && (newPreparation || preparations.some((entry) => entry.id === preparationId) && note.trim()));
  const sourceTitle = source.kind === "economic" ? source.release.title : source.kind === "earnings" ? source.event.title
    : source.eventKind === "earnings" ? `${source.event.ticker} · ${source.event.fiscal_period}` : source.event.title;
  const summary = scheduleMode ? "Prepare an investigation for this event" : "Associate this publication with a preparation";
  const actionLabel = newPreparation ? "Create preparation and open draft" : scheduleMode ? "Record schedule observation and open draft" : "Associate publication and open draft";

  const destinationSignature = investigationDestinationSignature(state, investigationId);
  const sourceSave = useEconomicSourceSave(economicSourceSaveContext([source, company, investigationId, target, preparationId, title, question, note, destinationSignature]), () => {
    useInvestigationStore.getState().hydrate();
    return destinationSignature === investigationDestinationSignature(useInvestigationStore.getState(), investigationId);
  }, setNotice, economicSourceSaveContext([source, company, investigationId, target, preparationId, title, question, note]));
  const hasOriginals = source.kind === "economic" && Boolean(source.release.original_sources?.captures.length);

  function resetTarget() { setTarget(""); setPreparationId(""); setNotice(null); setCompleted(null); }
  function openDraft(draft: InvestigationDraft) {
    try { openInvestigation(draft.ticker, { investigationId: draft.investigationId, draftId: draft.id }); }
    catch { setNotice("The research is retained, but its draft could not open. Use Open prepared investigation to retry."); }
  }
  function candidateContent(content: InvestigationContent, event: CalendarEventSnapshot | null, publication: CalendarPublicationSnapshot | null): InvestigationContent | null {
    const current = content.calendarPreparations ?? [];
    if (newPreparation && event) {
      if (current.length >= CALENDAR_PREPARATION_LIMIT) { setNotice(`This draft already has ${CALENDAR_PREPARATION_LIMIT} preparations. Choose an existing preparation for a schedule observation.`); return null; }
      return { ...content, calendarPreparations: [...current, createCalendarPreparation(event, question)] };
    }
    const preparation = current.find((entry) => entry.id === preparationId);
    if (!preparation) { setNotice("Choose the exact existing preparation. Nothing was associated."); return null; }
    const problem = event ? calendarScheduleProblem(preparation, event) : publication ? calendarPublicationProblem(preparation, publication) : "The source snapshot is unavailable.";
    if (problem) { setNotice(problem); return null; }
    const next = event ? recordCalendarScheduleObservation(preparation, event, note) : publication ? associateCalendarPublication(preparation, publication, note) : null;
    if (!next) { setNotice("This complete association could not be retained. Include your explanation and review the publication or observation count limits."); return null; }
    return { ...content, calendarPreparations: current.map((entry) => entry.id === preparation.id ? next : entry) };
  }
  function preflight(content: InvestigationContent, selected: InvestigationDraft | InvestigationVersion | null | undefined) {
    // Check the whole prospective record before resuming/cloning a draft. The
    // fixed-length UUID placeholders match store-generated envelope lengths.
    const candidate: InvestigationDraft = { schemaVersion: investigationSchemaVersion(content), id: `draft-${crypto.randomUUID()}`,
      investigationId: selected?.investigationId ?? `investigation-${crypto.randomUUID()}`, ticker: company, updatedAt: new Date().toISOString(),
      baseVersionIds: selected ? "baseVersionIds" in selected ? selected.baseVersionIds : [selected.id] : [], content };
    if (selected && "baseVersionIds" in selected && selected.id.length > candidate.id.length) candidate.id = selected.id;
    if (normalizeInvestigationDraft(candidate)) return true;
    setNotice("The complete preparation would exceed this investigation's limits or has incomplete linked research. No draft was created or changed. Your entered text remains here."); return false;
  }
  function attach(keepWithoutOriginals = false) {
    if (!canAttach || completed || sourceSave.pending) return;
    const event = source.kind === "schedule" ? snapshotCalendarEvent(source.eventKind, source.event, source.data) : null;
    const reported = source.kind === "earnings" ? snapshotReportedPublication(source.event, source.data) : null;
    const economic = source.kind === "economic" ? snapshotEconomicRelease(source.release, source.data) : null;
    const publication: CalendarPublicationSnapshot | null = reported ? { kind: "earnings", reported } : economic ? { kind: "economic", economic } : null;
    if (!event && !publication) { setNotice("The complete displayed source could not be captured. Its source or response is incomplete, changed or inconsistent. No research was changed."); return; }
    state.hydrate();
    const current = useInvestigationStore.getState();
    const selected = target.startsWith("draft:") ? current.drafts[target.slice(6)] : target.startsWith("version:") ? current.versions[target.slice(8)] : null;
    if (!newInvestigation && (!selected || selected.ticker !== company || selected.investigationId !== investigationId)) {
      setNotice("The exact selected destination is no longer available. Select its draft or saved update again."); return;
    }
    if (!newInvestigation && selected && targetRecord && JSON.stringify(selected) !== JSON.stringify(targetRecord)) {
      setNotice("The selected draft changed since it was displayed. Review its updated question and preparations, then use the action again if this is the destination you intend. Nothing was added."); return;
    }
    if (destinationSignature !== investigationDestinationSignature(current, investigationId)) {
      setNotice("The selected investigation's history or saved status changed since it was displayed. Review the current destination, then use the action again. Nothing was associated."); return;
    }
    const content = candidateContent(newInvestigation ? { ...emptyInvestigationContent(), title: title.trim(), question } : selected!.content, event, publication);
    if (!content || !preflight(content, selected)) return;
    if (hasOriginals && economic && selected) {
      const existingEditor = current.sourceSaveTarget(selected.id).reviewDraft;
      if (existingEditor) {
        setTarget(`draft:${existingEditor.id}`);
        setNotice("This editor already has a working draft with later edits. It is now selected. Review its question and preparation, then use the action again to add this source. Nothing was added yet."); return;
      }
      sourceSave.runIntent({ kind: "calendar_publication", source: economic, target: selected, content,
        ticker: company, investigationId: selected.investigationId, baselineSignature: current.sourceSaveSignature(selected.investigationId) }, keepWithoutOriginals, (result) => {
        if (!result.draft) return;
        setCompleted(result.draft); setNotice(result.message + " Associations and review remain your judgment."); openDraft(result.draft);
      });
      return;
    }
    sourceSave.run(economic, keepWithoutOriginals, (frozen, sourceStatus) => {
      const current = useInvestigationStore.getState();
      // A retry retains its original snapshot identity and capture time.
      const retainedPublication: CalendarPublicationSnapshot | null = frozen ? { kind: "economic", economic: frozen } : publication;
      const retainedContent = frozen ? candidateContent(newInvestigation ? { ...emptyInvestigationContent(), title: title.trim(), question } : selected!.content, event, retainedPublication) : content;
      if (!retainedContent || !preflight(retainedContent, selected)) return;
      // Creation includes all source content atomically. A rejected aggregate
      // never leaves an empty investigation behind, even after repeated clicks.
      const id = newInvestigation ? current.createInvestigation(company, retainedContent) : target.startsWith("draft:") ? current.resumeDraft(target.slice(6)) : current.reviseVersion(target.slice(8));
      if (!id) { setNotice("The selected research could not be opened. Your text remains here; review the storage messages before trying again."); return; }
      const draft = useInvestigationStore.getState().drafts[id];
      if (!draft || draft.ticker !== company || !newInvestigation && draft.investigationId !== investigationId) {
        setNotice("The selected draft could not be confirmed. Nothing was associated."); return;
      }
      if (!newInvestigation && selected && JSON.stringify(draft.content) !== JSON.stringify(selected.content)) {
        setTarget(`draft:${id}`);
        setNotice("This editor already has a working draft with later edits. It is now selected. Review its question and preparation, then use the action again to add this source. Nothing was added yet."); return;
      }
      if (!newInvestigation && !useInvestigationStore.getState().updateDraft(id, { calendarPreparations: retainedContent.calendarPreparations })) {
        setNotice("The complete research could not be added. The selected draft remains available; review its field and storage messages."); return;
      }
      const attached = useInvestigationStore.getState().drafts[id];
      setCompleted(attached);
      const saved = useInvestigationStore.getState().persistence[id] === "saved";
      setNotice(`${saved ? "Preparation research saved in this browser." : "Preparation research is retained in this tab; its save is not confirmed."} ${economic ? `${sourceStatus} ` : ""}Save update in the investigation to preserve a dated view. Associations and review remain your judgment.`);
      openDraft(attached);
    });
  }
  return <details className="calendar-research-action"><summary>{summary}</summary>
    <p><strong>{sourceTitle}</strong></p>
    {source.data.is_synthetic && <p className="source-note">Synthetic demo source. This label stays with the retained snapshot.</p>}
    <p>{scheduleMode ? "Keep the original schedule and your preparation questions together. Later schedule observations remain separate from that original."
      : "Choose an existing preparation for this publication. Your association does not verify that this release fulfills that event or answers its questions."}</p>
    <p>Private research in this browser. This action makes no research request and schedules no automatic monitoring.</p>
    <fieldset disabled={sourceSave.pending} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
    {fixedCompany ? <p>Investigation company: <strong>{fixedCompany}</strong> · Fixed to the earnings issuer.</p>
      : <label>Preparation company<select value={company} onChange={(event) => { setCompany(event.target.value); setInvestigationId(""); resetTarget(); }}>
        {companies.map((symbol) => <option key={symbol}>{symbol}</option>)}</select></label>}
    <label>Preparation investigation<select value={investigationId} onChange={(event) => { setInvestigationId(event.target.value); resetTarget(); }}>
      <option value="">Choose an investigation</option>{scheduleMode && <option value="new">New named investigation</option>}
      {companyViews.map((view, index) => <option key={view.id} value={view.id}>{index + 1}. {(view.drafts[0] ?? view.versions[0])?.content.title || (view.drafts[0] ?? view.versions[0])?.content.question || "Untitled investigation"}</option>)}
    </select></label>
    {newInvestigation ? <><label>New preparation investigation title<input value={title} maxLength={INVESTIGATION_TITLE_LIMIT} onChange={(event) => setTitle(event.target.value)} /></label>
      <small>{title.length} of {INVESTIGATION_TITLE_LIMIT} characters</small></> : investigation && <label>Preparation working draft<select value={target} onChange={(event) => { setTarget(event.target.value); setPreparationId(""); setNotice(null); setCompleted(null); }}>
        <option value="">Choose the exact draft or saved update</option>
        {investigation.drafts.map((draft, index) => <option key={draft.id} value={`draft:${draft.id}`}>Working draft {index + 1} · {draft.content.title || "Untitled"} · {draft.updatedAt} · {draft.id}</option>)}
        {investigation.versions.map((version) => <option key={version.id} value={`version:${version.id}`} disabled={state.persistence[version.id] !== "saved"}>New draft from update {version.generation} · {version.createdAt} · {version.id}</option>)}
      </select></label>}
    {targetValid && targetRecord && <><p><strong>Selected question:</strong> {targetRecord.content.question || "No investigation question recorded."}</p>
      <label>Calendar preparation<select value={preparationId} onChange={(event) => { setPreparationId(event.target.value); setNotice(null); setCompleted(null); }}>
        <option value="">Choose an exact preparation</option>{scheduleMode && <option value="new">New preparation for this event</option>}
        {preparations.map((preparation, index) => <option key={preparation.id} value={preparation.id}>{index + 1}. {calendarEventTitle(preparation.event)} · original {preparation.event.event.date} · {preparation.id}</option>)}
      </select></label>
      {preparations.filter((preparation) => preparation.id === preparationId).map((preparation) => <div className="calendar-selected-preparation" key={preparation.id}>
        <p><strong>Selected preparation:</strong> {calendarEventTitle(preparation.event)} · Original schedule {preparation.event.event.date} · {preparation.event.event.time || "Time not stated"}
          {preparation.event.kind === "earnings" ? ` · ${preparation.event.event.status}` : ` · ${preparation.event.event.agency}`}.</p>
        <p>{preparation.event.provenance.is_synthetic ? "Synthetic demo schedule" : "Retained schedule"}. Captured {preparation.event.savedAt}. Source status at capture: {preparation.event.provenance.availability}.</p>
        {preparation.questions.length ? <ul>{preparation.questions.map((item, index) => <li key={item.id}>Question {index + 1}: {item.text || "No question text recorded"}</li>)}</ul>
          : <p>No preparation questions recorded.</p>}
      </div>)}
      {!scheduleMode && !preparations.length && <p>This record has no calendar preparations. Begin with a scheduled event first, then return to this publication.</p>}
    </>}
    {newPreparation ? <><label>First preparation question<textarea rows={3} value={question} maxLength={CALENDAR_RESEARCH_TEXT_LIMIT} onChange={(event) => setQuestion(event.target.value)} /></label>
      <small>{question.length.toLocaleString("en-US")} of {CALENDAR_RESEARCH_TEXT_LIMIT.toLocaleString("en-US")} characters; optional, more questions can follow.</small></>
      : <><label>{scheduleMode ? "My schedule observation explanation" : "My publication association explanation"}<textarea rows={3} value={note} maxLength={CALENDAR_RESEARCH_TEXT_LIMIT} onChange={(event) => setNote(event.target.value)} /></label>
        <small>{note.length.toLocaleString("en-US")} of {CALENDAR_RESEARCH_TEXT_LIMIT.toLocaleString("en-US")} characters; an explanation is required.</small></>}
    {hasOriginals && <p>The exact save attempt and your explanation are retained before copying original files. The selected record is a starting point; a separate complete draft opens, with earlier work retained. Interrupted source saves are available in the research library.</p>}
    <button type="button" disabled={!canAttach || Boolean(completed)} onClick={() => attach()}>{sourceSave.failed ? "Retry saving originals" : hasOriginals ? "Associate publication and save originals" : actionLabel}</button>
    {sourceSave.failed && <button type="button" onClick={() => attach(true)}>Keep readings without originals</button>}
    </fieldset>
    {notice && <p role="status">{notice}</p>}
    {completed && <button type="button" onClick={() => openDraft(completed)}>Open prepared investigation</button>}
  </details>;
}
