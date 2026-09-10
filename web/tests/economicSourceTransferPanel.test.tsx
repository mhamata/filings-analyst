// @ts-expect-error The production project excludes Node typings; tests use its real WebCrypto provider.
import { webcrypto as nodeWebCrypto } from "node:crypto";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { InvestigationTransfer } from "../src/features/research/InvestigationTransferPanel";
import { createInvestigationStore } from "../src/features/research/investigationStore";
import { createInvestigationBackup, downloadInvestigationBackup, type InvestigationBackup } from "../src/features/research/investigationTransfer";
import * as portable from "../src/features/research/economicSourcePortable";
import type { EconomicSourceRestorePlan } from "../src/features/research/economicSourceRecovery";
import type { EconomicSourceRestoreReceiptSummary } from "../src/features/research/economicSourceRestoreReceipts";
import type { EconomicSourceAsset, EconomicSourceCapture } from "../src/features/research/economicSourceModels";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";

let store: ReturnType<typeof createInvestigationStore>;
const coordinator = vi.hoisted(() => ({ prepare: vi.fn(), restore: vi.fn(), resume: vi.fn(), assets: vi.fn(), list: vi.fn() }));
const sourceStorage = vi.hoisted(() => ({ read: vi.fn(), save: vi.fn() }));
vi.mock("../src/features/research/investigationStore", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/investigationStore")>();
  return { ...original, useInvestigationStore: Object.assign(() => store(), { getState: () => store.getState() }) };
});
vi.mock("../src/features/research/investigationTransfer", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/investigationTransfer")>();
  return { ...original, downloadInvestigationBackup: vi.fn() };
});
vi.mock("../src/features/research/economicSourcePortable", async (importOriginal) => {
  const original = await importOriginal<typeof import("../src/features/research/economicSourcePortable")>();
  return { ...original, prepareEconomicPortableBackup: vi.fn(), parseEconomicPortableBackup: vi.fn(original.parseEconomicPortableBackup) };
});
// Coordination writes and failures are controlled at the UI boundary. The
// format parser and original-source viewer still use real byte verification.
vi.mock("../src/features/research/economicSourceRecovery", () => ({
  prepareEconomicSourceRestore: coordinator.prepare, restoreEconomicSourcePlan: coordinator.restore,
  resumeEconomicSourceRestore: coordinator.resume, economicSourceRestorePreviewAssets: coordinator.assets,
}));
vi.mock("../src/features/research/economicSourceRestoreReceipts", () => ({ listEconomicSourceRestoreReceipts: coordinator.list }));
vi.mock("../src/features/research/economicSourceAssets", () => ({
  readEconomicSourceAsset: sourceStorage.read, saveEconomicSourceAssets: sourceStorage.save,
}));

const webcrypto = nodeWebCrypto as Crypto;
const network = vi.fn(), database = vi.fn(), objectUrl = vi.fn(), revokeUrl = vi.fn();
const planAssets = new WeakMap<EconomicSourceRestorePlan, EconomicSourceAsset[]>();
function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null, getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => { values.set(key, value); }, removeItem: (key) => { values.delete(key); }, clear: () => values.clear() };
}
function original(): EconomicSourceAsset {
  const value = golden.assets.find((item) => item.name === "retained-michigan-html")!;
  return { capture: structuredClone(value.capture) as EconomicSourceCapture,
    view: structuredClone(value.view) as EconomicSourceAsset["view"],
    body: Uint8Array.from(atob(value.body_base64), (character) => character.charCodeAt(0)) };
}
function economic(): EconomicSnapshot {
  return structuredClone(golden.snapshots.find((item) => item.name === "retained-michigan")!.retained) as unknown as EconomicSnapshot;
}
function seed(withCalendar = false, withoutOriginals = false) {
  const source = createInvestigationStore(() => memory);
  const saved = economic();
  if (withoutOriginals) delete saved.release.original_sources;
  const calendarPreparations = withCalendar ? [{
    id: "transfer-preparation", event: { schemaVersion: 1 as const, id: "transfer-event", savedAt: saved.savedAt, kind: "economic" as const,
      event: { id: "michigan-calendar", date: "2026-08-28", time: null, title: "Consumer sentiment", agency: "University of Michigan",
        importance: "high" as const, previous: null, description: "Generated schedule fixture", topic: "sentiment" as const,
        exposed_tickers: [], source_url: "https://www.sca.isr.umich.edu/" },
      provenance: { source: "Generated schedule fixture", availability: "healthy" as const, is_synthetic: true,
        message: "Fixture only", as_of: "2026-08-27", timezone: "America/New_York" } },
    questions: [], scheduleObservations: [], publications: [{ id: "transfer-publication", selectedAt: saved.savedAt,
      association: "client_association" as const, note: "My explicit later publication association", snapshot: { kind: "economic" as const, economic: saved } }],
  }] : undefined;
  const first = source.getState().createInvestigation("MSFT", { title: "Demand investigation", question: "Private demand question",
    attachments: [{ id: "economic-attachment", stance: "context", note: "My context", snapshot: { kind: "economic", economic: saved } }],
    ...(calendarPreparations ? { calendarPreparations } : {}) })!;
  if (!first) throw new Error("Invalid test investigation fixture");
  const version = source.getState().saveUpdate(first).versionId!;
  const second = source.getState().createInvestigation("AAPL", { title: "Other investigation", question: "Separate private question" })!;
  const ids = [source.getState().drafts[first].investigationId, source.getState().drafts[second].investigationId];
  return { source, first, second, version, ids, backup: createInvestigationBackup(source.getState(), ids) };
}
let memory: Storage;
async function bundleFor(backup: InvestigationBackup) {
  return portable.assembleEconomicPortableBackup(backup, [original()]);
}
async function makePlan(bundle: portable.EconomicPortableBackup, ids: string[]): Promise<EconomicSourceRestorePlan> {
  const metadata = { ...portable.economicPortableMetadata(bundle), records: bundle.records.filter((item) => ids.includes(item.record.investigationId)) };
  const assets = await portable.economicPortableAssets(bundle);
  const selectedAssets = assets.filter((asset) => metadata.records.some((item) => JSON.stringify(item.record.content).includes(asset.capture.capture_id)));
  const plan: EconomicSourceRestorePlan = { receipt: { schemaVersion: 1, id: `source-restore-${crypto.randomUUID()}`,
    createdAt: "2026-09-08T10:00:00.000Z", metadata, captureIds: selectedAssets.map((asset) => asset.capture.capture_id),
    metadataSha256: "a".repeat(64), assetSetSha256: "b".repeat(64), status: "pending", completedAt: null },
    preview: store.getState().previewRestore(metadata, ids) };
  planAssets.set(plan, selectedAssets); return plan;
}
function summary(plan: EconomicSourceRestorePlan): EconomicSourceRestoreReceiptSummary {
  const { metadata: _metadata, ...header } = plan.receipt; return header;
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((accept) => { resolve = accept; });
  return { promise, resolve };
}
function show() { const view = render(<InvestigationTransfer />); fireEvent.click(screen.getByText("Back up or restore investigations")); return view; }
function changeFile(text: string, name = "recovery.json", pending?: Promise<string>) {
  const file = new File([text], name, { type: "application/json" });
  Object.defineProperty(file, "text", { value: () => pending ?? Promise.resolve(text) });
  fireEvent.change(screen.getByLabelText("Investigation recovery file"), { target: { files: [file] } });
}
async function load(text: string, name = "recovery.json") {
  await act(async () => changeFile(text, name));
  await screen.findByRole("button", { name: "Preview selected restore" });
}
async function review() {
  fireEvent.click(screen.getByRole("button", { name: "Preview selected restore" }));
  return screen.findByRole("button", { name: "Restore reviewed investigations" });
}
function openEconomicDetails(scope: HTMLElement) {
  const queries = within(scope);
  fireEvent.click(queries.getByText(/Inspect record details/));
  fireEvent.click(queries.getAllByText("Question and embedded sources")[0]);
  fireEvent.click(queries.getAllByText("Inspect saved economic publication")[0]);
  return queries.getAllByRole("region", { name: "Retained original economic sources" })[0];
}

beforeEach(async () => {
  vi.clearAllMocks(); memory = memoryStorage(); const destination = memoryStorage(); store = createInvestigationStore(() => destination);
  vi.stubGlobal("crypto", webcrypto); vi.stubGlobal("fetch", network);
  vi.stubGlobal("indexedDB", { open: database });
  vi.stubGlobal("URL", class extends URL { static createObjectURL = objectUrl; static revokeObjectURL = revokeUrl; });
  objectUrl.mockReturnValue("blob:portable-research");
  network.mockRejectedValue(new Error("Unexpected source request")); database.mockImplementation(() => { throw new Error("Unexpected storage access"); });
  sourceStorage.read.mockRejectedValue(new Error("Unexpected original lookup")); sourceStorage.save.mockRejectedValue(new Error("Unexpected source retrieval"));
  const real = await vi.importActual<typeof import("../src/features/research/economicSourcePortable")>("../src/features/research/economicSourcePortable");
  vi.mocked(portable.parseEconomicPortableBackup).mockImplementation(real.parseEconomicPortableBackup);
  vi.mocked(portable.prepareEconomicPortableBackup).mockImplementation(bundleFor);
  coordinator.prepare.mockImplementation(makePlan);
  coordinator.restore.mockImplementation(async (plan: EconomicSourceRestorePlan, current: () => boolean) => {
    if (!current()) return { status: "review", recordsAdded: 0, duplicates: 0, message: "Selection changed" };
    return store.getState().restoreBackup(plan.preview);
  });
  coordinator.assets.mockImplementation((plan: EconomicSourceRestorePlan) => planAssets.get(plan)!);
  coordinator.list.mockResolvedValue([]);
});
afterEach(() => {
  expect([network.mock.calls, database.mock.calls, sourceStorage.read.mock.calls, sourceStorage.save.mock.calls]).toEqual([[], [], [], []]);
  cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals();
});

describe("complete-source transfer panel boundaries", () => {
  it("leaves interrupted-recovery discovery and original access explicit on mount", () => {
    show();
    expect(coordinator.list).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Review interrupted recoveries" })).toBeEnabled();
  });

  it("freezes selected research before awaiting originals and downloads a compact complete file", async () => {
    const records = seed(); store = records.source;
    const pending = deferred<portable.EconomicPortableBackup>();
    vi.mocked(portable.prepareEconomicPortableBackup).mockReturnValue(pending.promise);
    show(); fireEvent.click(screen.getByRole("checkbox", { name: /MSFT · Demand investigation/ }));
    fireEvent.click(screen.getByRole("button", { name: "Prepare backup with originals" }));
    expect(screen.getByRole("checkbox", { name: /AAPL · Other investigation/ })).toBeDisabled();
    const frozen = vi.mocked(portable.prepareEconomicPortableBackup).mock.calls[0][0];
    act(() => { store.getState().updateDraft(records.first, { question: "Edited during file preparation" }); });
    await act(async () => pending.resolve(await bundleFor(frozen)));
    await screen.findByRole("button", { name: "Download backup with originals" });
    const prepared = screen.getByLabelText("Prepared backup review");
    expect(prepared).toHaveTextContent("1 investigations · 2 records");
    expect(prepared).toHaveTextContent("1 unique original files");
    expect(prepared).toHaveTextContent("7,135 bytes of original files");
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    fireEvent.click(screen.getByRole("button", { name: "Download backup with originals" }));
    const blob = objectUrl.mock.calls[0][0] as Blob;
    const text = await new Promise<string>((resolve) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.readAsText(blob); });
    const downloaded = await portable.parseEconomicPortableBackup(text);
    expect([downloaded.schemaVersion, downloaded.records.find((item) => item.record.id === records.first)?.record.content.question, text]).toEqual([2, "Private demand question", JSON.stringify(downloaded)]);
    expect(prepared).toHaveTextContent(`${new TextEncoder().encode(text).byteLength.toLocaleString("en-US")} bytes encoded recovery file`);
  });

  it("keeps a failed complete backup separate from an explicitly chosen research-only fallback", async () => {
    const records = seed(); store = records.source;
    vi.mocked(portable.prepareEconomicPortableBackup).mockRejectedValue(new Error("A required exact original is unavailable."));
    show(); fireEvent.click(screen.getByRole("checkbox", { name: /MSFT · Demand investigation/ }));
    fireEvent.click(screen.getByRole("button", { name: "Prepare backup with originals" }));
    await screen.findByText("A required exact original is unavailable.");
    expect(screen.queryByLabelText("Prepared backup review")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Prepare research-only backup" }));
    fireEvent.click(screen.getByRole("button", { name: "Download research-only backup" }));
    expect(vi.mocked(downloadInvestigationBackup).mock.calls[0][0]).not.toHaveProperty("originals");
    expect(screen.getByLabelText("Prepared backup review")).toHaveTextContent("Separate original source files are not included");
  });

  it("invalidates a prepared complete file when the whole-investigation selection changes", async () => {
    const records = seed(); store = records.source; show();
    fireEvent.click(screen.getByRole("checkbox", { name: /MSFT · Demand investigation/ }));
    fireEvent.click(screen.getByRole("button", { name: "Prepare backup with originals" }));
    await screen.findByRole("button", { name: "Download backup with originals" });
    fireEvent.click(screen.getByRole("checkbox", { name: /AAPL · Other investigation/ }));
    expect(screen.queryByLabelText("Prepared backup review")).not.toBeInTheDocument();
  });

  it("rejects changed original bytes before offering any restore selection", async () => {
    const records = seed(), bundle = await bundleFor(records.backup);
    const altered = JSON.parse(JSON.stringify(bundle)) as portable.EconomicPortableBackup;
    altered.originals.bodies[0].base64 = `AAAA${altered.originals.bodies[0].base64.slice(4)}`;
    show(); await act(async () => changeFile(JSON.stringify(altered)));
    await screen.findByText(/original body's integrity could not be confirmed/);
    expect(screen.queryByRole("button", { name: "Preview selected restore" })).not.toBeInTheDocument();
    expect(coordinator.prepare).not.toHaveBeenCalled();
  });

  it("checks actual UTF-8 text size before version detection when file metadata understates it", async () => {
    show();
    const input = new File(["small declared body"], "oversized-text.json");
    Object.defineProperty(input, "text", { value: () => Promise.resolve("é".repeat(12_500_001)) });
    await act(async () => fireEvent.change(screen.getByLabelText("Investigation recovery file"), { target: { files: [input] } }));
    expect(screen.getByText(/exceeds the 25 MB recovery limit/)).toBeVisible();
    expect(portable.parseEconomicPortableBackup).not.toHaveBeenCalled();
  });

  it("discloses originals absent from older records even when a V2 file omits that warning", async () => {
    const records = seed(false, true);
    const complete = await portable.assembleEconomicPortableBackup(records.backup, []);
    const withoutWarnings = { ...complete, warnings: [] };
    show(); await load(JSON.stringify(withoutWarnings)); await review();
    expect(screen.getByLabelText("Restore preview")).toHaveTextContent("importing this file cannot add originals that were never recorded");
    expect(screen.getByLabelText("Restore preview")).toHaveTextContent("0 required original source references");
  });

  it("previews only the chosen whole investigation and opens its uploaded original before any restore", async () => {
    const records = seed(), bundle = await bundleFor(records.backup); show(); await load(JSON.stringify(bundle));
    fireEvent.click(within(screen.getByRole("group", { name: "Investigations to restore" })).getByRole("checkbox", { name: /AAPL · Other investigation/ }));
    await review();
    expect(coordinator.prepare.mock.calls[0][1]).toEqual([records.ids[0]]);
    expect(Object.keys(store.getState().drafts)).toHaveLength(0);
    const source = openEconomicDetails(screen.getByLabelText("Restore preview"));
    fireEvent.click(within(source).getByRole("button", { name: "Read retained original" }));
    await waitFor(() => expect(within(source).getByRole("status")).toHaveTextContent("Original verified in this recovery file"));
    expect(coordinator.restore).not.toHaveBeenCalled();
  });

  it("keeps direct and calendar originals inaccessible in a research-only preview", async () => {
    const records = seed(true); show(); await load(JSON.stringify(records.backup)); await review();
    const preview = screen.getByLabelText("Restore preview");
    const direct = openEconomicDetails(preview);
    expect(direct).toHaveTextContent("research-only recovery preview");
    fireEvent.click(within(preview).getAllByText("Inspect calendar preparation and review")[0]);
    fireEvent.click(within(preview).getAllByText(`Publication 1 · ${economic().release.title}`)[0]);
    expect(within(preview).queryByRole("button", { name: /Read retained original|Retrieve exact archived file/ })).not.toBeInTheDocument();
  });

  it("reads a calendar publication from the uploaded complete file before restoring research", async () => {
    const records = seed(true); show(); await load(JSON.stringify(await bundleFor(records.backup))); await review();
    const preview = screen.getByLabelText("Restore preview");
    fireEvent.click(within(preview).getByText(/Inspect record details/));
    fireEvent.click(within(preview).getAllByText("Inspect calendar preparation and review")[0]);
    const publication = within(preview).getAllByText(`Publication 1 · ${economic().release.title}`)[0];
    fireEvent.click(publication);
    const source = within(publication.closest("details")!).getByRole("region", { name: "Retained original economic sources" });
    fireEvent.click(within(source).getByRole("button", { name: "Read retained original" }));
    await waitFor(() => expect(within(source).getByRole("status")).toHaveTextContent("Original verified in this recovery file"));
    expect(Object.keys(store.getState().drafts)).toHaveLength(0);
  });

  it("does not resurrect a slow V2 verification after a newer research-only file is selected", async () => {
    const records = seed(), bundle = await bundleFor(records.backup), pending = deferred<portable.EconomicPortableBackup>();
    vi.mocked(portable.parseEconomicPortableBackup).mockReturnValueOnce(pending.promise);
    show(); await act(async () => changeFile(JSON.stringify(bundle), "slow-complete.json"));
    expect(screen.getByLabelText("Investigation recovery file")).toBeDisabled();
    await load(JSON.stringify(records.backup), "new-research-only.json");
    await act(async () => pending.resolve(bundle));
    await review();
    expect(screen.getByText("Selected file: new-research-only.json")).toBeVisible();
    expect(coordinator.prepare).not.toHaveBeenCalled();
  });

  it("invalidates the prepared original-source plan when investigation choices change", async () => {
    const records = seed(); show(); await load(JSON.stringify(await bundleFor(records.backup))); await review();
    fireEvent.click(within(screen.getByRole("group", { name: "Investigations to restore" })).getByRole("checkbox", { name: /AAPL · Other investigation/ }));
    expect(screen.queryByRole("button", { name: "Restore reviewed investigations" })).not.toBeInTheDocument();
    expect(Object.keys(store.getState().drafts)).toHaveLength(0);
  });

  it("keeps metadata unchanged after failed original import and retries the exact same reviewed plan", async () => {
    const records = seed();
    coordinator.restore.mockResolvedValueOnce({ status: "unconfirmed", message: "Original-file copy was not confirmed. Keep the backup and retry.", recordsAdded: 0, duplicates: 0 });
    show(); await load(JSON.stringify(await bundleFor(records.backup))); fireEvent.click(await review());
    await screen.findByRole("button", { name: "Retry reviewed restore" });
    expect(Object.keys(store.getState().drafts)).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Retry reviewed restore" }));
    await screen.findByText("Recovered selection");
    expect(coordinator.restore.mock.calls[0][0]).toBe(coordinator.restore.mock.calls[1][0]);
    expect(Object.keys(store.getState().drafts).sort()).toEqual([records.first, records.second].sort());
  });

  it("freezes file and selection controls while restoring and cancels further writes after unmount", async () => {
    const records = seed(), finish = deferred<void>();
    let remainedCurrent = true;
    coordinator.restore.mockImplementation(async (_plan, current: () => boolean) => {
      await finish.promise; remainedCurrent = current();
      return { status: "review", message: "Selection changed", recordsAdded: 0, duplicates: 0 };
    });
    const view = show(); await load(JSON.stringify(await bundleFor(records.backup))); fireEvent.click(await review());
    expect(screen.getByLabelText("Investigation recovery file")).toBeDisabled();
    expect(within(screen.getByRole("group", { name: "Investigations to restore" })).getAllByRole("checkbox").every((box) => box.matches(":disabled"))).toBe(true);
    view.unmount(); await act(async () => finish.resolve());
    expect([remainedCurrent, Object.keys(store.getState().drafts)]).toEqual([false, []]);
  });

  it("requires a fresh review and a separate action after a destination conflict", async () => {
    const records = seed();
    coordinator.restore.mockResolvedValueOnce({ status: "review", message: "Destination changed. Review again.", recordsAdded: 0, duplicates: 0 });
    show(); await load(JSON.stringify(await bundleFor(records.backup))); fireEvent.click(await review());
    await screen.findByText("Destination changed. Review again.");
    expect(screen.queryByRole("button", { name: "Restore reviewed investigations" })).not.toBeInTheDocument();
    await review();
    expect(coordinator.restore).toHaveBeenCalledTimes(1);
  });

  it("reviews a saved recovery after reload without writing or treating old completion as present availability", async () => {
    const records = seed(), plan = await makePlan(await bundleFor(records.backup), records.ids);
    const completed = { ...summary(plan), id: `source-restore-${crypto.randomUUID()}`, status: "complete" as const, completedAt: "2026-09-08T11:00:00.000Z" };
    coordinator.list.mockResolvedValue([summary(plan), completed]); coordinator.resume.mockResolvedValue(plan);
    show(); fireEvent.click(screen.getByRole("button", { name: "Review interrupted recoveries" }));
    fireEvent.click(await screen.findByRole("button", { name: `Review this recovery: ${plan.receipt.id}` }));
    await screen.findByRole("button", { name: "Restore reviewed investigations" });
    expect(screen.getByText(/historical acknowledgement does not prove/)).toBeVisible();
    expect(coordinator.resume).toHaveBeenCalledExactlyOnceWith(plan.receipt.id, undefined);
    const source = openEconomicDetails(screen.getByLabelText("Restore preview"));
    fireEvent.click(within(source).getByRole("button", { name: "Read retained original" }));
    await waitFor(() => expect(within(source).getByRole("status")).toHaveTextContent("Original verified for this saved recovery review"));
    act(() => { store.getState().createInvestigation("AAPL", { title: "Unrelated local update" }); });
    expect(coordinator.assets).toHaveBeenCalledTimes(1);
    expect(coordinator.restore).not.toHaveBeenCalled();
    expect(store.getState().drafts[records.first]).toBeUndefined();
  });

  it("keeps a missing saved-recovery original explicit and accepts its matching uploaded file only after review", async () => {
    const records = seed(), bundle = await bundleFor(records.backup), plan = await makePlan(bundle, records.ids);
    coordinator.list.mockResolvedValue([summary(plan)]);
    coordinator.resume.mockRejectedValueOnce(new Error("Some files are missing. Choose its original backup file, then review this same recovery again.")).mockResolvedValueOnce(plan);
    show(); fireEvent.click(screen.getByRole("button", { name: "Review interrupted recoveries" }));
    const name = `Review this recovery: ${plan.receipt.id}`;
    fireEvent.click(await screen.findByRole("button", { name }));
    await screen.findByText(/Some files are missing/);
    expect(screen.queryByRole("button", { name: "Restore reviewed investigations" })).not.toBeInTheDocument();
    await load(JSON.stringify(bundle)); fireEvent.click(screen.getByRole("button", { name }));
    await screen.findByRole("button", { name: "Restore reviewed investigations" });
    expect(coordinator.resume.mock.calls[1]).toEqual([plan.receipt.id, bundle]);
    const source = openEconomicDetails(screen.getByLabelText("Restore preview"));
    fireEvent.click(within(source).getByRole("button", { name: "Read retained original" }));
    await waitFor(() => expect(within(source).getByRole("status")).toHaveTextContent("Original verified in this recovery file"));
    expect(Object.keys(store.getState().drafts)).toHaveLength(0);
  });
});
