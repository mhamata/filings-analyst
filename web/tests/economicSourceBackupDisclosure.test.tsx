import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { InvestigationTransfer } from "../src/features/research/InvestigationTransferPanel";
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { createInvestigationBackup, downloadInvestigationBackup, parseInvestigationBackup } from "../src/features/research/investigationTransfer";
import { investigationMarkdown } from "../src/features/research/investigationExport";
import { associateCalendarPublication, createCalendarPreparation } from "../src/features/research/calendarPreparation";
import { snapshotCalendarEvent } from "../src/features/research/calendarSnapshot";
import { hasEconomicOriginalReferences } from "../src/features/research/economicSourceReferences";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import type { InvestigationContent } from "../src/features/research/investigationModels";
import type { CalendarOut, EconomicEvent } from "../src/features/calendar/models";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";

let store: ReturnType<typeof createInvestigationStore>;
vi.mock("../src/features/research/investigationStore", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/investigationStore")>();
  return { ...original, useInvestigationStore: Object.assign(() => store(), { getState: () => store.getState() }) };
});
vi.mock("../src/features/research/investigationTransfer", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/investigationTransfer")>();
  return { ...original, downloadInvestigationBackup: vi.fn() };
});
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
type Location = "attachment" | "calendar";
// Assert the disclosure meaning independently of the product copy constant.
const researchOnly = /original economic source files and their extracted views are not included/i;
function memory(): Storage {
  const entries = new Map<string, string>();
  return { get length() { return entries.size; }, key: (index) => [...entries.keys()][index] ?? null,
    getItem: (key) => entries.get(key) ?? null, setItem: (key, value) => { entries.set(key, value); },
    removeItem: (key) => { entries.delete(key); }, clear: () => entries.clear() };
}
function seed(location: Location, legacy = false) {
  const fixture = golden.snapshots.find((item) => item.name === "generated-fomc")!;
  const economic = clone(legacy ? fixture.legacy : fixture.retained) as unknown as EconomicSnapshot;
  let initial: Partial<InvestigationContent>;
  if (location === "attachment") initial = { attachments: [{ id: "macro-reference", stance: "context", note: "Private analyst judgment", snapshot: { kind: "economic", economic } }] };
  else {
    const event: EconomicEvent = { id: "fomc-backup-event", date: "2026-07-29", time: null, title: "FOMC decision", agency: "Federal Reserve", topic: "rates", importance: "high", previous: null,
      description: "Explicitly synthetic source-disclosure fixture", source_url: "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", exposed_tickers: [] };
    const response: CalendarOut = { earnings: [], economic: [event], source: "Synthetic event fixture", availability: "healthy", is_synthetic: true, as_of: "2026-07-01", timezone: "America/New_York", message: "Test only" };
    const preparation = createCalendarPreparation(snapshotCalendarEvent("economic", event, response)!, "Will the policy evidence change my conclusion?");
    initial = { calendarPreparations: [associateCalendarPublication(preparation, { kind: "economic", economic }, "My explicit publication association")!] };
  }
  const id = store.getState().createInvestigation("MSFT", { title: "Policy preparation", question: "Private macro research question", ...initial })!;
  const versionId = store.getState().saveUpdate(id).versionId!;
  const investigationId = store.getState().drafts[id].investigationId;
  return { id, versionId, investigationId, backup: createInvestigationBackup(store.getState(), [investigationId]), economic };
}
function show() { render(<InvestigationTransfer />); fireEvent.click(screen.getByText("Back up or restore investigations")); }
async function importFile(text: string) {
  const file = new File([text], "earlier-backup.json", { type: "application/json" });
  Object.defineProperty(file, "text", { value: async () => text });
  await act(async () => { fireEvent.change(screen.getByLabelText("Investigation recovery file"), { target: { files: [file] } }); });
}
beforeEach(() => {
  localStorage.clear(); vi.clearAllMocks();
  // Every action uses one stable isolated store; no source endpoint or browser
  // asset layer is needed to determine that metadata lacks original files.
  const storage = memory(); store = createInvestigationStore(() => storage);
  vi.stubGlobal("fetch", vi.fn(() => { throw new Error("A research-only disclosure must not fetch sources"); }));
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

for (const location of ["attachment", "calendar"] as const) describe(`${location} economic original-file disclosure`, () => {
  it("retains all exact V1 record references while warning that the backup contains no source files", () => {
    const saved = seed(location), original = [store.getState().drafts[saved.id], store.getState().versions[saved.versionId]].sort((a, b) => a.id.localeCompare(b.id));
    expect([saved.backup.schemaVersion, saved.backup.records.map((item) => item.record), saved.backup.warnings,
      Object.keys(saved.backup).sort(), vi.mocked(fetch).mock.calls.length])
      .toEqual([1, original, [expect.stringMatching(researchOnly)], ["createdAt", "format", "id", "records", "schemaVersion", "scope", "warnings"], 0]);
  });

  it("requires explicitly labelled research-only preparation and download", () => {
    const saved = seed(location); show();
    fireEvent.click(within(screen.getByRole("group", { name: "Investigations to back up" })).getByRole("checkbox", { name: /MSFT · Policy preparation/ }));
    expect(screen.queryByRole("button", { name: "Prepare selected backup" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Prepare research-only backup" }));
    const review = screen.getByLabelText("Prepared backup review"); expect(review).toHaveTextContent(researchOnly);
    fireEvent.click(screen.getByRole("button", { name: "Download research-only backup" }));
    const downloaded = vi.mocked(downloadInvestigationBackup).mock.calls[0][0];
    expect([downloaded.records, downloaded.warnings, vi.mocked(fetch).mock.calls.length]).toEqual([saved.backup.records, [expect.stringMatching(researchOnly)], 0]);
  });

  it("derives the restore warning from actual references even when the imported warning was omitted", async () => {
    const saved = seed(location), imported = { ...saved.backup, warnings: [] };
    const records = imported.records.map((item) => item.record);
    const storage = memory(); store = createInvestigationStore(() => storage); show(); await importFile(JSON.stringify(imported));
    fireEvent.click(screen.getByRole("button", { name: "Preview selected restore" }));
    expect([screen.getByLabelText("Restore preview").textContent, storage.length]).toEqual([expect.stringMatching(researchOnly), 0]);
    fireEvent.click(screen.getByRole("button", { name: "Restore reviewed investigations" }));
    expect([[...Object.values(store.getState().drafts), ...Object.values(store.getState().versions)].sort((a, b) => a.id.localeCompare(b.id)),
      screen.getByLabelText("Restore preview").textContent, vi.mocked(fetch).mock.calls.length])
      .toEqual([records, expect.stringMatching(researchOnly), 0]);
  });

  it("exports the exact selected Markdown record and explicitly excludes binary originals and views", () => {
    const saved = seed(location), record = store.getState().versions[saved.versionId];
    const markdown = investigationMarkdown(record, "saved");
    expect([parseInvestigationBackup(markdown).records[0].record, markdown.includes("Separate original economic files and their extracted views are not embedded"),
      golden.assets.some((item) => markdown.includes(item.body_base64))]).toEqual([record, true, false]);
  });
});

it("does not relabel a selected legacy record because another investigation has original references", () => {
  seed("calendar"); const legacy = seed("attachment", true);
  const backup = createInvestigationBackup(store.getState(), [legacy.investigationId]);
  const oldRecord = store.getState().versions[legacy.versionId], markdown = investigationMarkdown(oldRecord, "saved");
  expect([backup.warnings, backup.records.map((item) => hasEconomicOriginalReferences(item.record.content)), parseInvestigationBackup(markdown).records[0].record,
    markdown.includes("Separate original economic files and their extracted views are not embedded")])
    .toEqual([[], [false, false], oldRecord, false]);
});
