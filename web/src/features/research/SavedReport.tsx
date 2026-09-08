import { openStandaloneEvidence } from "../evidence/open";
import { savedAnswerEvidence, type SavedAnswer } from "./answerSnapshot";
import { savedReportSections } from "./reportSnapshot";
import { useState } from "react";
import { earningsCitationResolver } from "../financials/earningsMeaning";

export function SavedReport({ answer }: { answer: SavedAnswer }) {
  const [exactValues, setExactValues] = useState(false);
  const report = answer.report;
  if (!report) return null;
  const resolve = earningsCitationResolver(answer.references.map((entry) => entry.citation));
  return <section aria-label="Saved report">
    <h5>{report.frame.title}</h5>
    <p>{report.ticker} · {report.company} · {report.periods.join(" · ")}</p>
    <label><input type="checkbox" checked={exactValues} onChange={(event) => setExactValues(event.target.checked)} /> Show exact values</label>
    {savedReportSections(report, answer.reportPresentation, { exactValues, resolve }).map((section, index) => <div key={index}>
      <h5>{section.title}</h5>
      <div className="scroll"><table className="tbl"><thead><tr>{section.columns.map((column, index) => <th key={index}>{column}</th>)}</tr></thead>
        <tbody>{section.rows.map((row, rowIndex) => <tr key={rowIndex}>{row.map((cell, index) => {
          const bundle = cell.source ? savedAnswerEvidence(answer, cell.source) : null;
          return <td key={index}>{cell.text}{cell.source && (bundle
            ? <> <button type="button" onClick={() => openStandaloneEvidence(bundle, cell.source!)}>Open saved source [{cell.source}]</button></>
            : <span className="muted"> [{cell.source}] · Source navigation unavailable</span>)}</td>;
        })}</tr>)}</tbody></table></div>
    </div>)}
    {Boolean(report.notes?.length) && <><h5>{answer.reportPresentation?.notes_label || "Data notes"}</h5>{report.notes!.map((note, index) => <p key={index}>{note}</p>)}</>}
  </section>;
}
