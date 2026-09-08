import { safeSourceUrl } from "../documents/SourceLink";
import type { Citation } from "../../api/answers";
import { citationInputs, conflictingCitationFields } from "../chat/printReferences";
import { normalizeCitation, type ResearchPin } from "./store";
import { answerText, type SavedAnswer } from "./answerSnapshot";
import { citationStatementCoverageText } from "../financials/statementCoverage";
import { earningsCitationResolver, earningsMeaning, type EarningsResolver } from "../financials/earningsMeaning";

// Saved filing text is quoted literally; it must not become executable HTML
// if this Markdown memo is later opened in a renderer.
const literalText = (text: string) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

export interface MemoNoteState {
  savedAt: string | null;
  status: "saved" | "unsaved" | "conflict" | "unconfirmed";
}

const NOTE_STATUS: Record<MemoNoteState["status"], string> = {
  saved: "Saved in this browser", unsaved: "Unsaved changes in this tab",
  conflict: "Unsaved changes · Conflict with another tab", unconfirmed: "Save status unavailable",
};
const supplied = (value: unknown) => value !== undefined && value !== null && value !== "" && !(Array.isArray(value) && !value.length);
function metadataText(value: unknown): string {
  if (typeof value === "string" || typeof value === "number") return String(value);
  if (Array.isArray(value) && value.every((entry) => typeof entry === "string" || typeof entry === "number")) return value.join(", ");
  try { return JSON.stringify(value) ?? "Unreadable saved metadata"; }
  catch { return "Unreadable saved metadata"; }
}

// Keep both original representations when fields differ. A memo must not
// choose a period, basis or source identity that the saved record does not settle.
function metadata(citation: Citation, field: string, label: string, required = false): string[] {
  const candidates = [["Citation", citation[field]], ["Source span", citation.evidence_span?.[field]]] as const;
  const values = candidates.filter(([, value]) => supplied(value));
  if (!values.length) return required ? [`${label}: Unknown`] : [];
  const distinct = new Set(values.map(([, value]) => JSON.stringify(value)));
  return distinct.size === 1 ? [`${label}: ${metadataText(values[0][1])}`]
    : [`${label}: Recorded fields differ; ${values.map(([origin, value]) => `${origin}: ${metadataText(value)}`).join(" · ")}`];
}

function periodMetadata(citation: Citation): string[] {
  const datePeriod = typeof citation.period === "string" && /^\d{4}-\d{2}-\d{2}$/.test(citation.period);
  // Legacy citations sometimes carry only `period`. Preserve it and use an
  // explicit date only as the end; never infer the beginning of a duration.
  const period = { ...citation,
    ...(datePeriod && !supplied(citation.period_end) && !supplied(citation.evidence_span?.period_end) ? { period_end: citation.period } : {}),
    ...(!datePeriod && !supplied(citation.period_label) && !supplied(citation.evidence_span?.period_label) ? { period_label: citation.period } : {}),
  };
  return [...metadata(period, "period_label", "Period label", true), ...metadata(period, "start_date", "Period start", true),
    ...metadata(period, "period_end", "Period end", true), ...metadata(period, "period_basis", "Period basis", true),
    ...metadata(period, "period_kind", "Period kind"), ...metadata(period, "duration_months", "Duration in months"),
    ...metadata(period, "months", "Recorded months"), ...metadata(citation, "period", "Original period field")];
}

function sourceMetadata(citation: Citation): string[] {
  const raw = citation.evidence_span?.kind === "raw_filing_source";
  const coordinates = raw || supplied(citation.evidence_span?.start) || supplied(citation.evidence_span?.end);
  return [...metadata(citation, "kind", "Evidence kind"),
    ...(raw ? ["Raw filing source support. Coordinates refer to the saved source content; they do not establish an indexed passage."] : []),
    ...metadata(citation, "document_id", "Document", true),
    ...metadata(citation, "chunk_id", raw ? "Recorded chunk identity (raw source metadata)" : "Primary indexed passage"),
    ...metadata(citation, "chunk_ids", raw ? "Recorded chunk identities (raw source metadata)" : "Indexed passages"),
    ...metadata(citation, "offset_basis", "Offset basis", coordinates),
    ...metadata(citation, "start", "Recorded start offset", coordinates), ...metadata(citation, "end", "Recorded end offset", coordinates),
    ...metadata(citation, "source_sha256", "Source SHA-256", raw),
    ...metadata(citation, "chunk_content_sha256", "Indexed passage SHA-256"),
    ...metadata(citation, "document_content_sha256", "Original document SHA-256"),
    ...metadata(citation, "filename", "Document filename"), ...metadata(citation, "doc_type", "Document type"),
    ...metadata(citation, "report_date", "Filing report date"),
    ...metadata(citation, "value_start", "Printed value start offset"), ...metadata(citation, "value_end", "Printed value end offset"),
    ...metadata(citation, "element_id", "Source element ID"), ...metadata(citation, "evidence_role", "Evidence role")];
}

function supportingEvidenceMetadata(citation: Citation): string[] {
  const lines: string[] = [];
  const seen = new Set<string>();
  for (const value of [citation.supporting_evidence, citation.evidence_span?.supporting_evidence]) {
    if (!supplied(value)) continue;
    if (!Array.isArray(value)) { lines.push("Supporting evidence roles: Unreadable saved metadata"); continue; }
    for (const entry of value) {
      if (!entry || typeof entry !== "object" || typeof entry.role !== "string" || typeof entry.evidence_id !== "string") {
        lines.push("Supporting evidence role: Unreadable saved metadata"); continue;
      }
      const text = `Supporting evidence: ${entry.role} · [${entry.evidence_id}]`;
      if (!seen.has(text)) { lines.push(text); seen.add(text); }
    }
  }
  return lines;
}

// Shared by company memos and exact-version investigation exports.
export function pinReferenceText(raw: Citation, ticker: string, resolve?: EarningsResolver): string {
  const citation = normalizeCitation(raw);
  if (!citation) return "This saved source could not be exported because its evidence is malformed.";
  const lines = [`[${citation.n}] ${citation.header ?? citation.metric ?? "Evidence"}`,
    `${citation.ticker ?? ticker} · ${citation.form ?? "Form unavailable"} · ${citation.accession ?? "Accession unavailable"}`,
    ...metadata(raw, "cik", "Company CIK"), ...metadata(raw, "company", "Company"),
    ...metadata(raw, "filed_date", "Filed date", true), ...metadata(raw, "section", "Section", true),
    ...periodMetadata(raw), ...sourceMetadata(raw), ...supportingEvidenceMetadata(raw)];
  for (const [field, label] of [["concept", "Concept"], ["row", "Source row"], ["column", "Source column"],
    ["printed", "As printed"], ["currency", "Currency"], ["scale", "Recorded scale"], ["printed_precision", "Printed resolution in native units"], ["unit_basis", "Unit basis"]]) {
    lines.push(...metadata(raw, field, label));
  }
  const coverage = citationStatementCoverageText(citation);
  if (coverage) lines.push(coverage);
  const meaning = earningsMeaning(raw, resolve);
  if (meaning.text) lines.push(meaning.text);
  // Retain original annotations separately from the checked explanation, so
  // malformed or conflicting saved metadata is never silently rewritten.
  for (const [field, label] of [["earnings_scope", "Recorded earnings scope"], ["earnings_scope_basis", "Recorded scope basis"], ["earnings_context", "Recorded ratio context"]]) lines.push(...metadata(raw, field, label));
  const conflict = conflictingCitationFields(raw);
  if (conflict) {
    lines.push(`Source fields conflict (${Object.keys(conflict).join(", ")}); no resolved value chosen.`);
    // Unsafe source URLs are omitted just as they are from ordinary links.
    for (const [field, values] of Object.entries(conflict)) {
      const retained = field === "source" && Array.isArray(values) ? values.map((value) => safeSourceUrl(value)).filter(Boolean) : values;
      lines.push(`Original conflicting ${field}: ${metadataText(retained)}`);
    }
  } else if (citation.value != null) lines.push(`Exact value: ${citation.value} ${citation.unit ?? ""}`);
  else if (citation.derived || ["derived_fact", "structured_fact"].includes(String(citation.evidence_span?.kind))
    || citation.evidence_span?.kind !== "raw_filing_source" && (raw.value === null || raw.evidence_span?.value === null)) lines.push("Exact value: Unavailable");
  if (!conflict && citation.formula) lines.push(`Formula: ${citation.formula}`);
  const inputs = citationInputs(raw);
  if (inputs.length || citation.formula) lines.push(`Inputs: ${inputs.join(", ") || "Unavailable"}`);
  // A selected sentence and its wider supporting passage can differ. Both
  // remain literal evidence, with only identical text deduplicated.
  for (const text of new Set([raw.snippet, raw.evidence_span?.text])) if (typeof text === "string" && text) lines.push("", text);
  const url = safeSourceUrl(citation.source_url ?? citation.url);
  if (url && !conflict) lines.push("", `Source: ${url}`);
  return lines.join("\n");
}

export function researchMemo(ticker: string, note: string, pins: ResearchPin[], answers: SavedAnswer[] = [], noteState?: MemoNoteState): string {
  const noteTime = noteState?.savedAt && Number.isFinite(Date.parse(noteState.savedAt)) ? `Last successful note save: ${noteState.savedAt}` : "Note save time: Unknown";
  const lines = [`# ${ticker} research memo`, "", "Personal notes and saved source snapshots from this browser.", "", "## Notes", "",
    `Note save status: ${noteState ? NOTE_STATUS[noteState.status] : "Save status unavailable"}`, noteTime, "", note || "No notes recorded.", "", "## Saved evidence", ""];
  pins.forEach((pin, index) => {
    lines.push(`### ${index + 1}. ${pin.bundle.is_synthetic ? "Synthetic demo source" : "Filing source"}`, "",
      `Source snapshot created: ${pin.savedAt}`, `Saved source ID: ${pin.id} · Root reference: [${pin.rootId}]`, "");
    // The earlier compact pin format omitted periods and source coordinates.
    // Export each complete reference instead, keeping its original graph order.
    const resolve = earningsCitationResolver(pin.bundle.citations);
    for (const citation of pin.bundle.citations) lines.push(literalText(pinReferenceText(citation, ticker, resolve)), "");
  });
  if (answers.length) lines.push("## Saved answers", "", ...answers.filter((answer) => answer.ticker === ticker)
    .flatMap((answer, index) => [`### ${index + 1}. Saved answer`, `Snapshot created: ${answer.savedAt}`, "", literalText(answerText(answer)), ""]));
  return lines.join("\n");
}

export function downloadMemo(ticker: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `${ticker}-research-memo.md`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
