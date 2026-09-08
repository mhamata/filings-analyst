import { normalizeSavedAnswer, type SavedAnswer } from "./answerSnapshot";
import { normalizePin, type ResearchPin } from "./store";
import { normalizeEconomicSnapshot, type EconomicSnapshot } from "./economicSnapshot";
import { normalizeCalendarPreparations, type CalendarPreparation } from "./calendarPreparation";

export type InvestigationStance = "supports" | "challenges" | "context";
export type InvestigationSnapshot = { kind: "pin"; pin: ResearchPin } | { kind: "answer"; answer: SavedAnswer } | { kind: "economic"; economic: EconomicSnapshot };
export interface InvestigationAttachment {
  id: string;
  stance: InvestigationStance;
  note: string;
  snapshot: InvestigationSnapshot;
}
export interface InvestigationContent {
  title: string;
  question: string;
  workingView: string;
  assumptions: string;
  openQuestions: string;
  reviewTriggers: string;
  attachments: InvestigationAttachment[];
  calendarPreparations?: CalendarPreparation[];
}
export interface InvestigationVersion {
  schemaVersion: 1 | 2 | 3;
  id: string;
  investigationId: string;
  ticker: string;
  createdAt: string;
  parentVersionIds: string[];
  generation: number;
  content: InvestigationContent;
}
export interface InvestigationDraft {
  schemaVersion: 1 | 2 | 3;
  id: string;
  investigationId: string;
  ticker: string;
  updatedAt: string;
  baseVersionIds: string[];
  content: InvestigationContent;
}
export type InvestigationPersistence = "saved" | "unsaved" | "unconfirmed";
export type InvestigationSourceMode = "none" | "filing" | "economic" | "calendar" | "synthetic" | "mixed";
export interface SaveResult {
  status: "saved" | "unsaved" | "conflict" | "invalid";
  versionId?: string;
  message?: string;
}
export interface InvestigationView {
  id: string;
  ticker: string;
  versions: InvestigationVersion[];
  drafts: InvestigationDraft[];
  headVersionIds: string[];
  hasConcurrentUpdates: boolean;
  hasIncompleteHistory: boolean;
  sourceMode: InvestigationSourceMode;
}
export const INVESTIGATION_TEXT_LIMIT = 50_000;
export const INVESTIGATION_TITLE_LIMIT = 300;
export const INVESTIGATION_ATTACHMENT_LIMIT = 64;
export const INVESTIGATION_RECORD_LIMIT = 4_000_000;
const idPattern = /^[A-Za-z0-9:_-]{1,160}$/;
export const validInvestigationId = (value: unknown): value is string => typeof value === "string" && idPattern.test(value)
  && value !== "prototype" && !Object.prototype.hasOwnProperty.call(Object.prototype, value);
export const validInvestigationTicker = (value: unknown): value is string => typeof value === "string" && /^[A-Z0-9][A-Z0-9.-]{0,11}$/.test(value);
const object = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));
const validDate = (value: unknown): value is string => typeof value === "string" && Number.isFinite(Date.parse(value));
const validIds = (value: unknown): value is string[] => Array.isArray(value) && value.length <= 1000 && value.every(validInvestigationId) && new Set(value).size === value.length;
const knownKeys = (value: Record<string, unknown>, allowed: readonly string[]) => Object.keys(value).every((key) => allowed.includes(key));
const contentFields = ["title", "question", "workingView", "assumptions", "openQuestions", "reviewTriggers"] as const;

export const emptyInvestigationContent = (): InvestigationContent => ({ title: "", question: "", workingView: "", assumptions: "", openQuestions: "", reviewTriggers: "", attachments: [] });

export function normalizeInvestigationAttachment(value: unknown): InvestigationAttachment | null {
  if (!object(value) || !knownKeys(value, ["id", "stance", "note", "snapshot"]) || !validInvestigationId(value.id) || !["supports", "challenges", "context"].includes(String(value.stance))
    || typeof value.note !== "string" || value.note.length > INVESTIGATION_TEXT_LIMIT || !object(value.snapshot)) return null;
  let snapshot: InvestigationSnapshot;
  if (value.snapshot.kind === "pin" && knownKeys(value.snapshot, ["kind", "pin"])) {
    const pin = normalizePin(value.snapshot.pin);
    if (!pin) return null;
    snapshot = { kind: "pin", pin };
  } else if (value.snapshot.kind === "answer" && knownKeys(value.snapshot, ["kind", "answer"])) {
    const answer = normalizeSavedAnswer(value.snapshot.answer);
    if (!answer) return null;
    snapshot = { kind: "answer", answer };
  } else if (value.snapshot.kind === "economic" && knownKeys(value.snapshot, ["kind", "economic"])) {
    const economic = normalizeEconomicSnapshot(value.snapshot.economic);
    if (!economic) return null;
    snapshot = { kind: "economic", economic };
  } else return null;
  return { id: value.id, stance: value.stance as InvestigationStance, note: value.note, snapshot };
}

export function normalizeInvestigationContent(value: unknown): InvestigationContent | null {
  if (!object(value) || !knownKeys(value, [...contentFields, "attachments", "calendarPreparations"]) || contentFields.some((field) => typeof value[field] !== "string"
    || (value[field] as string).length > (field === "title" ? INVESTIGATION_TITLE_LIMIT : INVESTIGATION_TEXT_LIMIT))
    || !Array.isArray(value.attachments) || value.attachments.length > INVESTIGATION_ATTACHMENT_LIMIT) return null;
  const attachments = value.attachments.map(normalizeInvestigationAttachment);
  if (attachments.some((entry) => !entry) || new Set(attachments.map((entry) => entry!.id)).size !== attachments.length) return null;
  const content = Object.fromEntries(contentFields.map((field) => [field, value[field]])) as unknown as InvestigationContent;
  content.attachments = attachments as InvestigationAttachment[];
  // Preserve absence for older records. Merely reading a record never creates
  // new calendar fields or changes its original schema/source bytes.
  if (Object.prototype.hasOwnProperty.call(value, "calendarPreparations")) {
    const preparations = normalizeCalendarPreparations(value.calendarPreparations, content.attachments);
    if (!preparations) return null;
    content.calendarPreparations = preparations;
  }
  try { return JSON.stringify(content).length <= INVESTIGATION_RECORD_LIMIT ? structuredClone(content) : null; }
  catch { return null; }
}

export const investigationSchemaVersion = (content: InvestigationContent): 2 | 3 => content.calendarPreparations === undefined ? 2 : 3;
function calendarRecordValid(schemaVersion: unknown, content: InvestigationContent, ticker: string): boolean {
  if ((schemaVersion === 3) !== (content.calendarPreparations !== undefined)) return false;
  return !content.calendarPreparations?.some((preparation) => preparation.event.kind === "earnings" && preparation.event.event.ticker !== ticker);
}

export function normalizeInvestigationDraft(value: unknown): InvestigationDraft | null {
  if (!object(value) || !knownKeys(value, ["schemaVersion", "id", "investigationId", "ticker", "updatedAt", "baseVersionIds", "content"]) || value.schemaVersion !== 1 && value.schemaVersion !== 2 && value.schemaVersion !== 3 || !validInvestigationId(value.id) || !validInvestigationId(value.investigationId)
    || !validInvestigationTicker(value.ticker) || !validDate(value.updatedAt) || !validIds(value.baseVersionIds)) return null;
  const content = normalizeInvestigationContent(value.content);
  if (!content || !calendarRecordValid(value.schemaVersion, content, value.ticker) || value.schemaVersion === 1 && content.attachments.some((item) => item.snapshot.kind === "economic")) return null;
  const record: InvestigationDraft = { schemaVersion: value.schemaVersion, id: value.id, investigationId: value.investigationId, ticker: value.ticker,
    updatedAt: value.updatedAt, baseVersionIds: [...value.baseVersionIds], content };
  return JSON.stringify(record).length <= INVESTIGATION_RECORD_LIMIT ? record : null;
}

export function normalizeInvestigationVersion(value: unknown): InvestigationVersion | null {
  if (!object(value) || !knownKeys(value, ["schemaVersion", "id", "investigationId", "ticker", "createdAt", "parentVersionIds", "generation", "content"]) || value.schemaVersion !== 1 && value.schemaVersion !== 2 && value.schemaVersion !== 3 || !validInvestigationId(value.id) || !validInvestigationId(value.investigationId)
    || !validInvestigationTicker(value.ticker) || !validDate(value.createdAt) || !validIds(value.parentVersionIds)
    || value.parentVersionIds.includes(value.id) || !Number.isSafeInteger(value.generation) || Number(value.generation) < 1) return null;
  const content = normalizeInvestigationContent(value.content);
  if (!content || !calendarRecordValid(value.schemaVersion, content, value.ticker) || value.schemaVersion === 1 && content.attachments.some((item) => item.snapshot.kind === "economic")) return null;
  const record: InvestigationVersion = { schemaVersion: value.schemaVersion, id: value.id, investigationId: value.investigationId, ticker: value.ticker,
    createdAt: value.createdAt, parentVersionIds: [...value.parentVersionIds], generation: Number(value.generation), content };
  return JSON.stringify(record).length <= INVESTIGATION_RECORD_LIMIT ? record : null;
}

function sourceModes(content: InvestigationContent) {
  const modes = new Set<Exclude<InvestigationSourceMode, "none" | "mixed">>(content.attachments.map(({ snapshot }) => {
    if (snapshot.kind === "economic") return snapshot.economic.provenance.is_synthetic ? "synthetic" : "economic";
    const synthetic = snapshot.kind === "pin" ? snapshot.pin.bundle.is_synthetic : snapshot.answer.isSynthetic;
    return synthetic ? "synthetic" : "filing";
  }));
  for (const preparation of content.calendarPreparations ?? []) {
    for (const snapshot of [preparation.event, ...preparation.scheduleObservations.map((item) => item.snapshot)]) modes.add(snapshot.provenance.is_synthetic ? "synthetic" : "calendar");
    for (const publication of preparation.publications) {
      const snapshot = publication.snapshot;
      modes.add(snapshot.kind === "economic" ? snapshot.economic.provenance.is_synthetic ? "synthetic" : "economic"
        : snapshot.reported.provenance.is_synthetic ? "synthetic" : "filing");
    }
  }
  return modes;
}
export function investigationSourceMode(content: InvestigationContent): InvestigationSourceMode {
  const modes = sourceModes(content);
  return modes.size === 0 ? "none" : modes.size > 1 ? "mixed" : [...modes][0];
}

export function investigationSourceLabel(content: InvestigationContent): string {
  const modes = sourceModes(content);
  return ([ ["filing", "Saved filing sources"], ["economic", "Saved economic context"], ["calendar", "Saved calendar preparation"], ["synthetic", "Demo / synthetic snapshots"] ] as const)
    .filter(([mode]) => modes.has(mode)).map(([, label]) => label).join(" · ") || "Personal judgment only";
}

/** Immutable UUID records form a graph; timestamps never select a winner. */
export function investigationViews(drafts: Record<string, InvestigationDraft>, versions: Record<string, InvestigationVersion>): InvestigationView[] {
  const grouped = new Map<string, InvestigationView>();
  const get = (record: InvestigationDraft | InvestigationVersion) => {
    let view = grouped.get(record.investigationId);
    if (!view) {
      view = { id: record.investigationId, ticker: record.ticker, versions: [], drafts: [], headVersionIds: [], hasConcurrentUpdates: false, hasIncompleteHistory: false, sourceMode: "none" };
      grouped.set(record.investigationId, view);
    }
    if (view.ticker !== record.ticker) view.hasIncompleteHistory = true;
    return view;
  };
  Object.values(versions).forEach((record) => get(record).versions.push(record));
  Object.values(drafts).forEach((record) => get(record).drafts.push(record));
  for (const view of grouped.values()) {
    const parents = new Set(view.versions.flatMap((record) => record.parentVersionIds));
    view.headVersionIds = view.versions.filter((record) => !parents.has(record.id)).map((record) => record.id).sort();
    view.hasConcurrentUpdates = view.headVersionIds.length > 1;
    // Each parent must belong to this investigation and an earlier
    // generation. This checks all ancestry without a recursive stack walk.
    const validHistory = view.versions.every((record) => {
      const parents = record.parentVersionIds.map((id) => versions[id]);
      return parents.every((parent) => parent && parent.investigationId === view.id && parent.ticker === view.ticker)
        && record.generation === Math.max(0, ...parents.map((parent) => parent?.generation ?? 0)) + 1;
    });
    if (!validHistory || view.drafts.some((draft) => draft.baseVersionIds.some((id) => !versions[id]
      || versions[id].investigationId !== view.id || versions[id].ticker !== view.ticker))) view.hasIncompleteHistory = true;
    const modes = new Set([...view.versions, ...view.drafts].map((record) => investigationSourceMode(record.content)).filter((mode) => mode !== "none"));
    view.sourceMode = modes.size === 0 ? "none" : modes.size > 1 || modes.has("mixed") ? "mixed" : [...modes][0];
    view.versions.sort((left, right) => right.generation - left.generation || right.createdAt.localeCompare(left.createdAt) || left.id.localeCompare(right.id));
    view.drafts.sort((left, right) => right.updatedAt.localeCompare(left.updatedAt) || left.id.localeCompare(right.id));
  }
  return [...grouped.values()].sort((left, right) => left.id.localeCompare(right.id));
}
