import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { CalendarOut } from "../src/features/calendar/models";
import type { EconomicReleasesOut } from "../src/features/economic-releases/models";
import { snapshotCalendarEvent } from "../src/features/research/calendarSnapshot";
import { snapshotEconomicRelease } from "../src/features/research/economicSnapshot";
import { associateCalendarPublication, createCalendarPreparation, createCalendarQuestion, normalizeCalendarPreparations,
  recordCalendarScheduleObservation, type CalendarPreparation } from "../src/features/research/calendarPreparation";
import { emptyInvestigationContent, investigationSourceLabel, normalizeInvestigationVersion, type InvestigationAttachment } from "../src/features/research/investigationModels";
import { createInvestigationStore, INVESTIGATION_VERSION_PREFIX } from "../src/features/research/investigationStore";
import { createInvestigationBackup } from "../src/features/research/investigationTransfer";
import { investigationMarkdown } from "../src/features/research/investigationExport";
import { searchInvestigations } from "../src/features/research/investigationSearch";
import sources from "./fixtures/economic-investigation-responses.json";

const NOW = "2026-09-08T03:00:00.000Z";
function schedule(): CalendarOut {
  return { source: "BLS calendar fixture", availability: "healthy", is_synthetic: true, message: "Synthetic schedule", as_of: "2026-08-01", timezone: "America/New_York", earnings: [],
    economic: [{ id: "ppi-original", date: "2026-08-14", time: "08:30", title: "Producer Price Index", agency: "BLS", importance: "high", previous: null,
      description: "A synthetic scheduled release", topic: "inflation", exposed_tickers: [], source_url: "https://www.bls.gov/schedule/", previous_reason: "Use published readings for prior values." }] };
}
function preparation(): CalendarPreparation {
  const data = schedule();
  return createCalendarPreparation(snapshotCalendarEvent("economic", data.economic[0], data)!, "Which original producer-price measure informs this view?");
}
function publication(family: "ppi" | "employment" = "ppi") {
  const data = structuredClone(sources.responses[family]) as unknown as EconomicReleasesOut;
  return { kind: "economic" as const, economic: snapshotEconomicRelease(data.releases[0], data)! };
}
function memory(): Storage {
  const values = new Map<string, string>();
  return { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null, setItem: (key, value) => { values.set(key, value); }, removeItem: (key) => { values.delete(key); }, clear: () => values.clear() };
}
beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(NOW); });
afterEach(() => { vi.useRealTimers(); });

it("uses schema three only when calendar research is deliberately added", () => {
  const storage = memory(), store = createInvestigationStore(() => storage);
  const plain = store.getState().createInvestigation("MSFT")!;
  expect(store.getState().drafts[plain].schemaVersion).toBe(2);
  store.getState().updateDraft(plain, { calendarPreparations: [preparation()] });
  expect(store.getState().drafts[plain].schemaVersion).toBe(3);
});

it("leaves original schema one and two bytes unchanged while recovering calendar updates", () => {
  const storage = memory();
  for (const schemaVersion of [1, 2] as const) storage.setItem(INVESTIGATION_VERSION_PREFIX + `old-${schemaVersion}`, JSON.stringify({ schemaVersion, id: `old-${schemaVersion}`,
    investigationId: `original-${schemaVersion}`, ticker: "MSFT", createdAt: NOW, generation: 1, parentVersionIds: [], content: emptyInvestigationContent() }));
  const original = [storage.getItem(INVESTIGATION_VERSION_PREFIX + "old-1"), storage.getItem(INVESTIGATION_VERSION_PREFIX + "old-2")];
  const store = createInvestigationStore(() => storage);
  const draft = store.getState().createInvestigation("MSFT", { calendarPreparations: [preparation()] })!;
  store.getState().saveUpdate(draft); store.getState().hydrate();
  expect([storage.getItem(INVESTIGATION_VERSION_PREFIX + "old-1"), storage.getItem(INVESTIGATION_VERSION_PREFIX + "old-2")]).toEqual(original);
});

it("keeps the preparation version exact through a later publication review and portable recovery", () => {
  const storage = memory(), store = createInvestigationStore(() => storage), plan = preparation();
  const draft = store.getState().createInvestigation("MSFT", { title: "Producer-price preparation", calendarPreparations: [plan] })!;
  const originalId = store.getState().saveUpdate(draft).versionId!;
  const original = structuredClone(store.getState().versions[originalId]);
  const reviewed = associateCalendarPublication(plan, publication(), "I selected this source; correspondence remains unverified.")!;
  reviewed.questions[0] = { ...reviewed.questions[0], reviewStatus: "partly_addressed", review: "The original source distinguishes monthly and annual readings.",
    remaining: "Company-specific pricing exposure still needs separate evidence.", publicationIds: [reviewed.publications[0].id] };
  expect(store.getState().updateDraft(draft, { calendarPreparations: [reviewed], workingView: "Later explanation" })).toBe(true);
  const laterId = store.getState().saveUpdate(draft).versionId!;
  const backup = createInvestigationBackup(store.getState(), [original.investigationId]), recoveredStorage = memory();
  const recovered = createInvestigationStore(() => recoveredStorage);
  expect(recovered.getState().restoreBackup(recovered.getState().previewRestore(backup, [original.investigationId])).status).toBe("restored");
  expect(recovered.getState().versions[originalId]).toStrictEqual(original);
  expect(recovered.getState().versions[laterId].content.calendarPreparations?.[0]).toStrictEqual(reviewed);
  expect(searchInvestigations(Object.values(recovered.getState().versions), "Company-specific pricing exposure").map((hit) => hit.record.id)).toEqual([laterId]);
  expect(investigationMarkdown(original, "saved")).not.toContain("Later explanation");
});

it("records a changed schedule separately without replacing the original event", () => {
  const plan = preparation(), data = schedule();
  data.economic[0] = { ...data.economic[0], id: "replacement-provider-id", date: "2026-08-17", time: null };
  const changed = recordCalendarScheduleObservation(plan, snapshotCalendarEvent("economic", data.economic[0], data)!, "The displayed schedule changed; this relationship is my observation.")!;
  expect([changed.event, changed.scheduleObservations[0].snapshot.event]).toStrictEqual([plan.event, data.economic[0]]);
});

it("rejects replacing the original schedule under a retained preparation identity", () => {
  const storage = memory(), store = createInvestigationStore(() => storage), plan = preparation();
  const draft = store.getState().createInvestigation("MSFT", { calendarPreparations: [plan] })!;
  const changed = structuredClone(plan); changed.event.event.date = "2026-08-17";
  expect(store.getState().updateDraft(draft, { calendarPreparations: [changed] })).toBe(false);
  expect(store.getState().drafts[draft].content.calendarPreparations?.[0]).toStrictEqual(plan);
});

it("rejects replacing a selected publication while retaining its review identity", () => {
  const storage = memory(), store = createInvestigationStore(() => storage), plan = associateCalendarPublication(preparation(), publication(), "My selected release")!;
  const draft = store.getState().createInvestigation("MSFT", { calendarPreparations: [plan] })!;
  const changed = structuredClone(plan);
  if (changed.publications[0].snapshot.kind === "economic") changed.publications[0].snapshot.economic.release.notes.push("A different later source note");
  expect(store.getState().updateDraft(draft, { calendarPreparations: [changed] })).toBe(false);
});

it("keeps linked prior evidence until the client explicitly revises the question references", () => {
  const storage = memory(), store = createInvestigationStore(() => storage), plan = preparation();
  const attachment: InvestigationAttachment = { id: "prior-reading", stance: "context", note: "Prior context", snapshot: publication() };
  plan.questions[0].priorAttachmentIds = [attachment.id];
  const draft = store.getState().createInvestigation("MSFT", { attachments: [attachment], calendarPreparations: [plan] })!;
  expect(store.getState().removeAttachment(draft, attachment.id)).toBe(false);
  plan.questions[0].priorAttachmentIds = [];
  expect(store.getState().updateDraft(draft, { calendarPreparations: [plan], attachments: [] })).toBe(true);
});

it.each(["addressed", "partly_addressed"] as const)("does not accept %s status without an explanation and retained evidence", (reviewStatus) => {
  const plan = preparation(); plan.questions[0].reviewStatus = reviewStatus;
  expect(normalizeCalendarPreparations([plan], [])).toBeNull();
});

it("keeps partial review unresolved when no remaining question is recorded", () => {
  const plan = associateCalendarPublication(preparation(), publication(), "My association")!;
  plan.questions[0] = { ...plan.questions[0], reviewStatus: "partly_addressed", review: "Some evidence is available", publicationIds: [plan.publications[0].id] };
  expect(normalizeCalendarPreparations([plan], [])).toBeNull();
});

it("cannot make an employment release fulfill a producer-price preparation", () => {
  expect(associateCalendarPublication(preparation(), publication("employment"), "Different families") ).toBeNull();
});

it("retains separate question identities even when the client writes the same prompt", () => {
  const plan = preparation(); plan.questions.push(createCalendarQuestion(plan.questions[0].text));
  expect(normalizeCalendarPreparations([plan], [])?.[0].questions.map((item) => item.id)).toEqual(plan.questions.map((item) => item.id));
  expect(plan.questions[0].id).not.toBe(plan.questions[1].id);
});

it("rejects calendar content hidden in an older schema", () => {
  const version = { schemaVersion: 2, id: "hidden-calendar", investigationId: "investigation-calendar", ticker: "MSFT", createdAt: NOW,
    generation: 1, parentVersionIds: [], content: { ...emptyInvestigationContent(), calendarPreparations: [preparation()] } };
  expect(normalizeInvestigationVersion(version)).toBeNull();
});

it("retains ambiguous stored schedule bytes without choosing a duplicated date", () => {
  const storage = memory(), plan = preparation();
  const version = { schemaVersion: 3, id: "ambiguous-calendar", investigationId: "investigation-calendar", ticker: "MSFT", createdAt: NOW,
    generation: 1, parentVersionIds: [], content: { ...emptyInvestigationContent(), calendarPreparations: [plan] } };
  const raw = JSON.stringify(version).replace('"date":"2026-08-14"', '"date":"2026-08-14","date":"2026-08-17"');
  storage.setItem(INVESTIGATION_VERSION_PREFIX + version.id, raw);
  const store = createInvestigationStore(() => storage);
  expect(store.getState().versions[version.id]).toBeUndefined();
  expect(storage.getItem(INVESTIGATION_VERSION_PREFIX + version.id)).toBe(raw);
});

it("labels a retained live schedule as calendar context without turning it into filing evidence", () => {
  const data = schedule(); data.is_synthetic = false;
  const content = { ...emptyInvestigationContent(), calendarPreparations: [createCalendarPreparation(snapshotCalendarEvent("economic", data.economic[0], data)!)] };
  expect(investigationSourceLabel(content)).toBe("Saved calendar preparation");
});
