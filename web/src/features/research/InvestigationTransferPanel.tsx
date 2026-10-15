import { useEffect, useMemo, useRef, useState } from "react";
import { investigationSourceLabel, investigationViews, type InvestigationView } from "./investigationModels";
import { useInvestigationStore } from "./investigationStore";
import { openInvestigation } from "./investigationNavigation";
import { CalendarPreparationSection } from "./CalendarPreparationSection";
import { EconomicAttachment } from "./EconomicAttachment";
import { ResearchReadingView } from "./ResearchReadingView";
import type { EconomicOriginalAccess } from "./EconomicOriginalSources";
import type { EconomicSourceAsset } from "./economicSourceModels";
import { ECONOMIC_RESEARCH_ONLY_WARNING, economicSnapshotsInContent, hasEconomicOriginalReferences } from "./economicSourceReferences";
import { economicPortableAssets, economicPortableMetadata, parseEconomicPortableBackup, prepareEconomicPortableBackup, type EconomicPortableBackup } from "./economicSourcePortable";
import { economicSourceRestorePreviewAssets, prepareEconomicSourceRestore, resumeEconomicSourceRestore, restoreEconomicSourcePlan, type EconomicSourceRestorePlan } from "./economicSourceRecovery";
import { listEconomicSourceRestoreReceipts, type EconomicSourceRestoreReceiptSummary } from "./economicSourceRestoreReceipts";
import {
  backupRecordMaps, createInvestigationBackup, downloadInvestigationBackup, parseInvestigationBackup, sameInvestigationJson, INVESTIGATION_BACKUP_LIMIT,
  type InvestigationBackup, type InvestigationBackupRecord, type InvestigationRestorePreview, type InvestigationRestoreResult,
} from "./investigationTransfer";
import { fetchInvestigationEnvelope, listAllRecords, workErrorText } from "../../api/work";
import { AccountPanel } from "../account/AccountPanel";
import { accountReady, useOwnerStore } from "../account/ownerStore";
import "./investigation-transfer.css";

const PAGE_SIZE = 20;
const titleFor = (view: InvestigationView) => (view.drafts[0] ?? view.versions[0]).content.title || (view.drafts[0] ?? view.versions[0]).content.question || "Untitled investigation";
const recordTime = (item: InvestigationBackupRecord) => "generation" in item.record ? item.record.createdAt : item.record.updatedAt;
const saveLabels = { saved: "Saved at backup", unsaved: "Unsaved at backup", unconfirmed: "Save status unconfirmed at backup" };
const researchOnlyAccess: EconomicOriginalAccess = { kind: "preview_without_files" };
const failureText = (error: unknown, fallback: string) => error instanceof Error ? error.message : fallback;
const encodedBytes = (value: unknown) => new TextEncoder().encode(JSON.stringify(value)).byteLength;
const byteCount = (value: number) => `${value.toLocaleString("en-US")} bytes`;

function OriginalCounts({ bundle }: { bundle: EconomicPortableBackup }) {
  const counts = useMemo(() => ({ originals: bundle.originals.bodies.reduce((sum, body) => sum + body.byteLength, 0), encoded: encodedBytes(bundle) }), [bundle]);
  return <p>{bundle.originals.captures.length} original source references · {bundle.originals.bodies.length} unique original files · {byteCount(counts.originals)} of original files · {byteCount(counts.encoded)} encoded recovery file (25,000,000-byte limit).</p>;
}

function OlderOriginalsDisclosure({ records }: { records: InvestigationBackupRecord[] }) {
  return records.some(({ record }) => economicSnapshotsInContent(record.content).some((snapshot) => !snapshot.release.original_sources))
    ? <p>Older records in this selection have no original-file references. Their saved readings remain intact; importing this file cannot add originals that were never recorded.</p> : null;
}

function downloadPortableBackup(bundle: EconomicPortableBackup) {
  const content = JSON.stringify(bundle);
  if (new TextEncoder().encode(content).byteLength > INVESTIGATION_BACKUP_LIMIT) throw new Error("The complete encoded backup exceeds the 25 MB recovery limit. Select fewer investigations; no original files were dropped.");
  const url = URL.createObjectURL(new Blob([content], { type: "application/json;charset=utf-8" }));
  const link = document.createElement("a");
  try {
    link.href = url; link.download = `filings-analyst-investigations-with-originals-${bundle.id}.json`;
    document.body.appendChild(link); link.click();
  } finally { link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
}

function RecordsReview({ records, onOpen, originalSourceAccess }: {
  records: InvestigationBackupRecord[]; onOpen?: (item: InvestigationBackupRecord) => void; originalSourceAccess?: EconomicOriginalAccess;
}) {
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
            {snapshot.kind === "economic" ? <><strong>{snapshot.economic.release.title}</strong><p>Economic publisher: {snapshot.economic.provenance.source} · {snapshot.economic.release.reference_period_label}</p><p>Snapshot {snapshot.economic.id} · Captured {snapshot.economic.savedAt}</p>
              <ResearchReadingView title={snapshot.economic.release.title} buttonLabel={`Open publication reading view: ${snapshot.economic.release.title}`}>
                <p>{record.ticker} · {record.content.title || "Untitled investigation"} · Captured {snapshot.economic.savedAt}</p>
                <EconomicAttachment economic={snapshot.economic} originalSourceAccess={originalSourceAccess} />
              </ResearchReadingView>
              <details><summary>Inspect saved economic publication</summary><EconomicAttachment economic={snapshot.economic} originalSourceAccess={originalSourceAccess} /></details></>
              : snapshot.kind === "answer" ? <><strong>{snapshot.answer.question}</strong><p>{snapshot.answer.ticker} · Answer {snapshot.answer.id} · Saved {snapshot.answer.savedAt} · {snapshot.answer.references.length} references</p></>
                : <><strong>{snapshot.pin.ticker} · Filing evidence {snapshot.pin.id}</strong><p>Saved {snapshot.pin.savedAt} · {snapshot.pin.bundle.citations.length} source references</p></>}
            <p>Attachment ID: <code>{id}</code></p>
          </li>)}</ul>
        </details>
        {Boolean(record.content.calendarPreparations?.length) && <>
          <ResearchReadingView title={`Calendar preparation · ${record.content.title || "Untitled investigation"}`} buttonLabel={`Open calendar reading view: ${record.id}`}>
            <p>{record.ticker} · {recordTime(item)} · {record.id}</p>
            <CalendarPreparationSection content={record.content} originalSourceAccess={originalSourceAccess} />
          </ResearchReadingView>
          <details><summary>Inspect calendar preparation and review</summary><CalendarPreparationSection content={record.content} originalSourceAccess={originalSourceAccess} /></details>
        </>}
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
  const [portable, setPortable] = useState<EconomicPortableBackup | null>(null);
  const [sourceAccess, setSourceAccess] = useState<EconomicOriginalAccess>(researchOnlyAccess);
  const [preparing, setPreparing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const prepareSequence = useRef(0);
  useEffect(() => () => { prepareSequence.current += 1; }, []);
  const selectedOriginals = [...Object.values(state.drafts), ...Object.values(state.versions)]
    .some((record) => selected.includes(record.investigationId) && hasEconomicOriginalReferences(record.content));
  const preparedOriginals = prepared?.records.some((item) => hasEconomicOriginalReferences(item.record.content));
  const selectedEconomic = [...Object.values(state.drafts), ...Object.values(state.versions)]
    .some((record) => selected.includes(record.investigationId) && economicSnapshotsInContent(record.content).length > 0);
  function choose(id: string, checked: boolean) {
    prepareSequence.current += 1;
    setSelected(checked ? [...selected, id] : selected.filter((entry) => entry !== id)); setPrepared(null); setPortable(null); setNotice(null); setPreparing(false); setSourceAccess(researchOnlyAccess);
  }
  function prepare() {
    prepareSequence.current += 1;
    setPrepared(null); setPortable(null); setSourceAccess(researchOnlyAccess); setNotice(null);
    try { state.hydrate(); setPrepared(createInvestigationBackup(useInvestigationStore.getState(), selected)); }
    catch (error) { setNotice(error instanceof Error ? error.message : "The selected backup could not be prepared."); }
  }
  async function prepareOriginals() {
    const sequence = ++prepareSequence.current;
    setPrepared(null); setPortable(null); setNotice(null); setPreparing(true); setSourceAccess(researchOnlyAccess);
    try {
      // Freeze the complete research selection before checking any originals.
      // Later edits cannot enter the file while its source copies are awaited.
      state.hydrate();
      const metadata = createInvestigationBackup(useInvestigationStore.getState(), selected);
      const bundle = await prepareEconomicPortableBackup(metadata);
      if (sequence !== prepareSequence.current) return;
      const assets = await economicPortableAssets(bundle);
      if (sequence !== prepareSequence.current) return;
      setPrepared(economicPortableMetadata(bundle)); setPortable(bundle); setSourceAccess({ kind: "file", assets });
    } catch (error) {
      if (sequence === prepareSequence.current) setNotice(failureText(error, "The complete backup could not be prepared. Retry or explicitly choose a research-only backup; no original files were silently dropped."));
    } finally { if (sequence === prepareSequence.current) setPreparing(false); }
  }
  return <section aria-label="Back up selected investigations"><h3>Back up investigations</h3>
    <p>Choose whole investigations. The file includes every available draft, saved update and embedded source in the selection.</p>
    {!views.length && <p>No investigations are available to back up in this browser. You can restore a file below.</p>}
    <fieldset disabled={preparing}><legend>Investigations to back up</legend>{views.map((view) => <label className="investigation-transfer-choice" key={view.id}>
      <input type="checkbox" checked={selected.includes(view.id)} onChange={(event) => choose(view.id, event.target.checked)} />
      <span><strong>{view.ticker} · {titleFor(view)}</strong><small>{view.drafts.length} drafts · {view.versions.length} saved updates</small><small>Investigation ID: {view.id}</small></span>
    </label>)}</fieldset>
    {selectedEconomic && <p className="source-note">A backup with originals checks retained files and may retrieve missing files by their exact archive identities. Private research text is not sent. Older snapshots without original-file references remain explicitly without originals.</p>}
    <div className="investigation-actions">
      {selectedEconomic && <button type="button" disabled={!selected.length || preparing} onClick={() => void prepareOriginals()}>Prepare backup with originals</button>}
      <button type="button" disabled={!selected.length || preparing} onClick={prepare}>{selectedEconomic || selectedOriginals ? "Prepare research-only backup" : "Prepare selected backup"}</button>
    </div>
    {preparing && <p role="status">Preparing a frozen backup and checking its required original files…</p>}
    {notice && <p role="status">{notice}</p>}
    {prepared && <div className="investigation-transfer-preview" aria-label="Prepared backup review">
      <h4>{portable ? "Prepared backup with originals" : "Prepared backup"}</h4><p>{new Set(prepared.records.map((item) => item.record.investigationId)).size} investigations · {prepared.records.length} records · {prepared.records.reduce((sum, item) => sum + item.record.content.attachments.length, 0)} embedded attachments</p>
      {portable ? <><OriginalCounts bundle={portable} /><OlderOriginalsDisclosure records={prepared.records} /><p>Included file hashes and source relationships are checked. Publisher authenticity, authorship, factual accuracy and current freshness are not verified by this backup.</p></>
        : <p>Research-only file · {byteCount(encodedBytes(prepared))} encoded. Separate original source files are not included.</p>}
      <p>Prepared <time dateTime={prepared.createdAt}>{prepared.createdAt}</time>. This prepared snapshot will not include later edits. Prepare it again to include newer work.</p>
      {prepared.warnings.length > 0 && <ul>{prepared.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
      <RecordsReview key={prepared.id} records={prepared.records} originalSourceAccess={sourceAccess} />
      <button type="button" onClick={() => {
        try { if (portable) downloadPortableBackup(portable); else downloadInvestigationBackup(prepared); setNotice("The prepared backup was sent to your browser's download control. Keep the downloaded file to recover this research."); }
        catch (error) { setNotice(error instanceof Error ? error.message : "The prepared backup could not be downloaded. Retry this same prepared file."); }
      }}>{portable ? "Download backup with originals" : preparedOriginals ? "Download research-only backup" : "Download prepared backup"}</button>
    </div>}
  </section>;
}

function RestorePanel() {
  const state = useInvestigationStore();
  const [backup, setBackup] = useState<InvestigationBackup | null>(null);
  const [bundle, setBundle] = useState<EconomicPortableBackup | null>(null);
  const [uploadedAssets, setUploadedAssets] = useState<EconomicSourceAsset[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [preview, setPreview] = useState<InvestigationRestorePreview | null>(null);
  const [plan, setPlan] = useState<EconomicSourceRestorePlan | null>(null);
  const [reviewOrigin, setReviewOrigin] = useState<"file" | "saved_recovery">("file");
  const [receiptSelection, setReceiptSelection] = useState(false);
  const [receipts, setReceipts] = useState<EconomicSourceRestoreReceiptSummary[] | null>(null);
  const [result, setResult] = useState<InvestigationRestoreResult | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<"file" | "account" | "preview" | "restore" | "receipts" | "resume" | null>(null);
  const linked = accountReady(useOwnerStore((owner) => owner.status));
  const [fileName, setFileName] = useState("");
  const readSequence = useRef(0);
  useEffect(() => () => { readSequence.current += 1; }, []);
  const planAssets = useMemo(() => plan && reviewOrigin === "saved_recovery" ? economicSourceRestorePreviewAssets(plan) : [], [plan, reviewOrigin]);
  const previewAccess = useMemo<EconomicOriginalAccess>(() => plan
    ? { kind: "file", assets: reviewOrigin === "saved_recovery" ? planAssets : uploadedAssets, ...(reviewOrigin === "saved_recovery" ? { origin: "saved_recovery" } : {}) }
    : researchOnlyAccess, [plan, planAssets, uploadedAssets, reviewOrigin]);
  const views = useMemo(() => {
    if (!backup) return [];
    const maps = backupRecordMaps(backup.records);
    return investigationViews(maps.drafts, maps.versions);
  }, [backup]);
  async function readFile(file?: File) {
    const sequence = ++readSequence.current;
    // Clear actionable state before any asynchronous file read. A slower
    // earlier file must never resurrect its preview after another selection.
    setBackup(null); setBundle(null); setUploadedAssets([]); setSelected([]); setPreview(null); setPlan(null); setResult(null); setNotice(null);
    setReceiptSelection(false); setFileName(file?.name ?? ""); setBusy(null);
    if (!file) return;
    if (file.size > INVESTIGATION_BACKUP_LIMIT) { setNotice("This file exceeds the 25 MB recovery limit. Existing research and the original file remain unchanged."); return; }
    setBusy("file");
    try {
      const text = await file.text();
      if (sequence !== readSequence.current) return;
      if (text.length > INVESTIGATION_BACKUP_LIMIT || new TextEncoder().encode(text).byteLength > INVESTIGATION_BACKUP_LIMIT)
        throw new Error("This file exceeds the 25 MB recovery limit. Existing research and the original file remain unchanged.");
      // Version detection does not accept a file. Each format still passes its
      // strict parser; V2 hashes every asset before any actionable review.
      let version: unknown;
      try { version = JSON.parse(text)?.schemaVersion; } catch { version = undefined; }
      const portable = version === 2 ? await parseEconomicPortableBackup(text) : null;
      if (sequence !== readSequence.current) return;
      const assets = portable ? await economicPortableAssets(portable) : [];
      if (sequence !== readSequence.current) return;
      const parsed = portable ? economicPortableMetadata(portable) : parseInvestigationBackup(text);
      if (sequence !== readSequence.current) return;
      setBackup(parsed); setBundle(portable); setUploadedAssets(assets); setSelected([...new Set(parsed.records.map((item) => item.record.investigationId))]);
    } catch (error) {
      if (sequence === readSequence.current) setNotice(error instanceof Error ? error.message : "This file could not be read. Existing research remains unchanged.");
    } finally { if (sequence === readSequence.current) setBusy(null); }
  }
  /** D7.6 restore from account: the server's version-1 envelope goes through
   * the same strict parser and the same reviewed preview as a backup file. */
  async function readAccount() {
    const sequence = ++readSequence.current;
    setBackup(null); setBundle(null); setUploadedAssets([]); setSelected([]); setPreview(null); setPlan(null); setResult(null); setNotice(null);
    setReceiptSelection(false); setFileName(""); setBusy("account");
    try {
      const metas = await listAllRecords({ kind: "investigation_version" });
      const ids = [...new Set(metas.map((meta) => meta.lineage_id).filter((id): id is string => Boolean(id)))];
      if (sequence !== readSequence.current) return;
      if (!ids.length) { setNotice("Your research account has no saved investigation updates yet."); return; }
      if (ids.length > 50) throw new Error("Your account holds more than 50 investigations. Restore from a backup file, or contact support for a larger restore.");
      const text = await fetchInvestigationEnvelope(ids);
      if (sequence !== readSequence.current) return;
      if (new TextEncoder().encode(text).byteLength > INVESTIGATION_BACKUP_LIMIT) throw new Error("The account copy exceeds the 25 MB recovery limit. Existing research remains unchanged.");
      const parsed = parseInvestigationBackup(text);
      setBackup(parsed); setFileName("Research account copy"); setSelected([...new Set(parsed.records.map((item) => item.record.investigationId))]);
    } catch (error) {
      if (sequence === readSequence.current) setNotice(error instanceof Error && !("status" in error) ? error.message : `The account copy could not be read. ${workErrorText(error, "Existing research remains unchanged.")}`);
    } finally { if (sequence === readSequence.current) setBusy(null); }
  }
  function chooseRestore(id: string, checked: boolean) {
    readSequence.current += 1;
    setSelected(checked ? [...selected, id] : selected.filter((entry) => entry !== id));
    setPreview(null); setPlan(null); setResult(null); setNotice(null); setBusy(null); setReceiptSelection(false);
  }
  async function review() {
    const sequence = ++readSequence.current;
    setPreview(null); setPlan(null); setResult(null); setNotice(null); setReceiptSelection(false); setReviewOrigin("file");
    if (!backup) return;
    try {
      // Preserve the synchronous V1 review path, including its exact-object
      // retry contract. Complete-file recovery uses a separate reviewed plan.
      if (!bundle) { setPreview(state.previewRestore(backup, selected)); return; }
      setBusy("preview");
      const nextPlan = await prepareEconomicSourceRestore(bundle, selected);
      if (sequence !== readSequence.current) return;
      setPlan(nextPlan); setPreview(nextPlan.preview);
    } catch (error) { if (sequence === readSequence.current) setNotice(failureText(error, "The restore selection could not be reviewed.")); }
    finally { if (sequence === readSequence.current) setBusy(null); }
  }
  async function restore() {
    if (!preview?.canRestore) return;
    const sequence = ++readSequence.current;
    try {
      if (plan) setBusy("restore");
      const outcome = plan ? await restoreEconomicSourcePlan(plan, () => sequence === readSequence.current) : state.restoreBackup(preview);
      if (sequence !== readSequence.current) return;
      setResult(outcome); setNotice(null);
      // A changed destination requires a new review and a separate restore
      // action. Failed readback keeps this exact preview for an idempotent retry.
      if (["review", "conflict", "invalid"].includes(outcome.status)) { setPreview(null); setPlan(null); }
    } catch (error) {
      if (sequence === readSequence.current) setResult({ status: "unconfirmed", recordsAdded: 0, duplicates: 0,
        message: failureText(error, "Restore could not be confirmed. Keep this file and retry the reviewed restore.") });
    } finally { if (sequence === readSequence.current) setBusy(null); }
  }
  async function discoverReceipts() {
    const sequence = ++readSequence.current;
    setBusy("receipts"); setNotice(null);
    try {
      const items = await listEconomicSourceRestoreReceipts();
      if (sequence === readSequence.current) setReceipts(items);
    } catch (error) { if (sequence === readSequence.current) setNotice(failureText(error, "Saved recovery records could not be read. Keep the original backup and retry.")); }
    finally { if (sequence === readSequence.current) setBusy(null); }
  }
  async function reviewReceipt(receiptId: string) {
    const sequence = ++readSequence.current;
    setBusy("resume"); setNotice(null); setPreview(null); setPlan(null); setResult(null); setReceiptSelection(false);
    try {
      const nextPlan = await resumeEconomicSourceRestore(receiptId, bundle ?? undefined);
      if (sequence !== readSequence.current) return;
      setPlan(nextPlan); setPreview(nextPlan.preview); setReceiptSelection(true);
      setReviewOrigin(bundle ? "file" : "saved_recovery");
    } catch (error) { if (sequence === readSequence.current) setNotice(failureText(error, "This saved recovery could not be reviewed. Keep its original backup and retry.")); }
    finally { if (sequence === readSequence.current) setBusy(null); }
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
    <p>Choose a JSON backup or an earlier single-record Markdown export, up to 25 MB. Files are read locally. A backup with originals verifies file hashes and source relationships before preview; this does not verify publisher authenticity, authorship, factual accuracy or current freshness.</p>
    <label>Investigation recovery file<input type="file" disabled={Boolean(busy)} accept=".json,.md,.markdown,application/json,text/markdown,text/plain" onChange={(event) => { void readFile(event.target.files?.[0]); event.target.value = ""; }} /></label>
    {linked && <div className="investigation-account-restore"><button type="button" disabled={Boolean(busy)} onClick={() => void readAccount()}>Restore from research account</button>
      <p>Reads every saved update in your linked research account into the same review below. Nothing is restored until you review and confirm it.</p></div>}
    {fileName && <p>Selected file: {fileName}</p>}
    {busy && <p role="status">{({ file: "Reading and verifying the recovery file locally…", account: "Reading your research account copy…", preview: "Preparing the exact selected recovery review…",
      restore: "Recovering the reviewed original files and research, then checking both copies…", receipts: "Reading saved recovery records locally…", resume: "Reviewing the saved recovery and its exact retained files…" })[busy]}</p>}
    {notice && <p role="status">{notice}</p>}
    <div className="investigation-recovery-receipts">
      <button type="button" disabled={Boolean(busy)} onClick={() => void discoverReceipts()}>Review interrupted recoveries</button>
      <p>Saved recovery records can help resume an interrupted restore after reload. Listing and reviewing them do not write research or request the source archive. Keep the original backup if files still need to be copied.</p>
      {receipts && (!receipts.length ? <p>No saved recovery records were found in this browser.</p> : <ul className="investigation-transfer-rows">{receipts.map((receipt) => <li key={receipt.id}>
        <strong>{receipt.status === "pending" ? "Recovery pending confirmation" : "Recovery previously acknowledged"}</strong>
        <p>Recovery ID: <code>{receipt.id}</code> · Created <time dateTime={receipt.createdAt}>{receipt.createdAt}</time> · {receipt.captureIds.length} original source references</p>
        {receipt.status === "complete" && <p>Acknowledged {receipt.completedAt}. This historical acknowledgement does not prove that the research or originals are still available now.</p>}
        <button type="button" disabled={Boolean(busy)} onClick={() => void reviewReceipt(receipt.id)}>Review this recovery: {receipt.id}</button>
      </li>)}</ul>)}
    </div>
    {backup && !receiptSelection && <>
      <p>{backup.scope === "single-record" ? "Single-record recovery; this file does not contain a whole investigation history. Recovery envelope prepared" : "Selected-investigation backup · File created"} <time dateTime={backup.createdAt}>{backup.createdAt}</time></p>
      {bundle ? <><OriginalCounts bundle={bundle} /><OlderOriginalsDisclosure records={backup.records} /><p>Complete original-file format. All included original bytes and source identities passed file verification. Only an explicitly reviewed selection can be restored.</p></>
        : <p>Research-only recovery. Original source files are not included in this JSON or Markdown file and are not retrieved as part of this research-only restore.</p>}
      <fieldset disabled={Boolean(busy)}><legend>Investigations to restore</legend>{views.map((view) => <label className="investigation-transfer-choice" key={view.id}>
        <input type="checkbox" checked={selected.includes(view.id)} onChange={(event) => chooseRestore(view.id, event.target.checked)} />
        <span><strong>{view.ticker} · {titleFor(view)}</strong><small>{view.drafts.length} drafts · {view.versions.length} saved updates</small><small>Investigation ID: {view.id}</small></span>
      </label>)}</fieldset>
      <button type="button" disabled={!selected.length || Boolean(busy)} onClick={() => void review()}>Preview selected restore</button>
    </>}
    {result && <p role="status">{result.message} {confirmed && `${result.recordsAdded} records added; ${result.duplicates} exact duplicates retained.`}</p>}
    {preview && <div className="investigation-transfer-preview" aria-label="Restore preview">
      <h4>{confirmed ? "Recovered selection" : "Review this restore"}</h4>
      {receiptSelection && plan && <p>Saved recovery review: <code>{plan.receipt.id}</code>. The original selection below is fixed. Choose a different file to start a separate recovery.</p>}
      <p>{preview.rows.length} investigations · {preview.backup.records.length} records. Original record identities, dates and source snapshots are preserved; imported authorship and factual accuracy remain unverified.</p>
      {plan ? <><p>{plan.receipt.captureIds.length} required original source references are included in this exact review. Restoring first saves an interrupted-recovery record and original files, then the saved research. The research and every required original must be checked before recovery is confirmed.</p><OlderOriginalsDisclosure records={preview.backup.records} /></>
        : preview.backup.records.some((item) => hasEconomicOriginalReferences(item.record.content)) && <p className="source-note">{ECONOMIC_RESEARCH_ONLY_WARNING}</p>}
      {preview.warnings.length > 0 && <ul>{preview.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
      <ul className="investigation-transfer-rows">{preview.rows.map((row) => <li key={row.id}><strong>{row.ticker} · {row.title}</strong><p>Investigation ID: <code>{row.id}</code></p>
        <p>{row.drafts} drafts · {row.updates} updates · {row.attachments} attachments · {row.newRecords} new records · {row.duplicates} exact duplicates</p>
        {row.conflicts.length > 0 && <p>Conflicting record IDs: {row.conflicts.join(", ")}. Existing content will not be overwritten.</p>}
        {row.missingParents.length > 0 && <p>Missing parent updates: {row.missingParents.join(", ")}. This is incomplete history.</p>}
        {row.concurrentUpdates && <p>Separate current updates will remain separate.</p>}
      </li>)}</ul>
      <RecordsReview key={`${preview.id}:${confirmed ? "stored" : "preview"}`} records={preview.backup.records} onOpen={confirmed ? inspect : undefined} originalSourceAccess={confirmed ? undefined : previewAccess} />
      {!confirmed && <button type="button" disabled={!preview.canRestore || Boolean(busy)} onClick={() => void restore()}>{result?.status === "unconfirmed" ? "Retry reviewed restore" : "Restore reviewed investigations"}</button>}
      {!preview.canRestore && <p>This selection cannot be restored. Resolve its conflicts or choose another selection, then preview it again.</p>}
    </div>}
  </section>;
}

export function InvestigationTransfer() {
  return <details className="investigation-transfer"><summary>Back up or restore investigations</summary>
    <p>Personal investigations only: questions, drafts, saved updates and their embedded sources. This does not transfer separate company notes, saved-research libraries, alerts, account access or synchronization.</p>
    <p>The backup contains private research text and copied source snapshots. A successful download lets you keep a portable local copy.</p>
    <AccountPanel /><BackupPanel /><RestorePanel />
  </details>;
}
