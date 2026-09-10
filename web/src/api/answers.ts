// The answer stream and the write endpoints around it. The shapes mirror
// docs/CONTRACT-answers-v1.md: the API sends the words in `presentation`, the
// client renders structure. Draft text never arrives here; a progress event
// carries a word count only.
import { paths, postJson } from "./client";
import { postStream, type StreamEvent } from "./stream";
import type { components } from "./types";

export type FilingScope = components["schemas"]["FilingScope"];
export type FilingScopeOut = components["schemas"]["FilingScopeOut"];

export type WebTiers = "all" | "press" | "official";

export interface AnswerRequest {
  question: string;
  conversation_id: string;
  context_ticker: string | null;
  enrich: boolean | null;
  web_tiers: WebTiers;
  charge: boolean;
  filing_scope?: FilingScope | null;
}

export type AnswerRoute =
  | "numeric"
  | "narrative"
  | "comparison"
  | "recent"
  | "analysis"
  | "out_of_scope"
  | "refusal"
  | "setup_required"
  | "invalid_request"
  | "service_busy"
  | "service_error"
  | "quota_exceeded";

/** Routes that produce a grounded answer and may carry a web background card. */
export const GROUNDED_ROUTES: ReadonlySet<string> = new Set(["numeric", "narrative", "comparison", "recent", "analysis"]);

export interface EvidenceSpan {
  kind?: "filing_text" | "structured_fact" | "derived_fact" | string;
  text?: string;
  start?: number;
  end?: number;
  formula?: string;
  inputs?: string[];
  value?: number;
  unit?: string;
  concept?: string;
  period_end?: string;
  [key: string]: unknown;
}

export interface Citation {
  n: number | string;
  header?: string | null;
  snippet?: string | null;
  url?: string | null;
  source_url?: string | null;
  cik?: number | null;
  ticker?: string | null;
  company?: string | null;
  form?: string | null;
  filed_date?: string | null;
  period?: string | null;
  period_end?: string | null;
  accession?: string | null;
  section?: string | null;
  evidence_span?: EvidenceSpan | null;
  value?: number | null;
  unit?: string | null;
  tier?: number | null;
  metric?: string | null;
  derived?: boolean | null;
  formula?: string | null;
  inputs?: string[] | null;
  period_label?: string | null;
  [key: string]: unknown;
}

export interface EnrichmentSource {
  n: number;
  title?: string | null;
  url: string | null;
  domain?: string | null;
  tier?: string | null;
}

export interface EnrichmentFollowup {
  text: string;
  kind: "filings" | "web" | string;
}

export interface Enrichment {
  text: string;
  sources: EnrichmentSource[];
  tiers?: string[];
  followups?: EnrichmentFollowup[];
  dropped_units?: number;
  empty?: boolean;
  reason?: string | null;
  streaming?: boolean;
  [key: string]: unknown;
}

export interface OmittedDetail {
  sentence: string;
  reasons: string[];
  quote_covered: boolean;
  figures_present?: boolean;
}

export type NextActionKind = "retry" | "ask_instead" | "pending_filing" | "switch_ticker" | "ingest";

export interface NextAction {
  kind: NextActionKind | string;
  ticker?: string | null;
  question?: string | null;
  accession?: string | null;
  status?: string | null;
}

export interface Usage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cached_tokens?: number;
  web_search_calls?: number;
}

// ---- Report (contract section 5) ----

export interface ReportValue {
  value: number;
  unit: string;
  period_label: string;
  evidence_id: string | null;
}

export interface HeadlineRow {
  key: string;
  label: string;
  latest: ReportValue | null;
  prior: ReportValue | null;
  change: { value: number; unit: "pp" | "ratio" | string } | null;
}

export interface SeriesLine {
  key: string;
  label: string;
  unit: string;
  values: (number | null)[];
}

export interface SeriesBlock {
  periods: string[];
  lines: SeriesLine[];
}

export interface ReportFrame {
  key: string;
  title: string;
  question: string;
  [key: string]: unknown;
}

export interface ReportFinding {
  key: string;
  title: string;
  family?: string;
}

export interface ReportSource {
  evidence_id: string;
  label: string;
  statement?: string | null;
  period_label?: string | null;
  end?: string | null;
  value: number;
  unit: string;
  concept?: string | null;
  accession?: string | null;
  form?: string | null;
  filed?: string | null;
  derived?: boolean;
  derived_from?: string | null;
  url?: string | null;
}

export interface PeerCompany {
  ticker: string;
  company: string;
  latest_label: string;
}

export interface PeerValue {
  ticker: string;
  company: string;
  period_label: string;
  value: number;
  unit?: string | null;
  display?: string | null;
  evidence_id: string;
  earnings_scope?: components["schemas"]["CompanyMetricRow"]["latest"]["earnings_scope"];
  earnings_scope_basis?: components["schemas"]["CompanyMetricRow"]["latest"]["earnings_scope_basis"];
  earnings_context?: components["schemas"]["EarningsContext"] | null;
}

export interface PeerRow {
  metric: string;
  label: string;
  kind?: string;
  values: PeerValue[];
  comparison_status?: "comparable" | "not_comparable" | null;
  comparison_note?: string | null;
}

export interface ExtractedTable {
  block?: number;
  key: string;
  scale: string;
  columns: string[];
  column_periods?: (string | null)[];
  rows: { label: string; cells: (string | null)[]; values?: (number | null)[] }[];
}

export interface Report {
  company: string;
  ticker: string;
  statements: string[];
  horizon: { quarters: number; years: number };
  periods: string[];
  latest_label: string;
  headline: HeadlineRow[];
  series: Record<string, SeriesBlock>;
  notes?: string[];
  frame: ReportFrame;
  findings?: ReportFinding[];
  headings?: string[];
  compact?: boolean;
  focus_chart?: string | null;
  sources?: ReportSource[];
  peer_table?: PeerRow[];
  companies?: PeerCompany[];
  tables?: ExtractedTable[];
  [key: string]: unknown;
}

// ---- Presentation (contract section 4) ----

export type Tone = "numeric" | "narrative" | "comparison" | "recent" | "analysis" | "refusal" | "out_of_scope" | "muted" | string;

export interface PresentationBadge {
  label: string;
  tone: Tone;
}

export interface WithheldItem {
  sentence: string;
  reason: string;
}

export type CitationKind = "passage" | "fact" | "derived";

export interface PresentationCitation {
  n: string;
  kind: CitationKind;
  company: string;
  ticker: string;
  form: string;
  filed: string;
  period: string;
  section: string;
  accession: string;
  heading: string;
  same_as: string | null;
  meta: string;
  details: string | null;
  fact_line: string | null;
  show_passage: boolean;
  url: string | null;
  is_deep_link: boolean;
  link_label: string | null;
  /** Copy the presentation layer ships beyond the contract's list: its own
   *  snippet, the disclosure labels, the link's aria text and the demo note.
   *  Optional so an older server still type-checks. */
  snippet?: string | null;
  details_label?: string | null;
  passage_label?: string | null;
  link_aria?: string | null;
  synthetic_note?: string | null;
}

export interface PresentationAction {
  kind: NextActionKind | string;
  label: string | null;
  caption: string | null;
  ticker?: string | null;
  question?: string | null;
  accession?: string | null;
  status?: string | null;
  /** False for the free re-asks (retry, switch ticker). */
  charge?: boolean;
}

export interface WebWhoIs {
  body: string;
  markers: number[];
  tier: string;
}

export interface WebUnit {
  date: string | null;
  label: string | null;
  body: string;
  markers: number[];
  tier: string;
}

export interface WebSourceRow {
  n: number;
  label: string;
  url: string | null;
  tier: string;
  aria: string;
}

export interface WebFollowups {
  filings: string[];
  web: { text: string; url: string; aria: string }[];
}

export interface WebThumbs {
  prompt: string;
  thanks: string;
  up_help: string;
  down_help: string;
}

export interface PresentationWeb {
  label: string;
  legend_tiers: string[];
  tier_labels: Record<string, string>;
  who_is: WebWhoIs | null;
  units: WebUnit[];
  sources: WebSourceRow[];
  followups: WebFollowups;
  followups_label: string;
  beyond_label: string;
  empty_note: string | null;
  thumbs: WebThumbs;
  streaming?: boolean;
  can_rate?: boolean;
}

export interface RatingReason {
  code: string;
  label: string;
}

export interface PresentationRating {
  helpful: string;
  not_helpful: string;
  thanks: string;
  error: string;
  reasons: RatingReason[];
  reason_label: string;
  reason_placeholder: string;
  comment_label: string;
  comment_placeholder: string;
  submit: string;
  reason_required: string;
  comment_max: number;
  /** False when the answer cannot be rated (demo, no query id). */
  enabled?: boolean;
}

export interface PresentationReport {
  headline_title: string | null;
  facts_summary: string | null;
  peer_title: string | null;
  table_titles: string[];
  chart_titles: Record<string, string>;
  notes_label: string;
  show_notes?: boolean;
  derived_tag?: string;
  missing_value?: string;
}

export interface Presentation {
  trust_line: string;
  badge: PresentationBadge;
  route_tone: Tone;
  tier_chip: string | null;
  ticker_chips: string[];
  withheld_summary: string | null;
  /** The disclosure's summary text, "{withheld_summary} · why". */
  withheld_title?: string | null;
  withheld_items: WithheldItem[];
  withheld_note_intro: string;
  withheld_none: string;
  sources_title: string;
  sources_count: string;
  sources_hide_facts: boolean;
  citations: PresentationCitation[];
  actions: PresentationAction[];
  actions_note: string | null;
  web: PresentationWeb | null;
  rating: PresentationRating;
  report?: PresentationReport | null;
}

// ---- AnswerResult (contract section 3) ----

export interface AnswerResult {
  filing_scope?: FilingScopeOut | null;
  answer: string;
  route: AnswerRoute | string;
  tier: number | null;
  citations: Citation[];
  suggestions: string[];
  enrichment: Enrichment | null;
  tickers: string[];
  latency_ms: number;
  can_rate: boolean;
  verification_failed: boolean;
  evidence_unavailable: boolean;
  outside_corpus_transcript: boolean;
  error_code: string | null;
  source_state: string;
  usage?: Usage;
  cost_usd?: number | null;
  cache_hit?: boolean;
  conversation_continuable?: boolean;
  omitted_sentences: number;
  omitted_details: OmittedDetail[];
  citations_repaired?: number;
  next_actions: NextAction[];
  report: Report | null;
  query_id: number | null;
  is_synthetic: boolean;
  charged?: boolean;
  questions_asked?: number;
  question_limit?: number;
  /** Absent only on the partial `answer` event of an older server; the card
   *  falls back to structure-only copy in that case. */
  presentation?: Presentation | null;
}

// ---- Server-sent events (contract section 2) ----

export interface StatusEvent {
  label: string;
  node: string;
  draft: number;
}

export interface ProgressEvent {
  words: number;
}

export type AnswerEvent = AnswerResult;

export interface BackgroundEvent {
  enrichment: Enrichment;
}

export type DoneEvent = AnswerResult;

export interface ErrorEvent {
  route: "service_error" | "quota_exceeded" | string;
  error_code: string;
  message: string;
  /** Only on the event postStream synthesises for a non-2xx response. */
  status?: number;
}

export type AnswerStreamEvent =
  | { event: "status"; data: StatusEvent }
  | { event: "progress"; data: ProgressEvent }
  | { event: "answer"; data: AnswerEvent }
  | { event: "background"; data: BackgroundEvent }
  | { event: "done"; data: DoneEvent }
  | { event: "error"; data: ErrorEvent };

const ANSWER_EVENTS: ReadonlySet<string> = new Set(["status", "progress", "answer", "background", "done", "error"]);

/** Narrow a raw frame to the answer event union; frames with unknown names
 *  or non-object payloads are dropped (a future server may add kinds). */
export function toAnswerEvent(raw: StreamEvent): AnswerStreamEvent | null {
  if (!ANSWER_EVENTS.has(raw.event) || typeof raw.data !== "object" || raw.data === null) return null;
  return { event: raw.event, data: raw.data } as AnswerStreamEvent;
}

export interface StreamCallOptions {
  apiKey?: string | null;
  signal?: AbortSignal;
}

/** The visitor key rides on the request only when one is set. It is never
 *  persisted, echoed or logged on this side. */
export function keyHeaders(apiKey?: string | null): Record<string, string> {
  return apiKey ? { "X-OpenAI-Key": apiKey } : {};
}

/** Ask a question and yield the typed answer events as they arrive. Cookies
 *  ride along because fetch defaults to same-origin credentials. */
export async function* askStream(request: AnswerRequest, options: StreamCallOptions = {}): AsyncGenerator<AnswerStreamEvent> {
  const stream = postStream(paths.answers, request, { signal: options.signal, headers: keyHeaders(options.apiKey) });
  for await (const raw of stream) {
    const event = toAnswerEvent(raw);
    if (event) yield event;
  }
}

export interface RatingBody {
  value: 1 | -1;
  reason?: string;
  comment?: string;
}

export interface SavedOut {
  saved: boolean;
}

export const rateAnswer = (queryId: number, body: RatingBody): Promise<SavedOut> => postJson<SavedOut>(paths.rating(queryId), body);

export const rateBackground = (queryId: number, value: 1 | -1): Promise<SavedOut> =>
  postJson<SavedOut>(paths.backgroundRating(queryId), { value });

export interface KeyValidation {
  ok: boolean;
  masked: string;
  message: string;
}

export const validateKey = (key: string): Promise<KeyValidation> => postJson<KeyValidation>(paths.validateKey, { key });

export const recordConsoleView = (ticker: string): Promise<{ recorded: boolean }> =>
  postJson<{ recorded: boolean }>(paths.consoleView, { ticker });

// ---- Ingest stream (contract section 6) ----

export interface IngestStatusEvent {
  label: string;
  detail: string;
}

export interface IngestAttempt {
  accession: string;
  state: string;
  chunks: number;
  error: { error_type: string; transient: boolean } | null;
}

export interface IngestDoneEvent {
  ticker: string;
  filings_registered: number;
  filings_ingested: number;
  failed: number;
  chunks: number;
  fact_rows: number;
  readiness: Record<string, unknown>;
  attempts: IngestAttempt[];
  label: string;
  embedding_budget?: Record<string, unknown> | null;
  stopped_reason?: string | null;
  remaining_filings?: number;
  since_date?: string | null;
  scoped_filings?: number;
  indexed_filings?: number;
  scope_gaps?: number;
  protected_filings?: number;
}

export interface IngestErrorEvent {
  error_code: string;
  message: string;
  status?: number;
}

export type IngestStreamEvent =
  | { event: "status"; data: IngestStatusEvent }
  | { event: "done"; data: IngestDoneEvent }
  | { event: "error"; data: IngestErrorEvent };

const INGEST_EVENTS: ReadonlySet<string> = new Set(["status", "done", "error"]);

export function toIngestEvent(raw: StreamEvent): IngestStreamEvent | null {
  if (!INGEST_EVENTS.has(raw.event)) return null;
  if (!raw.data || typeof raw.data !== "object" || Array.isArray(raw.data)) throw new Error("Invalid ingestion status");
  const data = raw.data as Record<string, unknown>;
  const text = (value: unknown) => typeof value === "string" && value.length <= 20_000;
  const count = (value: unknown) => typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
  if (raw.event === "status" && (!text(data.label) || !text(data.detail)) ||
      raw.event === "error" && (!text(data.error_code) || !text(data.message)) ||
      raw.event === "done" && (!text(data.ticker) || !text(data.label) ||
        ![data.filings_registered, data.filings_ingested, data.failed, data.chunks, data.fact_rows].every(count) ||
        !Array.isArray(data.attempts) || data.attempts.some((entry) => !entry || typeof entry !== "object" ||
          !text(entry.accession) || !text(entry.state) || !count(entry.chunks) ||
          !(entry.error === null || entry.error && text(entry.error.error_type) && typeof entry.error.transient === "boolean")) ||
        data.remaining_filings !== undefined && !count(data.remaining_filings) ||
        [data.scoped_filings, data.indexed_filings, data.scope_gaps, data.protected_filings].some((value) => value !== undefined && !count(value)) ||
        data.stopped_reason !== undefined && data.stopped_reason !== null && !text(data.stopped_reason) ||
        data.since_date !== undefined && data.since_date !== null && !text(data.since_date))) throw new Error("Invalid ingestion status");
  return { event: raw.event, data: raw.data } as IngestStreamEvent;
}

/** The reviewed policy is the only request-body field; the visitor key is
 * sent exclusively as a header and this transport never reconnects/retries. */
export async function* ingestStream(ticker: string, options: StreamCallOptions & { policyId: string }): AsyncGenerator<IngestStreamEvent> {
  const stream = postStream(paths.ingest(ticker), { policy_id: options.policyId }, { signal: options.signal, headers: keyHeaders(options.apiKey) });
  for await (const raw of stream) {
    const event = toIngestEvent(raw);
    if (event) yield event;
  }
}
