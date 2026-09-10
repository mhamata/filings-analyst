import type { Citation } from "../../api/answers";
import type { InvestigationDraft, InvestigationVersion } from "./investigationModels";
import { savedReportText } from "./reportSnapshot";
import { economicSnapshotText } from "./economicSnapshotText";
import { calendarPreparationText } from "./calendarPreparation";

type Record = InvestigationDraft | InvestigationVersion;
export interface InvestigationSearchHit {
  record: Record;
  kind: "draft" | "version";
  timestamp: string;
  matchedField: string;
  excerpt: string;
}
const fold = (text: string) => text.toLocaleLowerCase("en-US");

function sourceWords(citation: Citation): string {
  return [...new Set([citation.ticker, citation.company, citation.header, citation.accession, citation.form,
    citation.filed_date, citation.section, citation.metric, citation.period, citation.period_label, citation.period_end,
    citation.unit, citation.value, citation.snippet, citation.evidence_span?.text,
    citation.evidence_span?.period_basis, citation.evidence_span?.start_date])]
    .filter((value) => typeof value === "string" || typeof value === "number").join("\n");
}

/** Search only the selected records' embedded research. Library changes and
 * remote filing search cannot substitute a newer source into an old result. */
function recordFields(record: Record): [string, string][] {
  const content = record.content;
  const fields: [string, string][] = [["Company", record.ticker], ["Title", content.title], ["Question", content.question],
    ["Conclusion", content.workingView], ["Assumptions", content.assumptions], ["Open questions", content.openQuestions],
    ["Reconsideration triggers", content.reviewTriggers]];
  for (const preparation of content.calendarPreparations ?? []) fields.push(["Calendar preparation and review", calendarPreparationText(preparation)]);
  for (const attachment of content.attachments) {
    fields.push(["Personal evidence explanation", attachment.note]);
    const snapshot = attachment.snapshot;
    if (snapshot.kind === "pin") {
      fields.push(["Saved source", snapshot.pin.bundle.citations.map(sourceWords).join("\n")]);
    } else if (snapshot.kind === "economic") {
      fields.push(["Economic release snapshot", economicSnapshotText(snapshot.economic)]);
    } else {
      const answer = snapshot.answer;
      fields.push(["Saved answer", [answer.question, answer.text, answer.trustLine, answer.sourceScope, ...answer.limitations].filter(Boolean).join("\n")]);
      // A report may carry the substantive answer in tables instead of prose.
      if (answer.report) fields.push(["Saved report", savedReportText(answer.report, answer.reportPresentation)]);
      fields.push(["Answer sources", answer.references.map((entry) => [entry.note, sourceWords(entry.citation)].filter(Boolean).join("\n")).join("\n")]);
    }
  }
  return fields;
}

function excerpt(text: string, tokens: string[]): string {
  const compact = text.replace(/\s+/g, " ").trim();
  const positions = tokens.map((token) => fold(compact).indexOf(token)).filter((position) => position >= 0);
  const start = Math.max(0, (positions.length ? Math.min(...positions) : 0) - 45);
  const end = Math.min(compact.length, start + 190);
  return `${start ? "…" : ""}${compact.slice(start, end)}${end < compact.length ? "…" : ""}`;
}

export function searchInvestigations(records: Record[], query: string, ticker = ""): InvestigationSearchHit[] {
  const tokens = fold(query).trim().split(/\s+/).filter(Boolean);
  return records.flatMap((record): InvestigationSearchHit[] => {
    if (ticker && record.ticker !== ticker) return [];
    const fields = recordFields(record);
    const searchable = fold(fields.map(([, text]) => text).join("\n"));
    if (!tokens.every((token) => searchable.includes(token))) return [];
    const matched = tokens.length ? fields.find(([, text]) => tokens.some((token) => fold(text).includes(token))) : fields.find(([name, text]) => name === "Question" && text);
    const version = "generation" in record;
    return [{ record, kind: version ? "version" : "draft", timestamp: version ? record.createdAt : record.updatedAt,
      matchedField: matched?.[0] ?? "Investigation", excerpt: excerpt(matched?.[1] ?? record.content.title, tokens) }];
  }).sort((left, right) => Date.parse(right.timestamp) - Date.parse(left.timestamp) || left.record.id.localeCompare(right.record.id));
}
