import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EconomicOriginalSources } from "../src/features/research/EconomicOriginalSources";
import { EconomicAttachment } from "../src/features/research/EconomicAttachment";
import { CalendarPreparationSection } from "../src/features/research/CalendarPreparationSection";
import { emptyInvestigationContent } from "../src/features/research/investigationModels";
import type { EconomicRelease } from "../src/features/economic-releases/models";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import type { EconomicSourceAsset, EconomicSourceCapture } from "../src/features/research/economicSourceModels";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";

const assets = vi.hoisted(() => ({ read: vi.fn(), save: vi.fn() }));
vi.mock("../src/features/research/economicSourceAssets", () => ({
  readEconomicSourceAsset: assets.read, saveEconomicSourceAssets: assets.save,
}));
const unexpectedFetch = vi.fn();
const objectUrl = vi.fn();
const revokeUrl = vi.fn();

function snapshot(name = "generated-gdp", legacy = false): EconomicSnapshot {
  const entry = golden.snapshots.find((value) => value.name === name)!;
  return structuredClone(legacy ? entry.legacy : entry.retained) as unknown as EconomicSnapshot;
}
function asset(name = "generated-unicode-html"): EconomicSourceAsset {
  const value = golden.assets.find((entry) => entry.name === name)!;
  return { capture: structuredClone(value.capture) as EconomicSourceCapture,
    view: structuredClone(value.view) as EconomicSourceAsset["view"],
    body: Uint8Array.from(atob(value.body_base64), (character) => character.charCodeAt(0)) };
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((accept, decline) => { resolve = accept; reject = decline; });
  return { promise, resolve, reject };
}
async function click(name: string, container?: HTMLElement) {
  await act(async () => fireEvent.click((container ? within(container) : screen).getByRole("button", { name })));
}

beforeEach(() => {
  vi.clearAllMocks();
  assets.read.mockResolvedValue(null);
  assets.save.mockResolvedValue(undefined);
  unexpectedFetch.mockRejectedValue(new Error("Unexpected network request"));
  objectUrl.mockReturnValue("blob:isolated-original");
  vi.stubGlobal("fetch", unexpectedFetch);
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL = objectUrl;
    static revokeObjectURL = revokeUrl;
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers(); });

describe("retained economic original-source viewer", () => {
  it("shows an older record without inventing files or checking the network", () => {
    render(<EconomicOriginalSources release={snapshot("generated-gdp", true).release} />);
    expect(screen.getByText(/Original files were not recorded with this older snapshot/)).toBeVisible();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect([assets.read.mock.calls, assets.save.mock.calls, unexpectedFetch.mock.calls]).toEqual([[], [], []]);
  });

  it("keeps saved archive references distinct from unchecked browser files on mount", () => {
    render(<EconomicOriginalSources release={snapshot().release} />);
    expect(screen.getByText(/1 of 1 required original files had archive references/)).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("Browser file not checked");
    expect(screen.queryByRole("button", { name: "Retrieve exact archived file" })).not.toBeInTheDocument();
    expect([assets.read.mock.calls, assets.save.mock.calls, unexpectedFetch.mock.calls]).toEqual([[], [], []]);
  });

  it("reads the exact local file only after an explicit action", async () => {
    const original = asset();
    assets.read.mockResolvedValue(original);
    render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    expect(assets.read).toHaveBeenCalledExactlyOnceWith(original.capture);
    expect(screen.getByRole("status")).toHaveTextContent("Original verified in this browser for this view");
    expect(screen.getByText((_, element) => element?.tagName === "PRE" && element.textContent === original.view.pages[0])).toBeVisible();
    expect([assets.save.mock.calls, unexpectedFetch.mock.calls]).toEqual([[], []]);
  });

  it("does not silently retrieve an archive file after a local miss", async () => {
    render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    expect(screen.getByRole("status")).toHaveTextContent("This original is not saved in this browser");
    expect(screen.getByRole("button", { name: "Retrieve exact archived file" })).toBeEnabled();
    expect([assets.save.mock.calls, unexpectedFetch.mock.calls]).toEqual([[], []]);
  });

  it("retrieves only the chosen immutable capture and confirms its local copy before opening", async () => {
    const original = asset();
    assets.read.mockResolvedValueOnce(null).mockResolvedValueOnce(original);
    render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    await click("Retrieve exact archived file");
    expect(assets.save).toHaveBeenCalledExactlyOnceWith([original.capture]);
    expect(assets.read.mock.calls).toEqual([[original.capture], [original.capture]]);
    expect(screen.getByRole("status")).toHaveTextContent("Original verified in this browser for this view");
  });

  it("does not claim a successful copy when the subsequent local read is still missing", async () => {
    render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    await click("Retrieve exact archived file");
    expect(screen.getByRole("status")).toHaveTextContent("The file copy could not be confirmed in this browser");
    expect(screen.queryByRole("button", { name: "Download retained original" })).not.toBeInTheDocument();
  });

  it("keeps an archive failure explicit and retries the same capture", async () => {
    const original = asset();
    assets.save.mockRejectedValueOnce({ code: "network" }).mockResolvedValueOnce(undefined);
    assets.read.mockResolvedValueOnce(null).mockResolvedValueOnce(original);
    render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    await click("Retrieve exact archived file");
    expect(screen.getByRole("status")).toHaveTextContent("No current publisher page was substituted");
    await click("Retrieve exact archived file");
    expect(assets.save.mock.calls).toEqual([[[original.capture]], [[original.capture]]]);
    expect(screen.getByRole("status")).toHaveTextContent("Original verified in this browser for this view");
  });

  it("keeps a local integrity failure separate from a missing file and permits a local retry", async () => {
    assets.read.mockRejectedValueOnce({ code: "integrity" }).mockResolvedValueOnce(asset());
    render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    expect(screen.getByRole("status")).toHaveTextContent("This file's integrity could not be confirmed");
    await click("Read retained original");
    expect(screen.getByRole("status")).toHaveTextContent("Original verified in this browser for this view");
    expect(assets.save).not.toHaveBeenCalled();
  });

  it("does not execute retained HTML or load embedded content in its literal text view", async () => {
    const original = asset();
    const inert = '<script>window.UNTRUSTED = true</script><img src="https://example.com/tracker" onerror="alert(1)"><iframe srcdoc="unsafe"></iframe>';
    // The mocked service supplies a literal extracted-text adversary. It is
    // not relabelled as the golden asset's original verified extracted view.
    original.view.pages = [inert];
    assets.read.mockResolvedValue(original);
    const { container } = render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    expect(screen.getByText(inert, { selector: "pre" })).toBeVisible();
    expect(container.querySelectorAll("script,img,iframe,object,embed")).toHaveLength(0);
    expect(unexpectedFetch).not.toHaveBeenCalled();
  });

  it("rejects a service response for a different capture instead of relabelling its text", async () => {
    assets.read.mockResolvedValue(asset("generated-fomc-primary"));
    render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    expect(screen.getByRole("status")).toHaveTextContent("integrity could not be confirmed");
    expect(screen.queryByText("GENERATED FOMC primary STATEMENT ONLY")).not.toBeInTheDocument();
  });

  it("downloads exact bytes with an inert MIME type and a fixed capture-based filename", async () => {
    const original = asset();
    assets.read.mockResolvedValue(original);
    let clicked: { href: string; download: string } | undefined;
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked = { href: this.href, download: this.download };
    });
    render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    vi.useFakeTimers();
    await click("Download retained original");
    const blob = objectUrl.mock.calls[0][0] as Blob;
    expect([blob.type, blob.size, clicked]).toEqual(["application/octet-stream", original.body.byteLength,
      { href: "blob:isolated-original", download: `economic-source-${original.capture.capture_id}.html` }]);
    await act(async () => vi.advanceTimersByTime(1000));
    expect(revokeUrl).toHaveBeenCalledExactlyOnceWith("blob:isolated-original");
    vi.useRealTimers();
    const downloaded = await new Promise<ArrayBuffer>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as ArrayBuffer);
      reader.readAsArrayBuffer(blob);
    });
    expect(new Uint8Array(downloaded)).toEqual(original.body);
  });

  it("labels a FOMC prior statement as its own source with its own supporting dependency", async () => {
    const selected = snapshot("generated-fomc");
    assets.read.mockResolvedValue(asset("generated-fomc-comparison"));
    render(<EconomicOriginalSources release={selected.release} />);
    const primary = screen.getByRole("article", { name: "Primary source 1" });
    const comparison = screen.getByRole("article", { name: "Comparison source 2" });
    fireEvent.click(within(comparison).getByText("Readings supported by this source"));
    expect(comparison).toHaveTextContent("Federal funds target range · Prior period");
    expect(within(primary).getByRole("link", { name: "Publisher's current source ↗" })).toHaveAttribute("href", selected.release.source_url);
    expect(within(comparison).getByRole("link", { name: "Publisher's current source ↗" })).toHaveAttribute("href", selected.release.readings[0].prior_period!.source_url!);
    await click("Read retained original", comparison);
    expect(assets.read).toHaveBeenCalledExactlyOnceWith(asset("generated-fomc-comparison").capture);
    expect(within(primary).getByRole("status")).toHaveTextContent("Browser file not checked");
  });

  it("shows an uncaptured comparison without offering a fabricated retrieval action", () => {
    const selected = snapshot("generated-fomc").release;
    selected.original_sources!.captures = selected.original_sources!.captures.slice(0, 1);
    selected.original_sources!.status = "partial";
    selected.original_sources!.reason = "The prior original was not captured.";
    render(<EconomicOriginalSources release={selected} />);
    expect(screen.getByText(/1 of 2 required original files had archive references/)).toBeVisible();
    const comparison = screen.getByRole("article", { name: "Comparison source 2" });
    expect(comparison).toHaveTextContent("No capture reference was saved for this source");
    expect(within(comparison).queryByRole("button")).not.toBeInTheDocument();
  });

  it("preserves feed-only meaning without claiming the linked full release was retained", () => {
    const capture = asset("generated-replacement-feed").capture;
    // Minimal synthetic CPI reading keeps this view test separate from any
    // assertion that the generated feed contains a full real publication.
    const release: EconomicRelease = {
      id: capture.release_id, family: "cpi", title: "Generated CPI feed fixture", published_at: "2026-08-12T11:51:16Z",
      publication_basis: "feed_entry", publication_precision: "timestamp", reference_period_label: "July (year not stated)",
      reference_period_start: null, reference_period_end: null, reference_period_basis: "reference_month", estimate_stage: "monthly_release",
      vintage: "feed_snapshot", vintage_note: "Generated feed fixture only", is_latest_release: true,
      readings: [{ id: "cpi_all_items_mom", label: "All items", value: null, unit: "percent", change_basis: "mom", seasonal_adjustment: "unspecified",
        prior_period: null, prior_estimate: null, source_excerpt: "Generated feed", reason: "No financial reading in this fixture" }],
      source_url: capture.source_url, retrieved_at: capture.retrieved_at, source_updated_at: capture.source_updated_at, notes: [],
      original_sources: { status: "retained", reason: null, required: [{ source_url: capture.source_url, role: capture.role, bindings: capture.bindings }], captures: [capture] },
    };
    render(<EconomicOriginalSources release={release} />);
    expect(screen.getByText(/Only the complete feed response was captured/)).toBeVisible();
    expect(screen.getByText(/linked full release is a separate publication and is not included/)).toBeVisible();
  });

  it("drops an earlier pending local result when a different source is selected", async () => {
    const pending = deferred<EconomicSourceAsset | null>();
    assets.read.mockReturnValue(pending.promise);
    const { rerender } = render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    rerender(<EconomicOriginalSources release={snapshot("retained-michigan").release} />);
    await act(async () => pending.resolve(asset()));
    expect(screen.getByRole("status")).toHaveTextContent("Browser file not checked");
    expect(screen.queryByText("Retained text view")).not.toBeInTheDocument();
    expect(assets.read).toHaveBeenCalledTimes(1);
  });

  it("does not start a stale reread after an earlier archive copy completes", async () => {
    const pending = deferred<void>();
    assets.save.mockReturnValue(pending.promise);
    const { rerender } = render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    await click("Retrieve exact archived file");
    rerender(<EconomicOriginalSources release={snapshot("retained-michigan").release} />);
    await act(async () => pending.resolve());
    expect([assets.read.mock.calls.length, assets.save.mock.calls.length]).toEqual([1, 1]);
    expect(screen.getByRole("status")).toHaveTextContent("Browser file not checked");
  });

  it("does not resume a pending copy after the viewer unmounts", async () => {
    const pending = deferred<void>();
    assets.save.mockReturnValue(pending.promise);
    const { unmount } = render(<EconomicOriginalSources release={snapshot().release} />);
    await click("Read retained original");
    await click("Retrieve exact archived file");
    unmount();
    await act(async () => pending.resolve());
    expect(assets.read).toHaveBeenCalledTimes(1);
  });

  it("keeps original access explicit in saved economic attachments", () => {
    render(<EconomicAttachment economic={snapshot("retained-michigan")} />);
    expect(screen.getByRole("region", { name: "Retained original economic sources" })).toBeVisible();
    expect(screen.getByText(/Publication date\/time not stated/)).toBeVisible();
    expect([assets.read.mock.calls, assets.save.mock.calls, unexpectedFetch.mock.calls]).toEqual([[], [], []]);
  });

  it("offers the same explicit original viewer inside a read-only calendar publication", () => {
    const economic = snapshot();
    const content = { ...emptyInvestigationContent(), calendarPreparations: [{
      id: "local-preparation", event: { schemaVersion: 1 as const, id: "local-event", savedAt: economic.savedAt, kind: "economic" as const,
        event: { id: "gdp-schedule", date: "2026-08-26", time: "08:30", title: "GDP", agency: "BEA", importance: "high" as const,
          previous: null, description: "Synthetic calendar fixture", topic: "growth" as const, exposed_tickers: [], source_url: "https://www.bea.gov/" },
        provenance: { source: "Synthetic schedule fixture", availability: "healthy" as const, is_synthetic: true, message: "Fixture only", as_of: "2026-08-25", timezone: "America/New_York" } },
      questions: [], scheduleObservations: [], publications: [{ id: "local-publication", selectedAt: economic.savedAt, association: "client_association" as const,
        note: "My explicit association", snapshot: { kind: "economic" as const, economic } }],
    }] };
    render(<CalendarPreparationSection content={content} />);
    fireEvent.click(screen.getByText(`Publication 1 · ${economic.release.title}`));
    expect(screen.getByRole("region", { name: "Retained original economic sources" })).toBeVisible();
    expect([assets.read.mock.calls, assets.save.mock.calls, unexpectedFetch.mock.calls]).toEqual([[], [], []]);
  });
});
