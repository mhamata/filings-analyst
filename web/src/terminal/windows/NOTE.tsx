// NOTE · Thesis checklist. Browser-local (DECISIONS-v1.2): notes use the
// existing research store, keyed by issuer, and the checks use a small
// terminal store (thesis.ts). A check grades itself only from a server metric
// with its evidence id; checks that depend on a missing source say "cannot
// grade: source not available" and name it.
import { useState, type FormEvent } from "react";

import { useResearchStore } from "../../features/research/store";
import { useWindowScope } from "../WindowScope";
import { useIssuerMetrics } from "./dataB";
import { Evidence, SourceState } from "./sharedB";
import {
  CHECK_METRICS, CHECK_METRIC_KEYS, SUGGESTED_CHECKS, gradeCheck, thresholdText, useThesisStore, type CheckMetricKey, type GradeState,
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

export function NOTEWindow() {
  const { issuer } = useWindowScope();
  const metrics = useIssuerMetrics(issuer, "quarterly");
  const saved = useThesisStore((state) => state.checks[issuer]);
  const removeCheck = useThesisStore((state) => state.removeCheck);
  const note = useResearchStore((state) => state.notes[issuer] ?? "");
  const setNote = useResearchStore((state) => state.setNote);
  const storageError = useResearchStore((state) => state.storageError);
  const checks = saved ?? SUGGESTED_CHECKS;
  const grades = checks.map((check) => ({ check, grade: gradeCheck(check, metrics.isError ? undefined : metrics.data) }));
  const tally = (state: GradeState) => grades.filter((entry) => entry.grade.state === state).length;

  return (
    <div className="wb">
      <div className="wb-verdict" role="status">
        <b>{tally("met")}</b> met · <b>{tally("missed")}</b> missed · <b>{tally("pend")}</b> pending · <b>{tally("na")}</b> cannot grade
        {!saved && <span className="wb-note"> — suggested checks for {issuer}; add or remove one to keep your own list.</span>}
      </div>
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
        <p className="wb-note">{storageError ?? "Saved in this browser only; the same notes appear in the classic workspace's research pane."}</p>
      </section>
    </div>
  );
}
