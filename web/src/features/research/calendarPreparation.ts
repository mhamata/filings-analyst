import { calendarReleaseFamily, normalizeCalendarEventSnapshot, normalizeReportedPublicationSnapshot,
  type CalendarEventSnapshot, type ReportedPublicationSnapshot } from "./calendarSnapshot";
import { normalizeEconomicSnapshot, type EconomicSnapshot } from "./economicSnapshot";
import { economicSnapshotText } from "./economicSnapshotText";
import type { InvestigationAttachment } from "./investigationModels";

export interface CalendarQuestion {
  id: string;
  text: string;
  expectation: string;
  priorAttachmentIds: string[];
  reviewStatus: "open" | "partly_addressed" | "addressed";
  review: string;
  remaining: string;
  publicationIds: string[];
  evidenceAttachmentIds: string[];
}
export type CalendarPublicationSnapshot = { kind: "earnings"; reported: ReportedPublicationSnapshot }
  | { kind: "economic"; economic: EconomicSnapshot };
export interface CalendarPublication {
  id: string;
  selectedAt: string;
  association: "client_association";
  note: string;
  snapshot: CalendarPublicationSnapshot;
}
export interface CalendarScheduleObservation {
  id: string;
  notedAt: string;
  note: string;
  snapshot: CalendarEventSnapshot;
}
export interface CalendarPreparation {
  id: string;
  event: CalendarEventSnapshot;
  questions: CalendarQuestion[];
  publications: CalendarPublication[];
  scheduleObservations: CalendarScheduleObservation[];
}
export const CALENDAR_PREPARATION_LIMIT = 12;
export const CALENDAR_QUESTION_LIMIT = 40;
export const CALENDAR_PUBLICATION_LIMIT = 32;
export const CALENDAR_OBSERVATION_LIMIT = 24;
export const CALENDAR_RESEARCH_TEXT_LIMIT = 50_000;
const object = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));
const keys = (value: Record<string, unknown>, fields: string[]) => Object.keys(value).every((field) => fields.includes(field));
const id = (value: unknown): value is string => typeof value === "string" && /^[A-Za-z0-9:_-]{1,160}$/.test(value)
  && value !== "prototype" && !Object.prototype.hasOwnProperty.call(Object.prototype, value);
const clock = (value: unknown) => typeof value === "string" && /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.test(value)
  && Number.isFinite(Date.parse(value)) && new Date(`${value.slice(0, 10)}T00:00:00Z`).toISOString().slice(0, 10) === value.slice(0, 10);
const text = (value: unknown): value is string => typeof value === "string" && value.length <= CALENDAR_RESEARCH_TEXT_LIMIT;
const ids = (value: unknown, available: Set<string>) => Array.isArray(value) && value.length <= 64
  && value.every((entry) => id(entry) && available.has(entry)) && new Set(value).size === value.length;
const unique = (items: Array<{ id: string }>) => new Set(items.map((item) => item.id)).size === items.length;
const uuid = (prefix: string) => `${prefix}-${crypto.randomUUID()}`;

/** Preserve the full source tree without evaluating accessors or silently
 * dropping non-JSON metadata. Transfer has its own outer byte/count bounds. */
function plainJson(value: unknown, depth = 0): boolean {
  if (depth > 40) return false;
  if (value === null || typeof value === "string" || typeof value === "boolean") return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (!object(value) && !Array.isArray(value)) return false;
  const descriptors = Object.getOwnPropertyDescriptors(value);
  if (Array.isArray(value)) return value.length <= 10_000 && Reflect.ownKeys(value).length === value.length + 1
    && Array.from({ length: value.length }, (_, index) => descriptors[String(index)]).every((entry) => entry && entry.enumerable && "value" in entry && plainJson(entry.value, depth + 1));
  return [Object.prototype, null].includes(Object.getPrototypeOf(value)) && Reflect.ownKeys(value).every((key) => typeof key === "string"
    && descriptors[key].enumerable && "value" in descriptors[key] && plainJson(descriptors[key].value, depth + 1));
}

function publicationSnapshot(value: unknown): CalendarPublicationSnapshot | null {
  if (!object(value) || !plainJson(value)) return null;
  if (value.kind === "earnings" && keys(value, ["kind", "reported"])) {
    const reported = normalizeReportedPublicationSnapshot(value.reported);
    return reported ? { kind: "earnings", reported } : null;
  }
  if (value.kind === "economic" && keys(value, ["kind", "economic"])) {
    const economic = normalizeEconomicSnapshot(value.economic);
    return economic ? { kind: "economic", economic } : null;
  }
  return null;
}

/** Compatible source identity only permits a client association. Neither
 * date proximity nor an apparent period match verifies that relationship. */
export function calendarPublicationProblem(preparation: CalendarPreparation, snapshot: CalendarPublicationSnapshot): string | null {
  if (preparation.event.kind !== snapshot.kind) return "Choose the publication type that belongs with this calendar preparation.";
  if (preparation.event.kind === "earnings" && snapshot.kind === "earnings") return preparation.event.event.ticker === snapshot.reported.event.ticker
    ? null : "This earnings exhibit belongs to another company.";
  if (preparation.event.kind === "economic" && snapshot.kind === "economic") {
    const family = calendarReleaseFamily(preparation.event);
    if (!family) return "This schedule does not identify a supported publication family. Keep the question open and inspect separate evidence without asserting an event match.";
    if (family !== snapshot.economic.release.family) return "This publication belongs to a different economic release family.";
  }
  return null;
}

export function calendarScheduleProblem(preparation: CalendarPreparation, snapshot: CalendarEventSnapshot): string | null {
  const original = preparation.event;
  if (original.kind !== snapshot.kind) return "The schedule observation is a different event type.";
  if (original.kind === "earnings" && snapshot.kind === "earnings" && original.event.ticker !== snapshot.event.ticker) return "The schedule observation names another company.";
  if (original.kind === "economic" && snapshot.kind === "economic") {
    if (original.event.agency !== snapshot.event.agency || original.event.topic !== snapshot.event.topic) return "The schedule observation has a different publisher or topic.";
    const before = calendarReleaseFamily(original), after = calendarReleaseFamily(snapshot);
    if (before !== after || !before && original.event.title !== snapshot.event.title) return "The schedule observation identifies a different release family.";
  }
  return null;
}

export function createCalendarQuestion(value = ""): CalendarQuestion {
  return { id: uuid("calendar-question"), text: value, expectation: "", priorAttachmentIds: [], reviewStatus: "open", review: "", remaining: "", publicationIds: [], evidenceAttachmentIds: [] };
}
export function createCalendarPreparation(event: CalendarEventSnapshot, question = ""): CalendarPreparation {
  return { id: uuid("calendar-preparation"), event: structuredClone(event), questions: question ? [createCalendarQuestion(question)] : [], publications: [], scheduleObservations: [] };
}
export function associateCalendarPublication(preparation: CalendarPreparation, candidate: CalendarPublicationSnapshot, note: string): CalendarPreparation | null {
  const snapshot = publicationSnapshot(candidate);
  if (!snapshot || calendarPublicationProblem(preparation, snapshot) || !text(note) || !note.trim() || preparation.publications.length >= CALENDAR_PUBLICATION_LIMIT) return null;
  const publication: CalendarPublication = { id: uuid("calendar-publication"), selectedAt: new Date().toISOString(), association: "client_association", note, snapshot };
  return { ...preparation, publications: [...preparation.publications, publication] };
}
export function recordCalendarScheduleObservation(preparation: CalendarPreparation, candidate: CalendarEventSnapshot, note: string): CalendarPreparation | null {
  const snapshot = normalizeCalendarEventSnapshot(candidate);
  if (!snapshot || calendarScheduleProblem(preparation, snapshot) || !text(note) || !note.trim() || preparation.scheduleObservations.length >= CALENDAR_OBSERVATION_LIMIT) return null;
  return { ...preparation, scheduleObservations: [...preparation.scheduleObservations,
    { id: uuid("calendar-observation"), notedAt: new Date().toISOString(), note, snapshot }] };
}

export function normalizeCalendarPreparations(value: unknown, attachments: InvestigationAttachment[]): CalendarPreparation[] | null {
  try {
    if (!Array.isArray(value) || value.length > CALENDAR_PREPARATION_LIMIT || !plainJson(value)) return null;
    const availableAttachments = new Set(attachments.map((item) => item.id));
    for (const item of value) {
      if (!object(item) || !keys(item, ["id", "event", "questions", "publications", "scheduleObservations"]) || !id(item.id)
        || !normalizeCalendarEventSnapshot(item.event) || !Array.isArray(item.questions) || item.questions.length > CALENDAR_QUESTION_LIMIT
        || !Array.isArray(item.publications) || item.publications.length > CALENDAR_PUBLICATION_LIMIT
        || !Array.isArray(item.scheduleObservations) || item.scheduleObservations.length > CALENDAR_OBSERVATION_LIMIT) return null;
      const preparation = item as unknown as CalendarPreparation;
      for (const publication of item.publications) {
        if (!object(publication) || !keys(publication, ["id", "selectedAt", "association", "note", "snapshot"]) || !id(publication.id)
          || !clock(publication.selectedAt) || publication.association !== "client_association" || !text(publication.note) || !publication.note.trim()) return null;
        const snapshot = publicationSnapshot(publication.snapshot);
        if (!snapshot || calendarPublicationProblem(preparation, snapshot)) return null;
      }
      for (const observation of item.scheduleObservations) {
        if (!object(observation) || !keys(observation, ["id", "notedAt", "note", "snapshot"]) || !id(observation.id) || !clock(observation.notedAt)
          || !text(observation.note) || !observation.note.trim()) return null;
        const snapshot = normalizeCalendarEventSnapshot(observation.snapshot);
        if (!snapshot || calendarScheduleProblem(preparation, snapshot)) return null;
      }
      const availablePublications = new Set(preparation.publications.map((item) => item.id));
      for (const question of item.questions) {
        if (!object(question) || !keys(question, ["id", "text", "expectation", "priorAttachmentIds", "reviewStatus", "review", "remaining", "publicationIds", "evidenceAttachmentIds"])
          || !id(question.id) || ![question.text, question.expectation, question.review, question.remaining].every(text)
          || !["open", "partly_addressed", "addressed"].includes(String(question.reviewStatus)) || !ids(question.priorAttachmentIds, availableAttachments)
          || !ids(question.evidenceAttachmentIds, availableAttachments) || !ids(question.publicationIds, availablePublications)) return null;
        const record = question as unknown as CalendarQuestion;
        if (record.reviewStatus !== "open" && (!record.text.trim() || !record.review.trim() || !record.publicationIds.length && !record.evidenceAttachmentIds.length)) return null;
        if (record.reviewStatus === "partly_addressed" && !record.remaining.trim()) return null;
      }
      if (!unique(preparation.questions) || !unique(preparation.publications) || !unique(preparation.scheduleObservations)) return null;
    }
    if (!unique(value as CalendarPreparation[])) return null;
    const raw = JSON.stringify(value);
    return raw.length <= 4_000_000 ? JSON.parse(raw) as CalendarPreparation[] : null;
  } catch { return null; }
}

/** Human-readable search/export text retains the complete source records too.
 * Callers render it literally; private question text never becomes a request. */
export function calendarPreparationText(preparation: CalendarPreparation): string {
  const original = preparation.event;
  const lines = ["Calendar preparation", `Preparation ID: ${preparation.id}`, `Original ${original.kind} schedule captured ${original.savedAt}`,
    "Schedule context is not a verified publication or forecast. Capture-time source status is not current availability.",
    original.provenance.is_synthetic ? "SYNTHETIC DEMO SCHEDULE" : "Retained schedule context", JSON.stringify(original, null, 2)];
  for (const question of preparation.questions) lines.push(`Question ${question.id}: ${question.text}`, `Personal expectation: ${question.expectation || "None recorded"}`,
    `Prior evidence: ${question.priorAttachmentIds.join(", ") || "None selected"}`, `Client review status: ${question.reviewStatus}`, `Review: ${question.review || "Not reviewed"}`,
    `Remaining: ${question.remaining || "None recorded"}`, `Selected publications: ${question.publicationIds.join(", ") || "None"}`, `Review evidence: ${question.evidenceAttachmentIds.join(", ") || "None"}`);
  for (const publication of preparation.publications) lines.push(`Publication ${publication.id} selected ${publication.selectedAt}`, "Client association; event-publication correspondence is not verified.",
    `Client association explanation: ${publication.note}`, publication.snapshot.kind === "economic" ? economicSnapshotText(publication.snapshot.economic)
      : ["Indexed earnings exhibit snapshot; complete document may require source access.", JSON.stringify(publication.snapshot.reported, null, 2)].join("\n"), JSON.stringify(publication, null, 2));
  for (const observation of preparation.scheduleObservations) lines.push(`Later schedule observation ${observation.notedAt}`, "Client-selected relationship; original schedule remains unchanged.", observation.note, JSON.stringify(observation, null, 2));
  return lines.join("\n\n");
}
