import { useEffect, useMemo, useRef, useState } from "react";
import { investigationSourceLabel, investigationViews, type InvestigationView } from "./investigationModels";
import { useInvestigationStore } from "./investigationStore";
import { openInvestigation } from "./investigationNavigation";
import { CalendarPreparationSection } from "./CalendarPreparationSection";
import { ECONOMIC_RESEARCH_ONLY_WARNING, hasEconomicOriginalReferences } from "./economicSourceReferences";
import {
  backupRecordMaps, createInvestigationBackup, downloadInvestigationBackup, parseInvestigationBackup, sameInvestigationJson, INVESTIGATION_BACKUP_LIMIT,
  type InvestigationBackup, type InvestigationBackupRecord, type InvestigationRestorePreview, type InvestigationRestoreResult,
} from "./investigationTransfer";
import "./investigation-transfer.css";

const PAGE_SIZE = 20;
const titleFor = (view: InvestigationView) => (view.drafts[0] ?? view.versions[0]).content.title || (view.drafts[0] ?? view.versions[0]).content.question || "Untitled investigation";
const recordTime = (item: InvestigationBackupRecord) => "generation" in item.record ? item.record.createdAt : item.record.updatedAt;
const saveLabels = { saved: "Saved at backup", unsaved: "Unsaved at backup", unconfirmed: "Save status unconfirmed at backup" };

function RecordsReview({ records, onOpen }: { records: InvestigationBackupRecord[]; onOpen?: (item: InvestigationBackupRecord) => void }) {
  const [page, setPage] = useState(0);
  const pages = Math.max(1, Math.ceil(records.length / PAGE_SIZE)), current = Math.min(page, pages - 1);
  return <details className="investigation-transfer-records"><summary>Inspect record details ({records.length})</summary>
    <ul>{records.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE).map((item) => {
      const record = item.record;
      return <li key={record.id}>
        <strong>{record.content.title || record.content.question || "Untitled investigation"}</strong>
        <p>{record.ticker} · {"generation" in record ? `Saved update ${record.generation}` : "Working draft"} · <time dateTime={recordTime(item)}>{recordTime(item)}</time></p>
        <p>Record ID: <code>{record.id}</code><br />Investigation ID: <code>{record.investigationId}</code></p>
        <p>{investigationSourceLabel(record.content)} · {record.content.attachments.length} embedded attachments · {saveLabels[item.persistenceAtExport]}</p>
        {Boolean(record.content.calendarPreparations?.length) && <p>{record.content.calendarPreparations!.length} calendar preparations · {record.content.calendarPreparations!.reduce((sum, item) => sum + item.questions.length, 0)} prepared questions · {record.content.calendarPreparations!.reduce((sum, item) => sum + item.publications.length, 0)} selected publications</p>}
        <p>Parent updates: {("generation" in record ? record.parentVersionIds : record.baseVersionIds).join(", ") || "None"}</p>
        <details><summary>Question and embedded sources</summary><p className="investigation-transfer-text">{record.content.question || "No question recorded."}</p>
          <p className="investigation-transfer-text">{record.content.workingView || "No conclusion recorded."}</p>
          <ul>{record.content.attachments.map(({ id, snapshot }) => <li key={id}>
            {snapshot.kind === "economic" ? <><strong>{snapshot.economic.release.title}</strong><p>Economic publisher: {snapshot.economic.provenance.source} · {snapshot.economic.release.reference_period_label}</p><p>Snapshot {snapshot.economic.id} · Captured {snapshot.economic.savedAt}</p></>
              : snapshot.kind === "answer" ? <><strong>{snapshot.answer.question}</strong><p>{snapshot.answer.ticker} · Answer {snapshot.answer.id} · Saved {snapshot.answer.savedAt} · {snapshot.answer.references.length} references</p></>
                : <><strong>{snapshot.pin.ticker} · Filing evidence {snapshot.pin.id}</strong><p>Saved {snapshot.pin.savedAt} · {snapshot.pin.bundle.citations.length} source references</p></>}
            <p>Attachment ID: <code>{id}</code></p>
          </li>)}</ul>
        </details>
        {Boolean(record.content.calendarPreparations?.length) && <details><summary>Inspect calendar preparation and review</summary><CalendarPreparationSection content={record.content} /></details>}
        {onOpen && <button type="button" onClick={() => onOpen(item)}>Inspect recovered {item.kind === "draft" ? "draft" : "update"}: {record.id}</button>}
      </li>;
    })}</ul>
    {pages > 1 && <nav aria-label="Backup record pages"><button type="button" disabled={current === 0} onClick={() => setPage(current - 1)}>Previous records</button>
      <span>Page {current + 1} of {pages}</span><button type="button" disabled={current + 1 === pages} onClick={() => setPage(current + 1)}>Next records</button></nav>}
  </details>;
}

function BackupPanel() {
  const state = useInvestigationStore();
  const views = investigationViews(state.drafts, state.versions);
  const [selected, setSelected] = useState<string[]>([]);
  const [prepared, setPrepared] = useState<InvestigationBackup | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const selectedOriginals = [...Object.values(state.drafts), ...Object.values(state.versions)]
    .some((record) => selected.includes(record.investigationId) && hasEconomicOriginalReferences(record.content));
  const preparedOriginals = prepared?.records.some((item) => hasEconomicOriginalReferences(item.record.content));
  function choose(id: string, checked: boolean) {
    setSelected(checked ? [...selected, id] : selected.filter((entry) => entry !== id)); setPrepared(null); setNotice(null);
  }
  function prepare() {
    setPrepared(null); setNotice(null);
    try { state.hydrate(); setPrepared(createInvestigationBackup(useInvestigationStore.getState(), selected)); }
    catch (error) { setNotice(error instanceof Error ? error.message : "The selected backup could not be prepared."); }
  }
  return <section aria-label="Back up selected investigations"><h3>Back up investigations</h3>
    <p>Choose whole investigations. The file includes every available draft, saved update and embedded source in the selection.</p>
    {!views.length && <p>No investigations are available to back up in this browser. You can restore a file below.</p>}
    <fieldset><legend>Investigations to back up</legend>{views.map((view) => <label className="investigation-transfer-choice" key={view.id}>
      <input type="checkbox" checked={selected.includes(view.id)} onChange={(event) => choose(view.id, event.target.checked)} />
      <span><strong>{view.ticker} · {titleFor(view)}</strong><small>{view.drafts.length} drafts · {view.versions.length} saved updates</small><small>Investigation ID: {view.id}</small></span>
    </label>)}</fieldset>
    {selectedOriginals && <p className="source-note">{ECONOMIC_RESEARCH_ONLY_WARNING}</p>}
    <button type="button" disabled={!selected.length} onClick={prepare}>{selectedOriginals ? "Prepare research-only backup" : "Prepare selected backup"}</button>
    {notice && <p role="status">{notice}</p>}
    {prepared && <div className="investigation-transfer-preview" aria-label="Prepared backup review">
      <h4>Prepared backup</h4><p>{new Set(prepared.records.map((item) => item.record.investigationId)).size} investigations · {prepared.records.length} records · {prepared.records.reduce((sum, item) => sum + item.record.content.attachments.length, 0)} embedded attachments</p>
      <p>Prepared <time dateTime={prepared.createdAt}>{prepared.createdAt}</time>. This prepared snapshot will not include later edits. Prepare it again to include newer work.</p>
      {prepared.warnings.length > 0 && <ul>{prepared.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
      <RecordsReview key={prepared.id} records={prepared.records} />
      <button type="button" onClick={() => {
        try { downloadInvestigationBackup(prepared); setNotice("The prepared backup was sent to your browser's download control. Keep the downloaded file to recover this research."); }
        catch (error) { setNotice(error instanceof Error ? error.message : "The prepared backup could not be downloaded. Retry this same prepared file."); }
      }}>{preparedOriginals ? "Download research-only backup" : "Download prepared backup"}</button>
    </div>}
  </section>;
}

function RestorePanel() {
  const state = useInvestigationStore();
  const [backup, setBackup] = useState<InvestigationBackup | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [preview, setPreview] = useState<InvestigationRestorePreview | null>(null);
  const [result, setResult] = useState<InvestigationRestoreResult | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reading, setReading] = useState(false);
  const [fileName, setFileName] = useState("");
  const readSequence = useRef(0);
  useEffect(() => () => { readSequence.current += 1; }, []);
  const views = useMemo(() => {
    if (!backup) return [];
    const maps = backupRecordMaps(backup.records);
    return investigationViews(maps.drafts, maps.versions);
  }, [backup]);
  async function readFile(file?: File) {
    const sequence = ++readSequence.current;
    // Clear actionable state before any asynchronous file read. A slower
    // earlier file must never resurrect its preview after another selection.
    setBackup(null); setSelected([]); setPreview(null); setResult(null); setNotice(null); setFileName(file?.name ?? ""); setReading(false);
    if (!file) return;
    if (file.size > INVESTIGATION_BACKUP_LIMIT) { setNotice("This file exceeds the 25 MB recovery limit. Existing research and the original file remain unchanged."); return; }
    setReading(true);
    try {
      const text = await file.text();
      if (sequence !== readSequence.current) return;
      const parsed = parseInvestigationBackup(text);
      if (sequence !== readSequence.current) return;
      setBackup(parsed); setSelected([...new Set(parsed.records.map((item) => item.record.investigationId))]);
    } catch (error) {
      if (sequence === readSequence.current) setNotice(error instanceof Error ? error.message : "This file could not be read. Existing research remains unchanged.");
    } finally { if (sequence === readSequence.current) setReading(false); }
  }
  function review() {
    setPreview(null); setResult(null); setNotice(null);
    if (!backup) return;
    try { setPreview(state.previewRestore(backup, selected)); }
    catch (error) { setNotice(error instanceof Error ? error.message : "The restore selection could not be reviewed."); }
  }
  function restore() {
    if (!preview?.canRestore) return;
    try {
      const outcome = state.restoreBackup(preview); setResult(outcome); setNotice(null);
      // A changed destination requires a new review and a separate restore
      // action. Failed readback keeps this exact preview for an idempotent retry.
      if (["review", "conflict", "invalid"].includes(outcome.status)) setPreview(null);
    } catch (error) { setResult({ status: "unconfirmed", recordsAdded: 0, duplicates: 0,
      message: error instanceof Error ? error.message : "Restore could not be confirmed. Keep this file and retry the reviewed restore." }); }
  }
  const confirmed = result?.status === "restored" || result?.status === "incomplete";
  function inspect(item: InvestigationBackupRecord) {
    state.hydrate();
    const current = useInvestigationStore.getState();
    const record = item.kind === "draft" ? current.drafts[item.record.id] : current.versions[item.record.id];
    if (!record || !sameInvestigationJson(record, item.record)) {
      setNotice("This recovered record is no longer available with its original content. Keep the backup and review storage before continuing."); return;
    }
    try { openInvestigation(record.ticker, { investigationId: record.investigationId, ...(item.kind === "draft" ? { draftId: record.id, inspectDraft: true } : { versionId: record.id }) }); }
    catch { setNotice("The recovered record could not open. It remains available here; retry inspection."); }
  }
  return <section aria-label="Restore investigations from a file"><h3>Restore investigations</h3>
    <p>Choose a complete JSON backup or an earlier single-record Markdown export, up to 25 MB. The file is read locally; no source or author is verified and no current availability check runs.</p>
    <label>Investigation recovery file<input type="file" accept=".json,.md,.markdown,application/json,text/markdown,text/plain" onChange={(event) => { void readFile(event.target.files?.[0]); event.target.value = ""; }} /></label>
    {fileName && <p>Selected file: {fileName}</p>}
    {reading && <p role="status">Reading the recovery file locally…</p>}
    {notice && <p role="status">{notice}</p>}
    {backup && <>
      <p>{backup.scope === "single-record" ? "Single-record recovery; this file does not contain a whole investigation history. Recovery envelope prepared" : "Selected-investigation backup · File created"} <time dateTime={backup.createdAt}>{backup.createdAt}</time></p>
      <fieldset><legend>Investigations to restore</legend>{views.map((view) => <label className="investigation-transfer-choice" key={view.id}>
        <input type="checkbox" checked={selected.includes(view.id)} onChange={(event) => { setSelected(event.target.checked ? [...selected, view.id] : selected.filter((id) => id !== view.id)); setPreview(null); setResult(null); setNotice(null); }} />
        <span><strong>{view.ticker} · {titleFor(view)}</strong><small>{view.drafts.length} drafts · {view.versions.length} saved updates</small><small>Investigation ID: {view.id}</small></span>
      </label>)}</fieldset>
      <button type="button" disabled={!selected.length} onClick={review}>Preview selected restore</button>
    </>}
    {result && <p role="status">{result.message} {confirmed && `${result.recordsAdded} records added; ${result.duplicates} exact duplicates retained.`}</p>}
    {preview && <div className="investigation-transfer-preview" aria-label="Restore preview">
      <h4>{confirmed ? "Recovered selection" : "Review this restore"}</h4>
      <p>{preview.rows.length} investigations · {preview.backup.records.length} records. Original record identities, dates and source snapshots are preserved; imported authorship and factual accuracy remain unverified.</p>
      {preview.backup.records.some((item) => hasEconomicOriginalReferences(item.record.content)) && <p className="source-note">{ECONOMIC_RESEARCH_ONLY_WARNING}</p>}
      {preview.warnings.length > 0 && <ul>{preview.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
      <ul className="investigation-transfer-rows">{preview.rows.map((row) => <li key={row.id}><strong>{row.ticker} · {row.title}</strong><p>Investigation ID: <code>{row.id}</code></p>
        <p>{row.drafts} drafts · {row.updates} updates · {row.attachments} attachments · {row.newRecords} new records · {row.duplicates} exact duplicates</p>
        {row.conflicts.length > 0 && <p>Conflicting record IDs: {row.conflicts.join(", ")}. Existing content will not be overwritten.</p>}
        {row.missingParents.length > 0 && <p>Missing parent updates: {row.missingParents.join(", ")}. This is incomplete history.</p>}
        {row.concurrentUpdates && <p>Separate current updates will remain separate.</p>}
      </li>)}</ul>
      <RecordsReview key={preview.id} records={preview.backup.records} onOpen={confirmed ? inspect : undefined} />
      {!confirmed && <button type="button" disabled={!preview.canRestore} onClick={restore}>{result?.status === "unconfirmed" ? "Retry reviewed restore" : "Restore reviewed investigations"}</button>}
      {!preview.canRestore && <p>This selection cannot be restored. Resolve its conflicts or choose another selection, then preview it again.</p>}
    </div>}
  </section>;
}

export function InvestigationTransfer() {
  return <details className="investigation-transfer"><summary>Back up or restore investigations</summary>
    <p>Personal investigations only: questions, drafts, saved updates and their embedded sources. This does not transfer separate company notes, saved-research libraries, alerts, account access or synchronization.</p>
    <p>The backup contains private research text and copied source snapshots. A successful download lets you keep a portable local copy.</p>
    <BackupPanel /><RestorePanel />
  </details>;
}
