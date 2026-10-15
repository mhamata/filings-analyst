// NOTE · Thesis checklist. Browser-local (DECISIONS-v1.2): notes use the
// existing research store, keyed by issuer, and the checks use a small
// terminal store (thesis.ts). A check grades itself only from a server metric
// with its evidence id; checks that depend on a missing source say "cannot
// grade: source not available" and name it.
// Phase 7 (D7.6, D7.7): when the server has a work store, the checks are
// graded by the server grader (same verdicts as `gradeCheck`), falling back
// to the browser grader when it cannot be reached. With a linked research
// account, "Save checklist" stores a dated thesis_version plus its grade, and
// "Save note version" stores the note as an immutable dated version.
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { getRecord, gradeThesis, listRecords, workErrorText, type RecordMeta, type ThesisGradeResponse } from "../../api/work";
import { AccountPanel } from "../../features/account/AccountPanel";
import { accountReady, ensureOwner, useOwnerStore } from "../../features/account/ownerStore";
import { mirrorExact } from "../../features/research/accountSync";
import { useResearchStore } from "../../features/research/store";
import { LayoutAccountControls } from "../LayoutAccountControls";
import { useWindowScope } from "../WindowScope";
import { useIssuerMetrics } from "./dataB";
import { Evidence, SourceState } from "./sharedB";
import {
  CHECK_METRICS, CHECK_METRIC_KEYS, SUGGESTED_CHECKS, gradeCheck, gradeFromServer, gradingKey, serverChecks, thesisVersionBody, thresholdText,
  useThesisStore, type CheckMetricKey, type GradeState, type ThesisCheck,
} from "./thesis";

const ICON: Record<GradeState, string> = { met: "✓", missed: "✗", na: "!", pend: "·" };
const STATE_LABEL: Record<GradeState, string> = { met: "met", missed: "missed", na: "cannot grade", pend: "pending" };

function AddCheck({ issuer }: { issuer: string }) {
  const addCheck = useThesisStore((state) => state.addCheck);
  const resetChecks = useThesisStore((state) => state.resetChecks);
  const [metricKey, setMetricKey] = useState<CheckMetricKey>("revenue_yoy");
  const [op, setOp] = useState<">=" | "<=">(">=");
  const [threshold, setThreshold] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const value = Number(threshold);
    if (threshold.trim() === "" || !Number.isFinite(value)) {
      setMessage("Enter a number for the threshold.");
      return;
    }
    const problem = addCheck(issuer, { metric: metricKey, op, threshold: value });
    setMessage(problem ?? "Check added. It is saved in this browser only.");
    if (!problem) setThreshold("");
  };
  const def = CHECK_METRICS[metricKey];
  return (
    <form className="wb-form" onSubmit={submit} aria-label="Add a thesis check">
      <select aria-label="Metric" value={metricKey} onChange={(event) => setMetricKey(event.target.value as CheckMetricKey)}>
        {CHECK_METRIC_KEYS.map((key) => <option key={key} value={key}>{CHECK_METRICS[key].label}{CHECK_METRICS[key].kind === "unavailable" ? " (no source)" : ""}</option>)}
      </select>
      <select aria-label="Condition" value={op} onChange={(event) => setOp(event.target.value === "<=" ? "<=" : ">=")}>
        <option value=">=">≥</option><option value="<=">≤</option>
      </select>
      <input type="number" step="any" aria-label={`Threshold${def.kind === "metric" ? ` in ${def.unit === "$" ? "dollars" : def.unit === "pp" ? "percentage points" : "percent"}` : " in percent"}`}
        placeholder={def.kind === "metric" ? def.unit : "%"} value={threshold} onChange={(event) => setThreshold(event.target.value)} />
      <button type="submit" className="wb-btn">Add check</button>
      <button type="button" className="wb-btn" onClick={() => { resetChecks(issuer); setMessage("Checks reset to the suggestions."); }}>Reset</button>
      {message && <span className="wb-note" role="status">{message}</span>}
    </form>
  );
}

type ServerGrading = { key: string; out: ThesisGradeResponse } | { key: string; failed: true };

/** Server grades for the current checks, or null to use the browser grader. */
function useServerGrades(issuer: string, checks: readonly ThesisCheck[]): ServerGrading | null {
  const enabled = useOwnerStore((state) => Boolean(state.status?.enabled));
  const key = gradingKey(issuer, checks);
  const [result, setResult] = useState<ServerGrading | null>(null);
  useEffect(() => { void ensureOwner(); }, []);
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    gradeThesis({ ticker: issuer, checks: serverChecks(checks) })
      .then((out) => { if (live) setResult({ key, out }); })
      .catch(() => { if (live) setResult({ key, failed: true }); });
    return () => { live = false; };
  }, [key, enabled]); // key covers issuer and checks
  return result?.key === key ? result : null;
}

const uuid = () => crypto.randomUUID();
const when = (iso: string) => iso.slice(0, 16).replace("T", " ") + " UTC";

/** Dated account history for this issuer: saved checklists' grades and note versions. */
function AccountHistory({ issuer, checks, note }: { issuer: string; checks: readonly ThesisCheck[]; note: string }) {
  const linked = accountReady(useOwnerStore((state) => state.status));
  const [grades, setGrades] = useState<{ meta: RecordMeta; tally: string }[] | null>(null);
  const [notes, setNotes] = useState<RecordMeta[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      const [gradeList, noteList] = await Promise.all([listRecords({ kind: "thesis_grade", subject: issuer, limit: 10 }), listRecords({ kind: "note_version", subject: issuer, limit: 20 })]);
      const tallies = await Promise.all(gradeList.records.slice(0, 5).map(async (meta) => {
        const body = JSON.parse((await getRecord(meta.record_id)).body) as ThesisGradeResponse;
        const count = (verdict: string) => body.results.filter((item) => item.verdict === verdict).length;
        return { meta, tally: `${count("met")} met · ${count("missed")} missed · ${count("cannot_grade")} cannot grade` };
      }));
      setGrades(tallies); setNotes(noteList.records);
    } catch (error) { setNotice(`Account history could not be read. ${workErrorText(error, "")}`.trim()); }
  }, [issuer]);
  useEffect(() => { if (linked) void load(); }, [linked, load]);
  if (!linked) return <p className="wb-note">Link a research account (below) to save dated checklist grades and note versions off this browser.</p>;

  async function saveChecklist() {
    setBusy(true); setNotice(null);
    try {
      const savedAt = new Date().toISOString(), versionId = `thesis-${uuid()}`;
      const previous = await listRecords({ kind: "thesis_version", subject: issuer, limit: 1 });
      const copy = await mirrorExact({ record_id: versionId, kind: "thesis_version", subject: issuer, lineage_id: `thesis-${issuer}`,
        parent_ids: previous.records.map((meta) => meta.record_id), schema_version: 1, client_created_at: savedAt, body: thesisVersionBody(issuer, checks, savedAt) });
      if (copy.state !== "verified") { setNotice(copy.message); return; }
      const graded = await gradeThesis({ ticker: issuer, checks: serverChecks(checks), save_as: { record_id: `grade-${uuid()}`, thesis_version_id: versionId } });
      setNotice(`Checklist saved to your research account (verified) and graded at ${when(graded.graded_at)}.`);
      await load();
    } catch (error) { setNotice(`The checklist grade could not be saved. ${workErrorText(error, "Retry.")}`); }
    finally { setBusy(false); }
  }
  async function saveNote() {
    if (!note.trim()) { setNotice("Write a note before saving a version."); return; }
    setBusy(true); setNotice(null);
    try {
      const savedAt = new Date().toISOString(), recordId = `note-${uuid()}`;
      const copy = await mirrorExact({ record_id: recordId, kind: "note_version", subject: issuer, lineage_id: `note-${issuer}`,
        parent_ids: (notes ?? []).slice(0, 1).map((meta) => meta.record_id), schema_version: 1, client_created_at: savedAt,
        body: JSON.stringify({ format: "fa-note-version", ticker: issuer, savedAt, text: note }) });
      setNotice(copy.state === "verified" ? "Note version saved to your research account (verified)." : copy.message);
      await load();
    } finally { setBusy(false); }
  }
  return <section role="group" aria-label="Account history">
    <div className="act">
      <button type="button" className="wb-btn" disabled={busy} onClick={() => void saveChecklist()}>Save checklist</button>
      <button type="button" className="wb-btn" disabled={busy} onClick={() => void saveNote()}>Save note version</button>
    </div>
    {notice && <p className="wb-note" role="status">{notice}</p>}
    <div className="wb-h">Grade history · {issuer}</div>
    {grades && !grades.length && <p className="wb-note">No saved grades yet.</p>}
    {grades && grades.length > 0 && <ul aria-label="Grade history">{grades.map(({ meta, tally }) => <li key={meta.record_id}>{when(meta.created_at)} · {tally}</li>)}</ul>}
    <div className="wb-h">Note versions · {issuer}</div>
    {notes && !notes.length && <p className="wb-note">No saved note versions yet.</p>}
    {notes && notes.length > 0 && <ul aria-label="Note versions">{notes.map((meta) => <li key={meta.record_id}>{when(meta.created_at)} · {meta.chars.toLocaleString("en-US")} characters</li>)}</ul>}
  </section>;
}

export function NOTEWindow() {
  const { issuer } = useWindowScope();
  const metrics = useIssuerMetrics(issuer, "quarterly");
  const saved = useThesisStore((state) => state.checks[issuer]);
  const removeCheck = useThesisStore((state) => state.removeCheck);
  const note = useResearchStore((state) => state.notes[issuer] ?? "");
  const setNote = useResearchStore((state) => state.setNote);
  const storageError = useResearchStore((state) => state.storageError);
  const checks = saved ?? SUGGESTED_CHECKS;
  const [accountOpen, setAccountOpen] = useState(false);
  const server = useServerGrades(issuer, checks);
  const serverResults = server && "out" in server ? new Map(server.out.results.map((result) => [result.id, result])) : null;
  const grades = checks.map((check) => {
    const result = serverResults?.get(check.id);
    return { check, grade: result ? gradeFromServer(result) : gradeCheck(check, metrics.isError ? undefined : metrics.data) };
  });
  const tally = (state: GradeState) => grades.filter((entry) => entry.grade.state === state).length;

  return (
    <div className="wb">
      <div className="wb-verdict" role="status">
        <b>{tally("met")}</b> met · <b>{tally("missed")}</b> missed · <b>{tally("pend")}</b> pending · <b>{tally("na")}</b> cannot grade
        {!saved && <span className="wb-note"> — suggested checks for {issuer}; add or remove one to keep your own list.</span>}
      </div>
      {server && "out" in server && <p className="wb-note">Graded on the server at {when(server.out.graded_at)}{server.out.is_synthetic ? " · synthetic demo metrics" : ""}.</p>}
      {server && "failed" in server && <p className="wb-note">Server grading unavailable; graded in this browser from the same filed metrics.</p>}
      {metrics.isError && <SourceState query={metrics} what={`${issuer} filed metrics`} />}
      {metrics.isLoading && <p className="wb-note" role="status">Loading {issuer} filed metrics to grade the checks…</p>}
      <ul className="wb-feed" aria-label="Thesis checks">
        {grades.map(({ check, grade }) => (
          <li className="wb-chk" key={check.id}>
            <span className={`ic ${grade.state}`} role="img" aria-label={STATE_LABEL[grade.state]}>{ICON[grade.state]}</span>
            <div>
              <div>{thresholdText(check)}</div>
              <div className="act">
                <span>{grade.text}</span>
                {grade.period && <span>{grade.period}</span>}
                {grade.evidenceId && <Evidence id={grade.evidenceId} bundle={metrics.data?.bundle} />}
              </div>
            </div>
            <button type="button" className="wb-pv" aria-label={`Remove check: ${thresholdText(check)}`} onClick={() => removeCheck(issuer, check.id)}>remove</button>
          </li>
        ))}
      </ul>
      <AddCheck issuer={issuer} />
      <section role="group" aria-label="Thesis notes">
        <div className="wb-h">Notes · {issuer}</div>
        <textarea className="wb-notes" aria-label={`Research notes for ${issuer}`} value={note} placeholder="Write the thesis in two sentences before the print."
          onChange={(event) => setNote(issuer, event.target.value)} />
        <p className="wb-note">{storageError ?? "Saved in this browser; the same notes appear in the classic workspace's research pane. Save note version keeps a dated copy in your research account."}</p>
      </section>
      <AccountHistory issuer={issuer} checks={checks} note={note} />
      <details className="wb-account" onToggle={(event) => setAccountOpen(event.currentTarget.open)}><summary>Research account and saved layouts</summary>
        {accountOpen && <AccountPanel><LayoutAccountControls /></AccountPanel>}
      </details>
    </div>
  );
}
