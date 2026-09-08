// The evidence pane's words and the pure decisions behind them: which kind
// of evidence a citation is, the fact line (mirroring fa/present/citations
// .fact_line), the highlighted span and the binding strip's copy.
import type { Citation, PresentationCitation, Report } from "../../api/answers";
import { factsSummary } from "../../lib/report";
import { formatMultiple } from "../../lib/format";
import { EXCERPT_UNAVAILABLE } from "../chat/fallbacks";
import { citationStatementCoverageText } from "../financials/statementCoverage";
import { earningsMeaning, type EarningsResolver } from "../financials/earningsMeaning";

export const EMPTY_COPY = "Click a [1], [F1] or [D1] chip or a source card to open the cited passage or cell here.";
export const BINDING_LABEL = "Binding";
export const COPY_LABEL = "Copy with citation";
export const COPIED_NOTE = "Copied with citation.";
export const COPY_UNAVAILABLE_NOTE = "Copying is not available in this browser. Select the excerpt to copy it.";
export const COMPUTED_NOTE = "Recomputed from its inputs before display. Inputs open their own cells.";
export const INPUTS_LABEL = "inputs";
export const PASSAGE_BINDING_TAIL = "every figure and name in the answer sentence appears in this passage.";
export const FORM_UNAVAILABLE = "Form unavailable";
export const NOT_PROVIDED = "Not provided";
export const FACT_COLUMNS = ["Line", "Period", "Value"] as const;

export type EvidenceKind = "passage" | "fact" | "derived" | "raw";

/** The evidence span decides: a text block, a statement cell or a formula.
 *  Without a span the presentation's kind, then the marker, stands in. */
export function evidenceKind(citation: Citation, card?: PresentationCitation | null): EvidenceKind {
  const span = citation.evidence_span?.kind;
  if (span === "raw_filing_source") return "raw";
  if (span === "structured_fact") return "fact";
  if (span === "derived_fact") return "derived";
  if (span === "filing_text") return "passage";
  if (card) return card.kind;
  const first = String(citation.n)[0]?.toUpperCase();
  return first === "F" ? "fact" : first === "D" ? "derived" : "passage";
}

/** The value the way the source card reads it: "$94.0 billion", "$1.57 per
 *  share", "15.0 million shares". */
export function factValueText(value: number | null | undefined, unit: string | null | undefined): string | null {
  const number = Number(value);
  if (value === null || value === undefined || !Number.isFinite(number)) return null;
  const sign = number < 0 ? "-" : "";
  const magnitude = Math.abs(number);
  const unitText = unit ?? "";
  const grouped = (digits: number) => magnitude.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  if (unitText === "USD") {
    if (magnitude >= 1e9) return `${sign}$${(magnitude / 1e9).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} billion`;
    if (magnitude >= 1e6) return `${sign}$${(magnitude / 1e6).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} million`;
    return `${sign}$${grouped(0)}`;
  }
  if (unitText === "USD/shares") return `${sign}$${grouped(2)} per share`;
  if (unitText === "shares") {
    return magnitude >= 1e6
      ? `${sign}${(magnitude / 1e6).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} million shares`
      : `${sign}${grouped(0)} shares`;
  }
  return `${sign}${magnitude.toLocaleString("en-US")} ${unitText}`.trim();
}

/** "revenue" from "revenue"; "net income" from "net_income". */
export function metricText(citation: Citation): string {
  return String(citation.metric || "").replace(/_/g, " ");
}

/** One plain sentence above a structured fact: "Revenue for the period ended
 *  2026-06-27: $94.0 billion". */
export function factLine(citation: Citation): string | null {
  const shown = factValueText(citation.value, citation.unit);
  if (shown === null) return null;
  const metric = (metricText(citation) || "value");
  const periodEnd = String(citation.period_end || citation.period || "");
  const period = periodEnd ? ` for the period ended ${periodEnd}` : "";
  // Python's capitalize() also lowercases the rest, but every metric key it
  // sees is lowercase already; only a report label such as "Diluted EPS" (a
  // cell the narrative never cited) reaches this side, and it keeps its case.
  return `${metric.charAt(0).toUpperCase()}${metric.slice(1)}${period}: ${shown}`;
}

export function passageText(citation: Citation): string | null {
  const span = citation.evidence_span;
  if (!span || span.kind !== "filing_text" || typeof span.text !== "string") return null;
  const text = span.text.trim();
  return text || null;
}

/** The snippet without the ellipsis a truncated teaser ends with. */
export function snippetText(citation: Citation): string {
  return String(citation.snippet ?? "").replace(/(?:\.\.\.|…)$/, "").trim();
}

export interface Highlight {
  before: string;
  match: string;
  after: string;
}

/** Where the cited sentence sits inside a block of text, or null when the
 *  block does not carry it verbatim. */
export function highlight(text: string, snippet: string): Highlight | null {
  if (!snippet) return null;
  const at = text.indexOf(snippet);
  if (at === -1) return null;
  return { before: text.slice(0, at), match: snippet, after: text.slice(at + snippet.length) };
}

function formOf(citation: Citation, card?: PresentationCitation | null): string {
  if (citation.form) return String(citation.form);
  return card && card.form !== FORM_UNAVAILABLE ? card.form : "";
}

function periodOf(citation: Citation, card?: PresentationCitation | null): string {
  const own = citation.period_end || citation.period_label || citation.period;
  if (own) return String(own);
  return card && card.period !== NOT_PROVIDED ? card.period : "";
}

export interface FactBinding {
  line: string;
  unit: string;
  periodEnd: string;
  formFiled: string;
  accession: string;
}

/** Cell {line} · {unit} · period ended {end} · {form} filed {date} · accession {acc}. */
export function factBinding(citation: Citation, card?: PresentationCitation | null): FactBinding {
  const form = formOf(citation, card);
  const filed = String(citation.filed_date || "");
  return {
    line: metricText(citation) || String(citation.evidence_span?.concept || card?.section || ""),
    unit: String(citation.unit || ""),
    periodEnd: periodOf(citation, card),
    formFiled: form ? `${form}${filed ? ` filed ${filed}` : ""}` : "",
    accession: String(citation.accession || card?.accession || ""),
  };
}

/** Sentence in {section} of the {form} for {period}; every figure and name
 *  in the answer sentence appears in this passage. Accession {acc}. */
export function passageBinding(citation: Citation, card?: PresentationCitation | null): string {
  // Supporting context is its own source; it does not claim to establish an
  // answer sentence or borrow the primary observation's document identity.
  if (citation.evidence_span?.evidence_role) return sourceContextBinding(citation);
  const section = String(citation.section || card?.section || "");
  const form = formOf(citation, card);
  const period = periodOf(citation, card);
  const where = [section ? `Sentence in ${section}` : "Sentence", form ? `of the ${form}` : "", period ? `for ${period}` : ""].filter(Boolean).join(" ");
  const accession = String(citation.accession || card?.accession || "");
  return `${where}; ${PASSAGE_BINDING_TAIL}${accession ? ` Accession ${accession}.` : ""}`;
}

export function sourceContextBinding(citation: Citation): string {
  const role = citation.evidence_span?.evidence_role;
  const label = ["period", "unit", "definition"].includes(String(role)) ? `${role} context` : "reported observation";
  const source = citation.evidence_span?.kind === "raw_filing_source" ? "Original filing metadata" : "Filing passage";
  return `${source} · ${label} · ${citation.form ?? "Form unavailable"}${citation.filed_date ? ` filed ${citation.filed_date}` : ""} · accession ${citation.accession ?? "unavailable"}.`;
}

export interface SupportingSource { role: string; evidenceId: string; citation: Citation | null }

/** Keep missing context visible and attach each quote to its own filing. */
export function supportingSources(citation: Citation, resolve: (id: string) => Citation | null): SupportingSource[] {
  const refs = citation.evidence_span?.supporting_evidence;
  if (!Array.isArray(refs)) return [];
  return refs.flatMap((ref: unknown) => {
    if (!ref || typeof ref !== "object" || !("role" in ref) || !("evidence_id" in ref)
      || !["period", "unit", "definition"].includes(String(ref.role)) || typeof ref.evidence_id !== "string") return [];
    return [{ role: String(ref.role), evidenceId: ref.evidence_id, citation: resolve(ref.evidence_id) }];
  });
}

export interface DerivedFigure {
  formula: string;
  value: number | null;
  unit: string;
  inputs: string[];
  display?: "multiple";
}

export function derivedFigure(citation: Citation): DerivedFigure {
  const span = citation.evidence_span;
  const value = span?.value ?? citation.value;
  return {
    formula: String(span?.formula ?? citation.formula ?? ""),
    value: value === null || value === undefined ? null : Number(value),
    unit: String(span?.unit ?? citation.unit ?? ""),
    inputs: (span?.inputs ?? citation.inputs ?? []).map(String),
    ...((span?.display ?? citation.display) === "multiple" ? { display: "multiple" as const } : {}),
  };
}

/** The filing a card stands for. A compact card is headed "Same filing as
 *  [1]", which only reads next to its sibling; alone, in the pane or on the
 *  clipboard, the filing is spelled out. */
export function cardIdentity(card: PresentationCitation): string {
  return card.same_as ? `${card.company} (${card.ticker}) · ${card.form}` : card.heading;
}

/** Compact cards still carry their own reporting period when copied away
 *  from a sibling filing. Older cards without metadata retain their section. */
export function copyIdentity(card: PresentationCitation): string {
  if (!card.same_as) return [card.heading, card.meta, card.details].filter(Boolean).join(" · ");
  const metadata = card.meta || (card.section ? `Section ${card.section}` : "");
  const accession = card.accession ? `Accession ${card.accession}` : "";
  return [cardIdentity(card), metadata, accession].filter(Boolean).join(" · ");
}

/** What "Copy with citation" puts on the clipboard: the cited words, the
 *  marker and enough identity to find the filing again. */
export function copyText(citation: Citation, card: PresentationCitation, n: string, context: SupportingSource[] = [], resolve?: EarningsResolver): string {
  const quote = snippetText(citation) || EXCERPT_UNAVAILABLE;
  const coverage = citationStatementCoverageText(citation);
  const meaning = earningsMeaning(citation, resolve).text;
  const figure = derivedFigure(citation);
  const multiple = figure.unit === "ratio" && figure.display === "multiple" && figure.value !== null
    ? `\nCalculated value: ${formatMultiple(figure.value)} (exact value ${figure.value} ratio).` : "";
  const copied = `“${quote}” [${n}] ${copyIdentity(card)}${card.url ? `\n${card.url}` : ""}${multiple}${coverage ? `\n\n${coverage}` : ""}${meaning ? `\n\n${meaning}` : ""}`;
  if (!context.length) return copied;
  return [copied, "Supporting context (each source retains its own filing):", ...context.map((entry) => {
    if (!entry.citation) return `${entry.role} [${entry.evidenceId}]: Source unavailable.`;
    const source = entry.citation;
    return `${entry.role} [${entry.evidenceId}]: “${snippetText(source) || EXCERPT_UNAVAILABLE}”\n${source.ticker ?? "Company unavailable"} · ${sourceContextBinding(source)}${source.section ? ` Section ${source.section}.` : ""}${source.source_url || source.url ? `\n${source.source_url || source.url}` : ""}`;
  })].join("\n\n");
}

/** The navigator's summary: the presentation's facts line, else the same
 *  words rebuilt here; a demo report whose rows carry no accession is
 *  "Facts used · 3 statement cells" rather than "from 0 filings". */
export function navigatorSummary(report: Report, presented: string | null | undefined): string | null {
  if (presented) return presented;
  const sources = report.sources ?? [];
  if (!sources.length) return null;
  if (sources.some((row) => row.accession)) return factsSummary(report);
  return `Facts used · ${sources.length} statement cells`;
}
