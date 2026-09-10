import type { Citation, PresentationReport, Report } from "../../api/answers";
import type { AssistantMessage } from "../../state/chat";
import type { EvidenceBundle } from "../../state/evidence";
import { presentationOf } from "../chat/fallbacks";
import { citationInputs, conflictingCitationFields, printReferences, type PrintReference } from "../chat/printReferences";
import { safeSourceUrl } from "../documents/SourceLink";
import { normalizeCitation } from "./citations";
import { reportMatchesAnswerCompanies, savedReportCompanies, savedReportText, validReportPresentation, validSavedReport } from "./reportSnapshot";
import { citationStatementCoverageText } from "../financials/statementCoverage";
import { earningsCitationResolver, earningsMeaning, type EarningsResolver } from "../financials/earningsMeaning";

/** Answers have several independent source roots. They remain distinct from
 * single-source pins, and keep ambiguous or unavailable records explicitly. */
export interface SavedAnswer {
  id: string;
  answerId: string;
  queryId: number | null;
  ticker: string;
  requestTicker: string;
  tickers: string[];
  savedAt: string;
  question: string;
  text: string;
  trustLine: string;
  route: string;
  isSynthetic: boolean;
  sourceScope: string | null;
  limitations: string[];
  report: Report | null;
  reportPresentation: PresentationReport | null;
  references: PrintReference[];
}

const tickerPattern = /^[A-Z0-9][A-Z0-9.-]{0,11}$/;
const idPattern = /^[A-Za-z0-9:_-]{1,160}$/;
const object = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));

// Browser storage is untrusted. Bound the JSON tree without normalizing away
// conflicting original fields or converting nonfinite values into null.
function plainJson(value: unknown, depth = 0): boolean {
  if (depth > 24) return false;
  if (value === null || typeof value === "string" || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (Array.isArray(value)) return value.length <= 4096 && value.every((item) => plainJson(item, depth + 1));
  return object(value) && Object.keys(value).length <= 256 && Object.values(value).every((item) => item === undefined || plainJson(item, depth + 1));
}

export function normalizeSavedAnswer(value: unknown): SavedAnswer | null {
  if (!object(value) || !plainJson(value)) return null;
  if (typeof value.id !== "string" || !idPattern.test(value.id) || typeof value.answerId !== "string" || !idPattern.test(value.answerId)) return null;
  if (value.queryId !== null && !(typeof value.queryId === "number" && Number.isSafeInteger(value.queryId) && value.queryId >= 0)) return null;
  if (typeof value.ticker !== "string" || !tickerPattern.test(value.ticker) || !Array.isArray(value.tickers) || value.tickers.length > 20 || value.tickers.some((ticker) => typeof ticker !== "string" || !tickerPattern.test(ticker))) return null;
  if (typeof value.requestTicker !== "string" || !tickerPattern.test(value.requestTicker)) return null;
  if (typeof value.savedAt !== "string" || !Number.isFinite(Date.parse(value.savedAt)) || typeof value.isSynthetic !== "boolean") return null;
  for (const field of ["question", "text", "trustLine", "route"]) if (typeof value[field] !== "string" || value[field].length > 200_000) return null;
  if (value.sourceScope !== null && typeof value.sourceScope !== "string") return null;
  if (!Array.isArray(value.limitations) || value.limitations.some((note) => typeof note !== "string")) return null;
  if (value.report !== null && !validSavedReport(value.report) || !validReportPresentation(value.reportPresentation)) return null;
  if (value.report !== null && (!reportMatchesAnswerCompanies(value.report as Report, value.tickers as string[])
    || !savedReportCompanies(value.report as Report)!.includes(value.ticker))) return null;
  if (!Array.isArray(value.references) || value.references.length > 2048 || value.references.some((entry) => !object(entry) || !object(entry.citation)
    || !(typeof entry.citation.n === "string" && idPattern.test(entry.citation.n) || typeof entry.citation.n === "number" && Number.isSafeInteger(entry.citation.n) && entry.citation.n >= 0)
    || entry.note !== undefined && typeof entry.note !== "string")) return null;
  try {
    const raw = JSON.stringify(value);
    if (raw.length > 2_000_000) return null;
    return JSON.parse(raw) as SavedAnswer;
  } catch { return null; }
}

export function snapshotAnswer(message: AssistantMessage): SavedAnswer | null {
  const result = message.result;
  if (message.pending || !result) return null;
  const candidate = !result.error_code && !result.verification_failed ? result.report : null;
  const report = candidate && validSavedReport(candidate) && reportMatchesAnswerCompanies(candidate, result.tickers) ? candidate : null;
  const limitations = candidate && !report ? ["Report omitted: its company identity disagrees with the answer's identified companies."] : [];
  const references = printReferences(result.citations ?? [], report);
  const counts = new Map<string, number>();
  for (const entry of references) { const id = String(entry.citation.n).toUpperCase(); counts.set(id, (counts.get(id) ?? 0) + 1); }
  for (const entry of references) if ((counts.get(String(entry.citation.n).toUpperCase()) ?? 0) > 1) {
    entry.note = [entry.note, "Multiple source records share this reference. Each record is retained separately; source navigation is unavailable."].filter(Boolean).join(" ");
  }
  // Narrative markers can be missing even when no formula refers to them.
  // Preserve that gap instead of silently attaching the first available fact.
  const ids = new Set(references.map((entry) => String(entry.citation.n).toUpperCase()));
  for (const match of result.answer.matchAll(/\[(\d+|[FDPWT]\d+|F)\]/gi)) {
    const id = match[1].toUpperCase();
    if (ids.has(id)) continue;
    ids.add(id);
    references.push({ citation: { n: id, header: "Answer reference" }, note: "Source details unavailable for this answer reference." });
  }
  const declared = report ? savedReportCompanies(report)! : [];
  const ticker = declared.length ? declared.includes(message.ticker) ? message.ticker : declared[0]
    : result.tickers.length === 1 ? result.tickers[0] : message.ticker;
  return normalizeSavedAnswer({ id: `answer-${crypto.randomUUID()}`, answerId: message.id, queryId: result.query_id, ticker, requestTicker: message.ticker,
    tickers: result.tickers, savedAt: new Date().toISOString(), question: message.question, text: result.answer,
    trustLine: presentationOf(result).trust_line, route: result.route, isSynthetic: result.is_synthetic,
    sourceScope: result.filing_scope ? `${result.filing_scope.ticker} · ${result.filing_scope.accessions.join(" · ")}\n${result.filing_scope.message}` : null,
    report, reportPresentation: report ? presentationOf(result).report ?? null : null, limitations,
    references });
}

export function referenceText({ citation: raw, note }: PrintReference, resolve?: EarningsResolver): string {
  const citation = normalizeCitation(raw);
  const lines = [`[${String(raw.n)}] ${citation?.header ?? citation?.metric ?? "Source details unavailable"}`];
  if (note) lines.push(note);
  if (!citation) return [...lines, "Unreadable source fields retained:", JSON.stringify(raw)].join("\n");
  lines.push([citation.ticker ?? citation.company, citation.form, citation.accession, citation.section].filter(Boolean).join(" · "));
  const start = citation.evidence_span?.start_date ?? citation.start_date;
  const end = citation.evidence_span?.period_end ?? citation.period_end ?? citation.period ?? citation.period_label;
  lines.push(`Period: ${start ? `${start} to ` : ""}${end ?? "Unavailable"}${citation.filed_date ? ` · Filed ${citation.filed_date}` : ""}`);
  const coverage = citationStatementCoverageText(citation);
  if (coverage) lines.push(coverage);
  const meaning = earningsMeaning(raw, resolve);
  if (meaning.text) lines.push(meaning.text);
  for (const [origin, record] of [["Citation", raw], ["Source span", raw.evidence_span]] as const) {
    for (const field of ["earnings_scope", "earnings_scope_basis", "earnings_context"]) if (record?.[field] != null) lines.push(`${origin} recorded ${field}: ${JSON.stringify(record[field])}`);
  }
  const conflict = conflictingCitationFields(raw);
  if (conflict) lines.push(`Source fields conflict; no resolved value chosen. Original fields: ${JSON.stringify(conflict)}`);
  else if (citation.value != null) lines.push(`Exact value: ${citation.value} ${citation.unit ?? ""}`);
  else if (/^[FDT]/i.test(String(citation.n))) lines.push("Exact value: Unavailable in this source record");
  if (!conflict && citation.formula) lines.push(`Formula: ${citation.formula} · Inputs: ${citationInputs(raw).join(", ") || "Unavailable"}`);
  else if (!conflict && (citation.derived || citation.evidence_span?.kind === "derived_fact")) lines.push("Derived formula: Unavailable in this source record");
  if (!conflict) {
    const document = citation.document_id ?? citation.evidence_span?.document_id;
    const chunks = citation.chunk_ids ?? citation.evidence_span?.chunk_ids ?? (citation.chunk_id ? [citation.chunk_id] : null);
    if (document != null) lines.push(`Document: ${document}`);
    if (Array.isArray(chunks) && chunks.length) lines.push(`Passages: ${chunks.join(", ")}`);
  }
  for (const text of new Set([raw.snippet, raw.evidence_span?.text])) if (typeof text === "string" && text) lines.push(text);
  const url = safeSourceUrl(citation.source_url ?? citation.url);
  if (url && !conflict) lines.push(`Source: ${url}`);
  return lines.filter(Boolean).join("\n");
}

export function answerText(answer: SavedAnswer): string {
  const resolve = earningsCitationResolver(answer.references.map((entry) => entry.citation));
  return [answer.isSynthetic ? "SYNTHETIC DEMO ANSWER" : "ANSWER SNAPSHOT", `Saved under: ${answer.ticker} · Original company context: ${answer.requestTicker}${answer.tickers.length ? ` · Answer companies: ${answer.tickers.join(", ")}` : ""}`,
    `Answer: ${answer.answerId}${answer.queryId !== null ? ` · Query: ${answer.queryId}` : ""} · Route: ${answer.route}`, answer.trustLine, `Question: ${answer.question}`, answer.sourceScope ? `Selected filing scope: ${answer.sourceScope}` : "",
    "", answer.text, ...answer.limitations, ...(answer.report ? ["", savedReportText(answer.report, answer.reportPresentation, resolve)] : []), "", answer.isSynthetic ? "Synthetic demo references" : "Source references",
    answer.references.length ? answer.references.map((entry) => referenceText(entry, resolve)).join("\n\n") : "No source references were supplied for this answer."].filter((line) => line !== null).join("\n");
}

/** Only a unique, complete graph can open as evidence. Conflicting records
 * stay readable/copyable in the saved snapshot without choosing a winner. */
export function savedAnswerEvidence(answer: Pick<SavedAnswer, "id" | "ticker" | "isSynthetic" | "references">, rootId: string): EvidenceBundle | null {
  const groups = new Map<string, PrintReference[]>();
  for (const entry of answer.references) {
    const id = String(entry.citation.n).toUpperCase(); groups.set(id, [...(groups.get(id) ?? []), entry]);
  }
  const citations: Citation[] = [], visiting = new Set<string>(), seen = new Set<string>();
  const visit = (id: string, depth = 0): boolean => {
    const key = id.toUpperCase();
    if (depth > 64 || visiting.has(key)) return false;
    if (seen.has(key)) return true;
    const entries = groups.get(key);
    if (entries?.length !== 1 || /unavailable|conflict|unreadable/i.test(entries[0].note ?? "")) return false;
    const raw = entries[0].citation, citation = normalizeCitation(raw);
    if (!citation?.ticker || String(citation.n) !== id || conflictingCitationFields(raw)) return false;
    if ((citation.derived || citation.evidence_span?.kind === "derived_fact") && (!citation.formula || !citationInputs(raw).length)) return false;
    visiting.add(key);
    if (!citationInputs(raw).every((input) => visit(input, depth + 1))) return false;
    visiting.delete(key); seen.add(key); citations.push(citation); return true;
  };
  if (!visit(rootId)) return null;
  return { id: answer.id, ticker: answer.ticker, title: `${answer.ticker} saved answer sources`, is_synthetic: answer.isSynthetic, citations };
}
