import type { components } from "../../api/types";

export type ChangesOut = components["schemas"]["ChangesOut"];
export type ChangeRow = components["schemas"]["ChangeRow"];
export type ChangeHeading = components["schemas"]["ChangeHeading"];
export type ChangeStatus = ChangeRow["status"];
export type ChangeForm = ChangesOut["form"];
export type ChangeItem = ChangesOut["item"];
type ComparedFiling = NonNullable<ChangesOut["latest"]>;

export const changeLabels: Record<ChangeStatus, string> = {
  added: "Added wording", removed: "Removed wording", reworded: "Reworded", unchanged: "Similar / unchanged",
};

/** The three comparisons the changes route serves (api/services/changes.py
 *  SCOPES). Copy here describes what is compared; the server's `method` and
 *  `message` remain the authoritative account of each result. */
export type ChangeScopeId = "10-K-1A" | "10-K-7" | "10-Q-1A";

export interface ChangeScope {
  id: ChangeScopeId;
  form: ChangeForm;
  item: ChangeItem;
  /** Selector option text. */
  label: string;
  /** The compared section, for short status text: "Item 1A", "Item 7 (MD&A)". */
  section: string;
  /** One-line description of the compared filings, shown under the title. */
  header: string;
  /** Adjective form of what is compared: "heading" or "sentence-candidate". */
  unit: string;
  /** Plural noun: "headings" or "sentence candidates". */
  units: string;
  /** "heading candidates" or "sentence candidates". */
  candidates: string;
  /** The subject named in summary questions. */
  subject: string;
  /** What the counts do not measure. */
  countsCaveat: string;
  /** Terminal scope note: what is and is not compared. */
  note: string;
}

export const CHANGE_SCOPES: Record<ChangeScopeId, ChangeScope> = {
  "10-K-1A": {
    id: "10-K-1A", form: "10-K", item: "1A", label: "10-K risk factors (Item 1A)", section: "Item 1A",
    header: "Risk factors · Item 1A · Two latest indexed 10-K fiscal periods",
    unit: "heading", units: "headings", candidates: "heading candidates", subject: "risk factors",
    countsCaveat: "These counts describe wording matches, not the number of business risks.",
    note: "Scope: risk-factor headings in Item 1A of the two latest indexed 10-K filings. Heading-level comparison only; the full risk-factor text is not compared.",
  },
  "10-K-7": {
    id: "10-K-7", form: "10-K", item: "7", label: "10-K MD&A (Item 7)", section: "Item 7 (MD&A)",
    header: "MD&A · Item 7 · Two latest indexed 10-K fiscal periods",
    unit: "sentence-candidate", units: "sentence candidates", candidates: "sentence candidates", subject: "MD&A (Item 7)",
    countsCaveat: "These counts describe wording matches, not trends or the number of topics discussed.",
    note: "Scope: single-sentence candidates (short headings and one-sentence explanations) in Item 7 (MD&A) of the two latest indexed 10-K filings. Sentence-level comparison only; the full MD&A text and its figures are not compared.",
  },
  "10-Q-1A": {
    id: "10-Q-1A", form: "10-Q", item: "1A", label: "10-Q risk factors (Part II Item 1A)", section: "10-Q Part II Item 1A",
    header: "Risk factors · 10-Q Part II Item 1A · Latest indexed 10-Q against the previous risk-factor disclosure",
    unit: "heading", units: "headings", candidates: "heading candidates", subject: "risk factors",
    countsCaveat: "These counts describe wording matches, not the number of business risks.",
    note: "Scope: risk-factor headings in Part II Item 1A of the latest indexed 10-Q, against the most recent earlier 10-Q or 10-K whose risk factors list headings. Heading-level comparison only; a 10-Q may list only changes, so a heading it does not repeat was not necessarily removed.",
  },
};

export const DEFAULT_CHANGE_SCOPE: ChangeScopeId = "10-K-1A";
export const CHANGE_SCOPE_IDS = Object.keys(CHANGE_SCOPES) as ChangeScopeId[];

export function isChangeScopeId(value: unknown): value is ChangeScopeId {
  return typeof value === "string" && value in CHANGE_SCOPES;
}

/** The changes route path. The default scope sends no scope parameters, so
 *  today's 10-K Item 1A URL (and the query cache shared with the calendar's
 *  risk context and alerts) is unchanged. */
export function changesPath(ticker: string, accession?: string, scope: ChangeScopeId = DEFAULT_CHANGE_SCOPE): string {
  const { form, item } = CHANGE_SCOPES[scope];
  const parameters = new URLSearchParams();
  if (scope !== DEFAULT_CHANGE_SCOPE) { parameters.set("form", form); parameters.set("item", item); }
  if (accession) parameters.set("accession", accession);
  const query = parameters.toString();
  return `/api/companies/${encodeURIComponent(ticker)}/changes${query ? `?${query}` : ""}`;
}

/** An older server may ignore the scope parameters and answer with 10-K Item 1A;
 *  such a response is withheld instead of being shown under another scope. */
export function matchesScope(data: Pick<ChangesOut, "form" | "item">, scope: ChangeScopeId): boolean {
  const expected = CHANGE_SCOPES[scope];
  return (data.form ?? "10-K") === expected.form && (data.item ?? "1A") === expected.item;
}

/** The reader section that holds a compared filing's passages: Item 7 for MD&A;
 *  for risk factors, Part II Item 1A in a 10-Q and Item 1A in a 10-K (mirrors
 *  the server's per-form section table). */
export function sectionOf(scope: ChangeScopeId, form: string): string {
  if (CHANGE_SCOPES[scope].item === "7") return "7";
  return form === "10-Q" ? "PII-1A" : "1A";
}

export function sectionName(section: string): string {
  return section === "PII-1A" ? "Part II Item 1A" : `Item ${section}`;
}

/** Updates-only shape measured in S5.3 (docs/rust/S5.3-REPORT.md): at most 3
 *  heading candidates in the 10-Q against at least 10 in its base. Form 10-Q
 *  Part II Item 1A asks only for material changes, so such a 10-Q lists updates. */
const UPDATES_ONLY_LATEST_MAX = 3;
const UPDATES_ONLY_PRIOR_MIN = 10;

/** In the 10-Q scope a base heading the 10-Q does not repeat is not evidence
 *  that a risk was removed when the base is a different form (a 10-K) or the
 *  response's own counts show an updates-only 10-Q. */
export function notRepeatedInQuarter(data: Pick<ChangesOut, "form" | "counts"> & { latest: ComparedFiling | null; prior: ComparedFiling | null }): boolean {
  if (data.form !== "10-Q" || !data.latest || !data.prior) return false;
  if (data.prior.form !== data.latest.form) return true;
  const counts = data.counts;
  return Boolean(counts && counts.latest_headings <= UPDATES_ONLY_LATEST_MAX && counts.prior_headings >= UPDATES_ONLY_PRIOR_MIN);
}

export const NOT_REPEATED_LABEL = "Not repeated in this 10-Q";

/** Row labels for one response: "Removed wording" becomes "Not repeated in this
 *  10-Q" when the 10-Q may list only changes to its base's risk factors. */
export function rowLabels(data: Parameters<typeof notRepeatedInQuarter>[0]): Record<ChangeStatus, string> {
  return notRepeatedInQuarter(data) ? { ...changeLabels, removed: NOT_REPEATED_LABEL } : changeLabels;
}

/** Explains the relabelled rows; null when rows keep their usual labels. */
export function notRepeatedNote(data: Parameters<typeof notRepeatedInQuarter>[0]): string | null {
  if (!notRepeatedInQuarter(data) || !data.prior) return null;
  return `Headings in the prior ${data.prior.form} that this 10-Q does not repeat are labelled “${NOT_REPEATED_LABEL}”: a 10-Q may list only changes to previously disclosed risk factors, so their absence does not show that a risk was removed.`;
}

/** Scopes an open filing can be compared in from the reader: a 10-K's risk
 *  factors or MD&A; a 10-Q's Part II risk factors. Other forms have none. */
export function readerScopes(form: string): readonly ChangeScopeId[] {
  if (form === "10-K") return ["10-K-1A", "10-K-7"];
  if (form === "10-Q") return ["10-Q-1A"];
  return [];
}

/** The reader sections a comparison is offered from. */
export function comparableSection(form: string, section: string): boolean {
  if (form === "10-K") return section === "1A" || section === "7";
  return form === "10-Q" && section === "PII-1A";
}
