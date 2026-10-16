// Pure rules behind the AI dock: which issuer it asks about, which messages
// form that issuer's thread, the suggested questions and placeholder for the
// focused window, and the rows of the coverage block. No React and no store
// access, so each rule is tested directly.
import { GROUNDED_ROUTES, type AnswerResult, type Presentation, type WebTiers } from "../../api/answers";
import { isAssistant, type AssistantMessage, type ChatMessage, type UserMessage } from "../../state/chat";
import { FUNCTIONS, type FnCode, type GroupId } from "../catalog";
import { effectiveIssuer, type TermWindow } from "../layout";
import type { AskTarget, QuestionStamp } from "./dockStore";

/** The issuer a window's questions are about: its own, or for a global list
 *  (QM, CAL, ECO) the issuer of the group its rows load into. */
export function windowIssuer(win: TermWindow, groups: Readonly<Record<GroupId, string>>): string {
  return FUNCTIONS[win.fn].global ? groups[win.link] : effectiveIssuer(win, groups);
}

export function windowTarget(win: TermWindow, groups: Readonly<Record<GroupId, string>>): AskTarget {
  return { uid: win.uid, fn: win.fn, issuer: windowIssuer(win, groups) };
}

export interface DockContext {
  issuer: string;
  /** The group dot on the issuer chip; "none" when pinned or locked. */
  dot: GroupId | "none";
  /** The focused window's function code, if a window is focused. */
  fn: FnCode | null;
  uid: string | null;
  locked: boolean;
}

/** Follows the focused window's issuer, or stays on the locked one. With no
 *  window focused, the red group's issuer stands in. */
export function dockContext(
  dock: { follow: boolean; locked: string | null },
  win: TermWindow | null,
  groups: Readonly<Record<GroupId, string>>,
): DockContext {
  const fn = win?.fn ?? null;
  const uid = win?.uid ?? null;
  if (!dock.follow && dock.locked) return { issuer: dock.locked, dot: "none", fn, uid, locked: true };
  if (!win) return { issuer: groups.red, dot: "red", fn, uid, locked: false };
  const pinned = Boolean(win.pin) && !FUNCTIONS[win.fn].global;
  return { issuer: windowIssuer(win, groups), dot: pinned ? "none" : win.link, fn, uid, locked: false };
}

export interface Turn {
  question: UserMessage | null;
  answer: AssistantMessage;
}

/** One issuer's thread: each assistant message whose request carried that
 *  context ticker, with the question that preceded it. */
export function threadFor(messages: readonly ChatMessage[], issuer: string): Turn[] {
  const symbol = issuer.toUpperCase();
  const turns: Turn[] = [];
  messages.forEach((message, index) => {
    if (!isAssistant(message) || message.ticker.toUpperCase() !== symbol) return;
    const previous = messages[index - 1];
    turns.push({ question: previous && !isAssistant(previous) ? previous : null, answer: message });
  });
  return turns;
}

/** Issuers with at least one turn, in first-asked order. */
export function threadIssuers(messages: readonly ChatMessage[]): string[] {
  return [...new Set(messages.filter(isAssistant).map((message) => message.ticker.toUpperCase()))];
}

// Questions the filings can answer, by window. They describe disclosures and
// reported figures; none asks for a recommendation or a forecast.
const WINDOW_PROMPTS: Readonly<Record<FnCode, readonly string[]>> = {
  DES: ["What does {T} do and how does it make money?", "What did {T} report for revenue and net income last quarter?"],
  PROF: ["Describe {T}'s reportable segments", "Which competitors does {T} name in its 10-K?"],
  VAL: ["What were {T}'s latest revenue, net income and diluted shares?", "How has {T}'s diluted EPS changed over the last year?"],
  KPI: ["Which operating metrics does {T} report each quarter?", "How did {T}'s gross margin change last quarter?"],
  OWN: ["What does {T} disclose about share repurchases?", "How has {T}'s share count changed over the last year?"],
  G: ["What did {T}'s latest filings say about its results?", "Which events did {T} disclose in its recent 8-Ks?"],
  FA: ["Explain the largest change in {T}'s latest quarter", "Is {T}'s operating cash flow keeping up with net income?"],
  ERN: ["How did {T}'s reported EPS trend over the last four quarters?", "What drove {T}'s latest quarterly results?"],
  EE: ["What outlook has {T} given in its filings?", "What did {T} say about next quarter in its latest release?"],
  GUID: ["What outlook did {T} give in its latest earnings release?", "Has {T} changed its outlook this year?"],
  EVT: ["What did {T} report in its latest earnings release?", "What changed in {T}'s latest 10-Q?"],
  TR: ["What did {T}'s latest earnings release say about results?", "What did management highlight in {T}'s latest release?"],
  CF: ["What changed in {T}'s latest 10-Q?", "Summarize the main risk factors in {T}'s latest 10-K"],
  N: ["What did {T} disclose in its most recent 8-K?", "Summarize {T}'s filings from the last 90 days"],
  QM: ["Summarize {T}'s latest quarter", "What did {T} disclose in its most recent 8-K?"],
  CAL: ["What did {T} report in its latest earnings release?", "When did {T} last file a 10-Q, and what changed?"],
  ECO: ["How does {T} describe its interest-rate exposure?", "What does {T} say about inflation in its latest 10-K?"],
  NOTE: ["What are the main risks {T} discloses?", "What did {T} say about liquidity in its latest 10-Q?"],
  ALRT: ["What did {T} disclose in its most recent 8-K?", "Which figures did {T} restate in a later filing?"],
  TEAM: ["What changed in {T}'s latest 10-Q?", "Summarize the main risk factors in {T}'s latest 10-K"],
  GC: ["How does {T} describe its interest-rate exposure?", "What does {T} say about its debt maturities and refinancing?"],
  ECST: ["What does {T} say about inflation in its latest 10-K?", "How does {T} describe labor costs and hiring?"],
  FXC: ["How does {T} describe its foreign-currency exposure?", "How much of {T}'s revenue comes from outside the U.S.?"],
  NRG: ["How does {T} describe its exposure to energy prices?", "What does {T} say about fuel or input costs?"],
  COT: ["Does {T} disclose commodity or derivative hedges?", "How does {T} describe its use of derivatives?"],
  WMAC: ["Which countries does {T} name as material markets?", "How does {T} describe its international risks?"],
};
const DEFAULT_PROMPTS: readonly string[] = ["Summarize {T}'s latest quarter", "What are the main risks {T} discloses?"];
export const PROMPT_LIMIT = 4;

const fill = (template: string, issuer: string) => template.replaceAll("{T}", issuer);

/** The focused window's questions first, then the company's own examples. */
export function promptsFor(fn: FnCode | null, issuer: string, examples: readonly string[] = []): string[] {
  const own = (fn ? WINDOW_PROMPTS[fn] : DEFAULT_PROMPTS).map((template) => fill(template, issuer));
  return [...new Set([...own, ...examples])].slice(0, PROMPT_LIMIT);
}

/** "Ask about AAPL", or, after a window's AI button, the window and an example. */
export function placeholderFor(issuer: string, target: AskTarget | null, focusedUid: string | null): string {
  if (target && target.uid === focusedUid) {
    const example = fill(WINDOW_PROMPTS[target.fn][0], target.issuer);
    return `Ask about ${target.fn} · ${target.issuer} — e.g. “${example}”`;
  }
  return `Ask about ${issuer} — Enter sends, Shift+Enter adds a line`;
}

/** The same three choices the classic settings drawer offers. */
export const WEB_TIER_LABELS: Readonly<Record<WebTiers, string>> = {
  all: "Everything, including forums",
  press: "Official and press",
  official: "Official only",
};

/** Routes that decline rather than answer; they render as such, not as answers. */
export const REFUSAL_ROUTES: ReadonlySet<string> = new Set(["refusal", "out_of_scope", "quota_exceeded"]);
/** Routes where the service, not the question, failed. */
export const FAILURE_ROUTES: ReadonlySet<string> = new Set(["service_error", "service_busy", "setup_required", "invalid_request"]);

export type CoverageTone = "ok" | "no" | "warn" | "info";
export interface CoverageRow {
  tone: CoverageTone;
  label: string;
  text: string;
  items?: { sentence: string; reason: string }[];
  chip?: string | null;
}

export interface CoverageInput {
  result: AnswerResult;
  presentation: Presentation;
  ticker: string;
  pending: boolean;
  enrich: boolean;
  stamp?: QuestionStamp | null;
}

/** What a grounded answer covered and from where: answered, withheld or not
 *  found, the sources and the exact source scope. Null for routes that do
 *  not answer from the filings. The sentences are the presentation's. */
export function coverageRows({ result, presentation, ticker, pending, enrich, stamp }: CoverageInput): CoverageRow[] | null {
  if (!GROUNDED_ROUTES.has(result.route)) return null;
  const rows: CoverageRow[] = [];
  const gap = result.evidence_unavailable || result.outside_corpus_transcript || result.verification_failed;
  if (!gap) {
    rows.push({
      tone: "ok",
      label: "Answered",
      text: presentation.withheld_summary
        ? "The sentences shown, each verified against its cited passage"
        : presentation.withheld_none || "Every sentence shown was verified against its cited passage.",
    });
  } else {
    rows.push({ tone: "no", label: result.verification_failed && !result.evidence_unavailable ? "Not verified" : "Not found", text: presentation.trust_line });
  }
  if (presentation.withheld_summary) {
    const items = presentation.withheld_items.length
      ? presentation.withheld_items
      : (result.omitted_details ?? []).map((detail) => ({ sentence: detail.sentence, reason: detail.reasons.join("; ") }));
    rows.push({ tone: "warn", label: "Withheld", text: presentation.withheld_summary, items });
  }
  const citations = presentation.citations.length;
  rows.push({ tone: "info", label: "Sources", text: citations ? presentation.sources_count : "No sources cited", chip: presentation.tier_chip });
  const scope = result.filing_scope;
  rows.push({
    tone: "info",
    label: "Scope",
    text: scope
      ? `Exact filings · ${scope.ticker} · ${scope.accessions.join(" · ")}. ${scope.message}`
      : `Company corpus · ${(stamp?.issuer ?? ticker).toUpperCase()} · all indexed filings`,
  });
  const webOn = !scope && enrich && !result.is_synthetic;
  const tier = stamp ? WEB_TIER_LABELS[stamp.webTiers] : null;
  rows.push({
    tone: "info",
    label: "Web",
    text: scope ? "Off for exact-filing questions"
      : result.is_synthetic ? "Not searched for demo answers"
        : !webOn ? "Background off · filings only"
          : `Background ${pending ? "searching" : "on"}${tier ? ` · ${tier}` : ""} · never filing evidence`,
  });
  return rows;
}

/** "Company corpus" or "2 filings"; the scope chip's short form. */
export function scopeSummary(accessions: readonly string[]): string {
  if (!accessions.length) return "Company corpus";
  return accessions.length === 1 ? "1 exact filing" : `${accessions.length} exact filings`;
}

/** 24-hour local time of a stamp, for the question bubble. */
export function stampTime(at: number): string {
  const date = new Date(at);
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}
