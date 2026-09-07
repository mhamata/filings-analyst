// The web card as data, mirroring fa/present/webcard.py: a provisional card
// arrives as raw enrichment text while the background search streams and an
// older server may send no presentation at all, so the parsing lives here
// too. The presentation's units win whenever they are present.
import type { Enrichment, EnrichmentSource, WebFollowups, WebSourceRow, WebThumbs, WebUnit } from "../../api/answers";
import { NUMBER_PATTERN } from "../chat/tokenize";

const BULLET_RE = /^(?:[-*•]|\d+[.)])\s+/;
const DATE_RE = /^((?:19|20)\d{2}(?:-\d{2}(?:-\d{2})?)?)\s*[·|:\-]\s*/;
const LABEL_RE = /^([^:]{2,60}?):\s+([\s\S]+)$/;
const MARKER_RE = /\[W(\d+)\]/g;
const WHO_RE = /^(?:who|what)\s+(?:is|are|was)\b/i;
const INLINE_RE = new RegExp(`\\[W(\\d+)\\]|(${NUMBER_PATTERN})`, "g");

/** Most authoritative first: a bullet wears the best tier among its sources. */
export const TIER_ORDER: readonly string[] = ["official", "press", "community", "web"];
export const TIER_LABELS: Record<string, string> = { official: "Official", press: "Press", community: "Community", web: "Web" };
export const WEB_LABEL = "Background from the web · not from filings";
export const STILL_SEARCHING = " · still searching";
export const FOLLOWUPS_LABEL = "People also ask";
export const BEYOND_LABEL = "Beyond the filings";
export const EMPTY_BUDGET_NOTE = "Web background is paused for operator-funded answers under the daily spend cap. Add your own key to include it.";
export const EMPTY_NONE_NOTE = "Web background: no credible web sources were found for this answer.";
export const WEB_SOURCE_FALLBACK = "Web source";
export const THUMBS: WebThumbs = {
  prompt: "Was this background useful?",
  thanks: "Thanks for the feedback.",
  up_help: "This background was useful",
  down_help: "This background was not useful",
};
export const MAX_FILINGS_FOLLOWUPS = 4;
export const MAX_WEB_FOLLOWUPS = 3;

export interface ParsedUnit extends WebUnit {
  who: boolean;
}

/** A badge class only for the tiers the stylesheet knows; anything else
 *  reads as plain web. */
export function tierClass(tier: string): string {
  return TIER_ORDER.includes(tier) ? tier : "web";
}

function tierRank(tier: string): number {
  const rank = TIER_ORDER.indexOf(tier);
  return rank === -1 ? TIER_ORDER.length : rank;
}

export function bestTier(markers: number[], tierByMarker: Map<number, string>): string {
  const tiers = markers.map((n) => tierByMarker.get(n) ?? "web").map(tierClass);
  if (!tiers.length) return "web";
  return tiers.reduce((best, tier) => (tierRank(tier) < tierRank(best) ? tier : best));
}

function tierByMarker(sources: EnrichmentSource[]): Map<number, string> {
  const tiers = new Map<number, string>();
  for (const source of sources) {
    const n = Number(source.n);
    if (n) tiers.set(n, source.tier || "web");
  }
  return tiers;
}

/** Every non-blank line of the card text, in order, as a unit; `body` keeps
 *  its [Wn] markers so they can become chips. `who` marks the who-is or
 *  what-is bullet the card lifts above the list. */
export function parseUnits(enrichment: Pick<Enrichment, "text" | "sources">): ParsedUnit[] {
  const tiers = tierByMarker(enrichment.sources ?? []);
  const units: ParsedUnit[] = [];
  for (const raw of (enrichment.text ?? "").split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    let unit = line.replace(BULLET_RE, "");
    const markers = [...unit.matchAll(MARKER_RE)].map((match) => Number(match[1]));
    const tier = bestTier(markers, tiers);
    let date: string | null = null;
    const dateMatch = DATE_RE.exec(unit);
    if (dateMatch) {
      date = dateMatch[1];
      unit = unit.slice(dateMatch[0].length);
    }
    let label: string | null = null;
    let body = unit;
    const labelMatch = LABEL_RE.exec(unit);
    if (labelMatch && !/\[W\d+\]/.test(labelMatch[1])) {
      label = labelMatch[1];
      body = labelMatch[2];
    }
    units.push({ date, label, body, markers, tier, who: Boolean(label) && WHO_RE.test(label ?? "") });
  }
  return units;
}

/** The one lifted who-is line (the first, if any) and the remaining units;
 *  later who-is bullets stay in the list. */
export function splitUnits(enrichment: Pick<Enrichment, "text" | "sources">): { who: ParsedUnit | null; units: ParsedUnit[] } {
  let who: ParsedUnit | null = null;
  const units: ParsedUnit[] = [];
  for (const unit of parseUnits(enrichment)) {
    if (unit.who && who === null) who = unit;
    else units.push(unit);
  }
  return { who, units };
}

/** The tiers the legend shows: the card's ranked list, else the tiers of its
 *  sources in alphabetical order. */
export function legendTiers(enrichment: Pick<Enrichment, "tiers" | "sources">): string[] {
  if (enrichment.tiers?.length) return enrichment.tiers.map(String);
  return [...new Set((enrichment.sources ?? []).map((source) => source.tier || "web"))].sort();
}

/** The source links the way the presentation sends them. A URL the API did
 *  not vouch for is null and renders as plain text. */
export function sourceRows(enrichment: Pick<Enrichment, "sources">): WebSourceRow[] {
  return (enrichment.sources ?? []).map((source) => {
    const marker = `W${source.n ?? "?"}`;
    return {
      n: source.n,
      label: `[${marker}] ${source.domain || WEB_SOURCE_FALLBACK}`,
      url: source.url ?? null,
      tier: source.tier || "web",
      aria: `Open web source ${marker} in a new tab`,
    };
  });
}

export function webSearchUrl(question: string): string {
  return `https://www.google.com/search?q=${encodeURIComponent(question).replace(/%20/g, "+")}`;
}

/** Filings questions the app can answer (at most four) and web questions
 *  that open a search (at most three). */
export function followupsOf(enrichment: Pick<Enrichment, "followups">): WebFollowups {
  const followups = (enrichment.followups ?? []).filter((followup) => followup && followup.text);
  const filings = followups.filter((followup) => followup.kind === "filings").map((followup) => followup.text).slice(0, MAX_FILINGS_FOLLOWUPS);
  const web = followups.filter((followup) => followup.kind !== "filings").map((followup) => followup.text).slice(0, MAX_WEB_FOLLOWUPS);
  return {
    filings,
    web: web.map((question) => ({ text: question, url: webSearchUrl(question), aria: `Search the web for: ${question}` })),
  };
}

/** The note shown instead of a card when the search produced nothing. */
export function emptyNote(enrichment: Pick<Enrichment, "empty" | "reason"> | null | undefined): string | null {
  if (!enrichment?.empty) return null;
  return enrichment.reason === "operator_budget" ? EMPTY_BUDGET_NOTE : EMPTY_NONE_NOTE;
}

export type WebInline = { kind: "text"; text: string } | { kind: "num"; text: string } | { kind: "web"; n: number };

/** A bullet body as segments: figures to highlight, [Wn] markers to chip,
 *  the rest as text. Only web markers become chips here; a stray [1] in web
 *  prose is not a filing citation. */
export function webInlines(body: string): WebInline[] {
  const out: WebInline[] = [];
  let last = 0;
  for (const match of body.matchAll(INLINE_RE)) {
    const index = match.index ?? 0;
    if (index > last) out.push({ kind: "text", text: body.slice(last, index) });
    if (match[1] !== undefined) out.push({ kind: "web", n: Number(match[1]) });
    else out.push({ kind: "num", text: match[0] });
    last = index + match[0].length;
  }
  if (last < body.length) out.push({ kind: "text", text: body.slice(last) });
  return out;
}
