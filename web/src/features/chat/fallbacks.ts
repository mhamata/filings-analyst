// Copy the client must be able to show without a server-built presentation.
// Every string is an existing Streamlit string quoted verbatim. They are used
// for cards built on this side (a stream that failed, a quota refusal) and as
// a last resort when a partial result arrives without its presentation block;
// a live answer always carries the words the API composed.
import type {
  AnswerResult,
  AnswerRoute,
  Citation,
  ErrorEvent,
  NextAction,
  Presentation,
  PresentationAction,
  PresentationCitation,
  PresentationRating,
  Tone,
} from "../../api/answers";

export const KEY_REQUIRED_NOTICE = "Add an OpenAI API key to ask live questions. It stays in session memory only.";
export const UNEXPECTED_ERROR_MESSAGE = "The answer service encountered an unexpected problem. Please retry.";
export const INGEST_FAILED_MESSAGE = "Ingestion failed. Retry later or contact the operator.";
export const EXCERPT_UNAVAILABLE = "Excerpt unavailable.";
/** OpenAI rejected the key (contract section 2). With `service_error` the
 *  server's key failed and only the operator can fix it; with
 *  `setup_required` the visitor's key failed and they can fix it and retry. */
export const PROVIDER_AUTH_CODE = "provider_auth";

export const limitReachedMessage = (limit: number): string =>
  `Session limit reached (${limit} questions). Start a new browser session later or contact the operator for access.`;

/** Routes the session counter gives back, mirroring ui/chat_state.REFUNDABLE_ROUTES. */
export const REFUNDABLE_ROUTES: ReadonlySet<string> = new Set(["out_of_scope", "service_busy", "service_error", "setup_required", "invalid_request", "refusal"]);

const TRUST_BY_ROUTE: Record<string, string> = {
  refusal: "Declined: this would be investment advice",
  out_of_scope: "Outside the indexed companies",
  service_error: "The answer service was unavailable",
  setup_required: "Setup needed before asking",
  invalid_request: "The question could not be accepted",
  service_busy: "The service is busy; try again shortly",
  quota_exceeded: "Question limit reached for this session",
};

const BADGE_BY_ROUTE: Record<string, { label: string; tone: Tone }> = {
  numeric: { label: "NUMERIC · XBRL FACTS", tone: "numeric" },
  narrative: { label: "NARRATIVE · RETRIEVAL", tone: "narrative" },
  comparison: { label: "COMPARISON · FRAMES", tone: "comparison" },
  analysis: { label: "STATEMENT ANALYSIS", tone: "analysis" },
  recent: { label: "LATEST FILING", tone: "recent" },
  refusal: { label: "DECLINED · NOT ADVICE", tone: "refusal" },
  out_of_scope: { label: "OUT OF SCOPE", tone: "out_of_scope" },
  service_error: { label: "SERVICE UNAVAILABLE", tone: "refusal" },
  setup_required: { label: "SETUP REQUIRED", tone: "refusal" },
  invalid_request: { label: "REQUEST NOT ACCEPTED", tone: "refusal" },
  service_busy: { label: "SERVICE BUSY", tone: "refusal" },
  quota_exceeded: { label: "QUESTION LIMIT REACHED", tone: "refusal" },
};

export const FALLBACK_RATING: PresentationRating = {
  helpful: "Helpful",
  not_helpful: "Not helpful",
  thanks: "Thanks for the feedback.",
  error: "Feedback could not be saved. Please retry.",
  reasons: [
    { code: "incorrect", label: "Incorrect answer" },
    { code: "missing_or_wrong_source", label: "Missing or wrong source" },
    { code: "incomplete", label: "Incomplete answer" },
    { code: "unclear", label: "Hard to understand" },
    { code: "outdated", label: "Outdated information" },
    { code: "other", label: "Something else" },
  ],
  reason_label: "What went wrong?",
  reason_placeholder: "Choose a reason",
  comment_label: "Anything else? (optional)",
  comment_placeholder: "Tell us what would have made the answer more useful.",
  submit: "Send feedback",
  reason_required: "Choose a reason before sending feedback.",
  comment_max: 1000,
};

const plural = (count: number, noun: string): string => `${count} ${noun}${count === 1 ? "" : "s"}`;

/** The button text for a next action when the server sent none. */
export function actionLabel(action: NextAction): string | null {
  const ticker = (action.ticker ?? "").toUpperCase();
  switch (action.kind) {
    case "retry":
      return "Retry this question";
    case "switch_ticker":
      return ticker ? `Switch to ${ticker} and ask again` : null;
    case "ingest":
      return ticker ? `Ingest ${ticker} now` : null;
    case "ask_instead":
      return action.question ?? null;
    default:
      return null;
  }
}

function actionCaption(action: NextAction): string | null {
  if (action.kind !== "pending_filing" || !action.accession) return null;
  return `The newest requested filing (${action.accession}) is ${action.status || "pending"} in the index and becomes answerable when ingestion finishes.`;
}

export function fallbackActions(actions: NextAction[]): PresentationAction[] {
  return actions.map((action) => ({ ...action, label: actionLabel(action), caption: actionCaption(action) }));
}

function citationKind(n: string): PresentationCitation["kind"] {
  const first = n[0]?.toUpperCase();
  return first === "F" ? "fact" : first === "D" ? "derived" : "passage";
}

function fallbackCitation(citation: Citation): PresentationCitation {
  const n = String(citation.n ?? "?");
  const company = citation.company || "Company unavailable";
  const ticker = citation.ticker || "Ticker unavailable";
  const form = citation.form || "Form unavailable";
  // Source dates take precedence over short fiscal labels. Derived trailing
  // values retain the complete window supplied with their formula inputs.
  const period = citation.period_end || citation.period_label || citation.period || "";
  const start = citation.evidence_span?.start_date;
  const periodText = typeof start === "string" && start && citation.period_end ? `period ${start} to ${citation.period_end}` : period ? `period ended ${period}` : "";
  const meta = [form, periodText, citation.section || ""].filter(Boolean).join(" · ");
  return {
    n,
    kind: citationKind(n),
    company,
    ticker,
    form,
    filed: citation.filed_date || "",
    period,
    section: citation.section || "",
    accession: citation.accession || "",
    heading: `${company} (${ticker}) · ${form}`,
    same_as: null,
    meta,
    details: null,
    fact_line: null,
    show_passage: false,
    url: citation.url ?? null,
    is_deep_link: false,
    link_label: citation.url ? "Open filing" : null,
  };
}

/** Structure-only presentation: the card renders, the words stay minimal. */
export function fallbackPresentation(result: Pick<AnswerResult, "route" | "tickers" | "citations" | "next_actions" | "tier" | "is_synthetic">): Presentation {
  const badge = BADGE_BY_ROUTE[result.route] ?? BADGE_BY_ROUTE.narrative;
  const tickers = [...new Set((result.tickers ?? []).map((t) => String(t).trim().toUpperCase()).filter(Boolean))].slice(0, 4);
  const citations = (result.citations ?? []).map(fallbackCitation);
  const filings = new Set(result.citations?.map((c) => c.accession || String(c.n))).size;
  return {
    trust_line: TRUST_BY_ROUTE[result.route] ?? "",
    badge,
    route_tone: badge.tone,
    tier_chip: result.tier === 2 && !result.is_synthetic ? "press release · pre-XBRL" : null,
    ticker_chips: tickers,
    withheld_summary: null,
    withheld_items: [],
    withheld_note_intro: "",
    withheld_none: "",
    sources_title: result.is_synthetic ? "Illustrative demo fixtures" : "Sources",
    sources_count: `${plural(citations.length, "passage")} from ${plural(filings, "filing")}`,
    sources_hide_facts: false,
    citations,
    actions: fallbackActions(result.next_actions ?? []),
    actions_note: null,
    web: null,
    rating: FALLBACK_RATING,
    report: null,
  };
}

export function presentationOf(result: AnswerResult): Presentation {
  return result.presentation ?? fallbackPresentation(result);
}

/** Whether asking again could change the outcome. A rejected server key
 *  fails every retry until the operator replaces it; a rejected visitor key
 *  is worth retrying once the visitor has fixed it in the key box. */
function offersRetry(route: AnswerRoute, errorCode: string): boolean {
  if (errorCode === PROVIDER_AUTH_CODE) return route === "setup_required";
  return route === "service_error";
}

/** The card for a stream that ended in an error frame: the server's message,
 *  a retry action when asking again could help, no rating. */
export function clientErrorResult(error: ErrorEvent): AnswerResult {
  const route: AnswerRoute = error.route === "quota_exceeded" || error.route === "setup_required" ? error.route : "service_error";
  const base = {
    answer: error.message,
    route,
    tier: null,
    citations: [],
    suggestions: [],
    enrichment: null,
    tickers: [],
    latency_ms: 0,
    can_rate: false,
    verification_failed: false,
    evidence_unavailable: false,
    outside_corpus_transcript: false,
    error_code: error.error_code,
    source_state: "unavailable",
    omitted_sentences: 0,
    omitted_details: [],
    next_actions: offersRetry(route, error.error_code) ? [{ kind: "retry" }] : [],
    report: null,
    query_id: null,
    is_synthetic: false,
  };
  return { ...base, presentation: fallbackPresentation(base) };
}
