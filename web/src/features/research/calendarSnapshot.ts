import type { CalendarOut, EarningsEvent, EconomicEvent } from "../calendar/models";
import type { ReleaseFamily } from "../economic-releases/models";
import type { ReportedEarningsEvent, ReportedEarningsOut } from "../reported-earnings/models";

/** Capture source context independently of a provider event's mutable identity.
 * Calendar dates and publication observations do not prove their association. */
export type CalendarEventSnapshot =
  | { schemaVersion: 1; id: string; savedAt: string; kind: "earnings"; event: EarningsEvent; provenance: Omit<CalendarOut, "earnings" | "economic"> }
  | { schemaVersion: 1; id: string; savedAt: string; kind: "economic"; event: EconomicEvent; provenance: Omit<CalendarOut, "earnings" | "economic"> };
export interface ReportedPublicationSnapshot {
  schemaVersion: 1;
  id: string;
  savedAt: string;
  event: ReportedEarningsEvent;
  provenance: Omit<ReportedEarningsOut, "events">;
}

const object = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));
const text = (value: unknown): value is string => typeof value === "string";
const finite = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every(text);
const nullable = (value: unknown, valid: (value: unknown) => boolean) => value === null || valid(value);
const optional = (value: unknown, valid: (value: unknown) => boolean) => value === undefined || valid(value);
const maybe = (value: unknown, valid: (value: unknown) => boolean) => value == null || valid(value);
const oneOf = (value: unknown, options: readonly string[]) => text(value) && options.includes(value);
const positiveInteger = (value: unknown) => Number.isSafeInteger(value) && Number(value) > 0;
const nonnegativeInteger = (value: unknown) => Number.isSafeInteger(value) && Number(value) >= 0;
const ticker = (value: unknown) => text(value) && /^[A-Z0-9][A-Z0-9.-]{0,11}$/.test(value);
const tickers = (value: unknown): value is string[] => Array.isArray(value) && value.every(ticker) && new Set(value).size === value.length;
const identifier = (value: unknown) => text(value) && /^[A-Za-z0-9:_-]{1,160}$/.test(value)
  && value !== "prototype" && !Object.prototype.hasOwnProperty.call(Object.prototype, value);
const hash = (value: unknown) => text(value) && /^[a-f0-9]{64}$/.test(value);
const date = (value: unknown): value is string => text(value) && /^\d{4}-\d{2}-\d{2}$/.test(value)
  && Number.isFinite(Date.parse(`${value}T00:00:00Z`)) && new Date(`${value}T00:00:00Z`).toISOString().slice(0, 10) === value;
const clock = (value: unknown) => text(value) && /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.test(value)
  && date(value.slice(0, 10)) && Number.isFinite(Date.parse(value));
const keys = (value: Record<string, unknown>, allowed: readonly string[]) => Object.keys(value).every((key) => allowed.includes(key));
const availability = (value: unknown) => oneOf(value, ["healthy", "degraded", "unavailable"]);

function https(value: unknown): URL | null {
  try {
    if (!text(value) || value !== value.trim()) return null;
    const parsed = new URL(value);
    return parsed.protocol === "https:" && !parsed.username && !parsed.password ? parsed : null;
  } catch { return null; }
}

// Source payloads may add JSON metadata. Preserve it exactly or reject the
// complete capture; never invoke accessors or silently lose array properties.
function plainJson(value: unknown, depth = 0): boolean {
  if (depth > 24) return false;
  if (value === null || text(value) || typeof value === "boolean") return true;
  if (typeof value === "number") return finite(value);
  if (Array.isArray(value)) {
    if (value.length > 4096 || Reflect.ownKeys(value).length !== value.length + 1) return false;
    const descriptors = Object.getOwnPropertyDescriptors(value);
    return Array.from({ length: value.length }, (_, index) => descriptors[String(index)])
      .every((entry) => entry && entry.enumerable && "value" in entry && plainJson(entry.value, depth + 1));
  }
  if (!object(value) || ![Object.prototype, null].includes(Object.getPrototypeOf(value))) return false;
  const descriptors = Object.getOwnPropertyDescriptors(value);
  return Reflect.ownKeys(value).length <= 256 && Reflect.ownKeys(value).every((key) => typeof key === "string"
    && descriptors[key].enumerable && "value" in descriptors[key] && plainJson(descriptors[key].value, depth + 1));
}

function sameJson(left: unknown, right: unknown): boolean {
  if (left === right) return true;
  if (Array.isArray(left)) return Array.isArray(right) && left.length === right.length && left.every((item, index) => sameJson(item, right[index]));
  if (!object(left) || !object(right)) return false;
  return Object.keys(left).length === Object.keys(right).length && Object.keys(left).every((key) => Object.prototype.hasOwnProperty.call(right, key) && sameJson(left[key], right[key]));
}

function filing(value: unknown): boolean {
  if (!object(value) || !ticker(value.ticker) || !text(value.company) || !positiveInteger(value.cik) || !text(value.accession)
    || !/^\d{10}-\d{2}-\d{6}$/.test(value.accession) || !oneOf(value.form, ["8-K", "8-K/A"])
    || !date(value.filing_date) || !nullable(value.report_date, date) || !positiveInteger(value.document_id)
    || !text(value.filename) || !value.filename || !text(value.doc_type) || !value.doc_type || !nullable(value.source_url, text)) return false;
  // A missing original link does not erase the retained indexed identity and
  // excerpt. When supplied, the SEC path must belong to those same owners.
  if (value.source_url === null) return true;
  const url = https(value.source_url);
  return Boolean(url && ["sec.gov", "www.sec.gov"].includes(url.hostname) && !url.search && !url.hash
    && url.pathname === `/Archives/edgar/data/${value.cik}/${value.accession.replaceAll("-", "")}/${value.filename}`);
}

function contextEvidence(value: unknown): boolean {
  if (!object(value) || !oneOf(value.metric, ["revenue", "eps", "revenue_yoy", "growth_streak"]) || !text(value.period)
    || !date(value.period_end) || !text(value.unit) || !nullable(value.formula, text) || typeof value.derived !== "boolean"
    || !Array.isArray(value.sources) || value.sources.length > 64 || !optional(value.root_inputs, strings)
    || !optional(value.derivations, (items) => Array.isArray(items) && items.length <= 32 && items.every((item) => object(item)
      && identifier(item.id) && nullable(item.concept, text) && finite(item.value) && text(item.unit) && date(item.period_start) && date(item.period_end)
      && item.period_start <= item.period_end && item.derived === true && nullable(item.derived_from, text) && item.op === "subtract"
      && text(item.formula) && strings(item.inputs) && item.inputs.length <= 8))) return false;
  return value.sources.every((source) => object(source) && optional(source.id, text) && nullable(source.concept, text)
    && nullable(source.value, finite) && optional(source.unit, text) && text(source.period_start) && date(source.period_end)
    && text(source.filed_date) && nullable(source.form, text) && text(source.accession) && text(source.source_url));
}

function estimate(value: unknown): boolean {
  return object(value) && date(value.date) && nullable(value.date_end, date) && (value.date_end === null || String(value.date_end) >= value.date)
    && nullable(value.source_url, text) && nullable(value.source_name, text) && nullable(value.retrieved_at, clock);
}

function announcement(value: unknown, event: Record<string, unknown>): boolean {
  if (!object(value) || !object(value.source) || !date(value.release_date) || !oneOf(value.release_session, ["Before open", "After close", "Time unannounced"])
    || !nullable(value.fiscal_period, text) || !clock(value.checked_at) || !text(value.date_note) || event.status !== "confirmed"
    || value.source.ticker !== event.ticker || value.source.company !== event.company || value.release_date !== event.date
    || value.release_session !== event.time || event.fiscal_period !== (value.fiscal_period ?? "Period unannounced")) return false;
  const source = value.source;
  if (value.source_kind === "indexed_sec") {
    return filing(source) && positiveInteger(value.chunk_id) && text(value.source_excerpt) && value.source_excerpt.length <= 1400
      && hash(value.source_sha256) && source.source_url === event.source_url && String(source.filing_date) <= value.release_date
      && !("article_url" in source) && !("index_url" in source);
  }
  if (value.source_kind !== "company_ir" || "chunk_id" in value || "accession" in source || "document_id" in source || "cik" in source) return false;
  const article = https(source.article_url), index = https(source.index_url);
  return Boolean(article && index && article.hostname === index.hostname && source.article_url === event.source_url
    && text(source.press_release_id) && source.press_release_id && text(source.headline) && source.headline && date(source.published_date)
    && source.published_date <= value.release_date && text(source.raw_publication_time) && text(source.publication_timezone_note)
    && hash(source.source_sha256) && hash(source.index_sha256) && text(source.source_excerpt) && source.source_excerpt.length <= 2500);
}

function earnings(value: unknown, synthetic: boolean): value is EarningsEvent {
  if (!object(value) || !text(value.id) || !value.id || !ticker(value.ticker) || !text(value.company) || !date(value.date)
    || !oneOf(value.time, ["Before open", "After close", "Reported", "Time unannounced"]) || !oneOf(value.status, ["confirmed", "expected", "reported"])
    || !text(value.fiscal_period) || !nullable(value.context_period, text) || !["revenue_b", "revenue_yoy", "eps"].every((key) => nullable(value[key], finite))
    || !["growth_streak", "new_risks"].every((key) => nullable(value[key], nonnegativeInteger)) || !nullable(value.expected_filings, text) || !nullable(value.source_url, text)
    || !["source_name", "data_note", "context_source_url", "context_source_name", "growth_streak_note"].every((key) => maybe(value[key], text))
    || !maybe(value.retrieved_at, clock) || !maybe(value.date_end, date) || value.date_end != null && String(value.date_end) < value.date
    || !optional(value.growth_streak_basis, (item) => oneOf(item, ["exact", "at_least", "unavailable"]))
    || !optional(value.context_evidence, (items) => Array.isArray(items) && items.length <= 4 && items.every(contextEvidence))
    || !maybe(value.provider_estimate, estimate)) return false;
  if (value.announcement != null && !announcement(value.announcement, value)) return false;
  if (!synthetic && value.status === "confirmed" && !value.announcement) return false;
  if (value.status === "confirmed" && value.date_end != null && value.date_end !== value.date) return false;
  return synthetic || value.status !== "expected" || value.time === "Time unannounced";
}

function economic(value: unknown): value is EconomicEvent {
  return object(value) && text(value.id) && Boolean(value.id) && date(value.date) && nullable(value.time, (item) => text(item) && /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(item))
    && ["title", "agency", "description", "topic"].every((key) => text(value[key])) && oneOf(value.importance, ["high", "medium", "low"])
    && nullable(value.previous, text) && tickers(value.exposed_tickers) && nullable(value.source_url, text)
    && ["source_name", "data_note", "previous_reason", "actual", "actual_reason"].every((key) => maybe(value[key], text))
    && maybe(value.retrieved_at, clock) && optional(value.importance_basis, (item) => item === "editorial");
}

function calendarProvenance(value: unknown): value is CalendarEventSnapshot["provenance"] {
  return object(value) && !("earnings" in value) && !("economic" in value) && text(value.source) && availability(value.availability)
    && typeof value.is_synthetic === "boolean" && text(value.message) && date(value.as_of) && value.timezone === "America/New_York"
    && maybe(value.coverage_start, date) && maybe(value.coverage_end, date)
    && !(value.coverage_start != null && value.coverage_end != null && String(value.coverage_start) > String(value.coverage_end))
    && optional(value.feeds, (feeds) => Array.isArray(feeds) && feeds.every((feed) => object(feed) && ["id", "name", "source_url", "message"].every((key) => text(feed[key]))
      && availability(feed.availability) && nonnegativeInteger(feed.event_count) && clock(feed.checked_at) && maybe(feed.source_updated_at, text)
      && optional(feed.confirmation_conflicts, tickers)));
}

function reported(value: unknown, provenance: ReportedPublicationSnapshot["provenance"]): value is ReportedEarningsEvent {
  if (!object(value) || !text(value.id) || !value.id || !ticker(value.ticker) || !text(value.company) || !text(value.title) || !date(value.date)
    || !oneOf(value.date_basis, ["release_date", "filing_date"]) || !nullable(value.release_date, date) || !date(value.filing_date)
    || !nullable(value.fiscal_period, text) || !nullable(value.release_time, text) || !filing(value.source)
    || !positiveInteger(value.chunk_id) || !text(value.source_excerpt) || !text(value.date_note) || typeof value.can_read !== "boolean") return false;
  const source = value.source as Record<string, unknown>;
  if (source.ticker !== value.ticker || source.company !== value.company || source.filing_date !== value.filing_date || !provenance.tickers.includes(String(value.ticker))) return false;
  return value.date_basis === "release_date" ? value.release_date === value.date && value.release_date <= value.filing_date
    : value.release_date === null && value.date === value.filing_date;
}

function reportedProvenance(value: unknown): value is ReportedPublicationSnapshot["provenance"] {
  return object(value) && !("events" in value) && tickers(value.tickers) && text(value.source) && typeof value.is_synthetic === "boolean"
    && availability(value.availability) && clock(value.checked_at) && text(value.coverage_note) && text(value.message) && tickers(value.missing_tickers)
    && value.missing_tickers.every((item) => (value.tickers as string[]).includes(item)) && typeof value.more_available === "boolean";
}

export function normalizeCalendarEventSnapshot(value: unknown): CalendarEventSnapshot | null {
  try {
    if (!object(value) || !plainJson(value) || !keys(value, ["schemaVersion", "id", "savedAt", "kind", "event", "provenance"])
      || value.schemaVersion !== 1 || !identifier(value.id) || !clock(value.savedAt) || !calendarProvenance(value.provenance)
      || !(value.kind === "earnings" ? earnings(value.event, value.provenance.is_synthetic) : value.kind === "economic" && economic(value.event))) return null;
    const raw = JSON.stringify(value);
    return raw.length <= 4_000_000 ? JSON.parse(raw) as CalendarEventSnapshot : null;
  } catch { return null; }
}

export function normalizeReportedPublicationSnapshot(value: unknown): ReportedPublicationSnapshot | null {
  try {
    if (!object(value) || !plainJson(value) || !keys(value, ["schemaVersion", "id", "savedAt", "event", "provenance"])
      || value.schemaVersion !== 1 || !identifier(value.id) || !clock(value.savedAt) || !reportedProvenance(value.provenance)
      || !reported(value.event, value.provenance)) return null;
    const raw = JSON.stringify(value);
    return raw.length <= 4_000_000 ? JSON.parse(raw) as ReportedPublicationSnapshot : null;
  } catch { return null; }
}

function exactMember(selected: unknown, items: unknown): boolean {
  if (!object(selected) || !plainJson(selected) || !Array.isArray(items) || items.length > 4096) return false;
  const matching = items.filter((item) => object(item) && item.id === selected.id);
  return matching.length === 1 && plainJson(matching[0]) && sameJson(selected, matching[0]);
}

export function snapshotCalendarEvent(kind: "earnings" | "economic", event: EarningsEvent | EconomicEvent, data: CalendarOut): CalendarEventSnapshot | null {
  try {
    if (!object(data) || !plainJson(data) || !exactMember(event, data[kind])) return null;
    const { earnings: _earnings, economic: _economic, ...provenance } = data;
    return normalizeCalendarEventSnapshot({ schemaVersion: 1, id: `calendar-${crypto.randomUUID()}`, savedAt: new Date().toISOString(), kind, event, provenance });
  } catch { return null; }
}

export function snapshotReportedPublication(event: ReportedEarningsEvent, data: ReportedEarningsOut): ReportedPublicationSnapshot | null {
  try {
    if (!object(data) || !plainJson(data) || !exactMember(event, data.events)) return null;
    const { events: _events, ...provenance } = data;
    return normalizeReportedPublicationSnapshot({ schemaVersion: 1, id: `reported-${crypto.randomUUID()}`, savedAt: new Date().toISOString(), event, provenance });
  } catch { return null; }
}

/** A candidate-family hint only. Neither matching families nor matching dates
 * verify that one publication fulfills the captured calendar event. */
export function calendarReleaseFamily(snapshot: CalendarEventSnapshot): ReleaseFamily | null {
  if (snapshot.kind !== "economic") return null;
  const event = snapshot.event;
  // The retained demo has abbreviated labels. They identify demo publication
  // families only; they do not widen the official publisher identity rules.
  if (snapshot.provenance.is_synthetic) {
    if (event.agency === "U. Michigan" && /^Consumer sentiment · [A-Za-z]+ (?:preliminary|final)$/i.test(event.title)) return "michigan_sentiment";
    if (event.agency === "Census") {
      if (/^Retail sales · [A-Za-z]+$/i.test(event.title)) return "retail_sales";
      if (/^Housing starts · [A-Za-z]+$/i.test(event.title)) return "housing_starts";
      if (/^Durable goods orders · [A-Za-z]+$/i.test(event.title)) return "durable_goods";
    }
    if (event.agency === "BEA" && /^PCE price index, income and spending · [A-Za-z]+$/i.test(event.title)) return "personal_income";
  }
  if (event.agency === "DOL" && /(?:jobless|unemployment insurance).*claims/i.test(event.title)) return "jobless_claims";
  if (event.agency === "University of Michigan" && /^Consumer sentiment\b/i.test(event.title)) return "michigan_sentiment";
  if (event.agency === "BLS") {
    if (/^Consumer Price Index\b/i.test(event.title)) return "cpi";
    if (/^Producer Price Index\b/i.test(event.title)) return "ppi";
    if (/^Employment Situation\b/i.test(event.title)) return "employment";
  }
  if (event.agency === "Census") {
    if (/^Advance Monthly Sales for Retail and Food Services\b/i.test(event.title)) return "retail_sales";
    if (/^New Residential Construction\b/i.test(event.title)) return "housing_starts";
    if (/^Advance Report on Durable Goods\b/i.test(event.title)) return "durable_goods";
  }
  if (event.agency === "Federal Reserve" && /^FOMC (?:Meeting|decision)\b/i.test(event.title) && !/minutes/i.test(event.title)) return "fomc";
  if (event.agency === "BEA") {
    if (event.topic === "gdp") return "gdp";
    if (/income.*outlays/i.test(event.title)) return "personal_income";
  }
  return null;
}
