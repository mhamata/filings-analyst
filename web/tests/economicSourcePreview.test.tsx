// @ts-expect-error The production TypeScript project excludes Node typings; this test uses its real WebCrypto provider.
import { webcrypto as nodeWebCrypto } from "node:crypto";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EconomicOriginalSources, type EconomicOriginalAccess } from "../src/features/research/EconomicOriginalSources";
import { EconomicAttachment } from "../src/features/research/EconomicAttachment";
import { CalendarPreparationSection } from "../src/features/research/CalendarPreparationSection";
import { emptyInvestigationContent } from "../src/features/research/investigationModels";
import { canonicalEconomicSourceJson, type EconomicSourceAsset, type EconomicSourceCapture } from "../src/features/research/economicSourceModels";
import type { EconomicSnapshot } from "../src/features/research/economicSnapshot";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";

const storage = vi.hoisted(() => ({ read: vi.fn(), save: vi.fn() }));
vi.mock("../src/features/research/economicSourceAssets", () => ({
  readEconomicSourceAsset: storage.read, saveEconomicSourceAssets: storage.save,
}));
const fetchSource = vi.fn(), openDatabase = vi.fn(), objectUrl = vi.fn(), revokeUrl = vi.fn();
const webcrypto = nodeWebCrypto as Crypto;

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
const file = (...assets: EconomicSourceAsset[]): EconomicOriginalAccess => ({ kind: "file", assets });
const noFiles: EconomicOriginalAccess = { kind: "preview_without_files" };
const textVisible = (text: string) => screen.getByText((_, element) => element?.tagName === "PRE" && element.textContent === text);
async function read(container?: HTMLElement) {
  await act(async () => fireEvent.click((container ? within(container) : screen).getByRole("button", { name: "Read retained original" })));
}
async function ready(container?: HTMLElement) {
  await waitFor(() => expect((container ? within(container) : screen).getByRole("status")).toHaveTextContent("Original verified in this recovery file"));
}
async function digest(bytes: Uint8Array): Promise<string> {
  return Array.from(new Uint8Array(await webcrypto.subtle.digest("SHA-256", new Uint8Array(bytes))), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
function gateVerification() {
  let release!: () => void;
  const promise = new Promise<void>((resolve) => { release = resolve; });
  const realDigest = webcrypto.subtle.digest.bind(webcrypto.subtle);
  // Delay real WebCrypto, never replace the digest with an expected identity.
  vi.spyOn(webcrypto.subtle, "digest").mockImplementation(async (...args) => { await promise; return realDigest(...args); });
  return release;
}
function calendarContent(economic = snapshot()) {
  return { ...emptyInvestigationContent(), calendarPreparations: [{
    id: "preview-preparation", event: { schemaVersion: 1 as const, id: "preview-event", savedAt: economic.savedAt, kind: "economic" as const,
      event: { id: "gdp-schedule", date: "2026-08-26", time: "08:30", title: "GDP", agency: "BEA", importance: "high" as const,
        previous: null, description: "Synthetic calendar fixture", topic: "growth" as const, exposed_tickers: [], source_url: "https://www.bea.gov/" },
      provenance: { source: "Synthetic schedule fixture", availability: "healthy" as const, is_synthetic: true, message: "Fixture only", as_of: "2026-08-25", timezone: "America/New_York" } },
    questions: [], scheduleObservations: [], publications: [{ id: "preview-publication", selectedAt: economic.savedAt, association: "client_association" as const,
      note: "My explicit association", snapshot: { kind: "economic" as const, economic } }],
  }] };
}

beforeEach(() => {
  vi.clearAllMocks();
  storage.read.mockRejectedValue(new Error("Preview must not read browser sources"));
  storage.save.mockRejectedValue(new Error("Preview must not save or fetch sources"));
  fetchSource.mockRejectedValue(new Error("Preview must not fetch sources"));
  openDatabase.mockImplementation(() => { throw new Error("Preview must not open IndexedDB"); });
  objectUrl.mockReturnValue("blob:recovery-file-original");
  vi.stubGlobal("crypto", webcrypto);
  vi.stubGlobal("fetch", fetchSource);
  vi.stubGlobal("indexedDB", { open: openDatabase });
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL = objectUrl;
    static revokeObjectURL = revokeUrl;
  });
});
afterEach(() => {
  // Every preview journey, including failures and stale operations, must stay
  // inside the supplied recovery file. No archive or browser substitution.
  expect([storage.read.mock.calls, storage.save.mock.calls, openDatabase.mock.calls, fetchSource.mock.calls]).toEqual([[], [], [], []]);
  cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers();
});

describe("original sources in an uncommitted recovery preview", () => {
  it("does not open or label a recovery-file original as browser-saved on mount", () => {
    render(<EconomicOriginalSources release={snapshot().release} originalSourceAccess={file(asset())} />);
    expect(screen.getByRole("status")).toHaveTextContent("Recovery file original not opened");
    expect(screen.queryByText(/Original verified in this browser/)).not.toBeInTheDocument();
  });

  it.each([
    ["generated-gdp", "generated-unicode-html"],
    ["retained-michigan", "retained-michigan-html"],
  ])("verifies Python golden bytes and literal Unicode for %s using the recovery file only", async (snapshotName, assetName) => {
    const original = asset(assetName);
    render(<EconomicOriginalSources release={snapshot(snapshotName).release} originalSourceAccess={file(original)} />);
    await read(); await ready();
    expect(textVisible(original.view.pages[0])).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("This preview does not check or save browser copies");
    expect(screen.queryByRole("button", { name: "Retrieve exact archived file" })).not.toBeInTheDocument();
  });

  it("keeps a missing file explicit even when an unrelated valid original is supplied", async () => {
    render(<EconomicOriginalSources release={snapshot().release} originalSourceAccess={file(asset("generated-fomc-primary"))} />);
    await read();
    expect(screen.getByRole("status")).toHaveTextContent("Recovery file incomplete: this required original is not included");
    expect(screen.queryByRole("button", { name: "Retrieve exact archived file" })).not.toBeInTheDocument();
  });

  it.each(["body", "view", "manifest", "reference"])("rejects changed %s content rather than trusting its capture ID", async (changed) => {
    const original = asset(), release = snapshot().release;
    if (changed === "body") original.body[0] ^= 1;
    if (changed === "view") original.view.pages[0] += " Changed text";
    if (changed === "manifest") original.capture.retrieved_at = "2026-09-08T00:00:00Z";
    if (changed === "reference") release.original_sources!.captures[0].retrieved_at = "2026-09-08T00:00:00Z";
    render(<EconomicOriginalSources release={release} originalSourceAccess={file(original)} />);
    await read();
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("recovery file's original-source integrity could not be confirmed"));
    expect(screen.queryByRole("button", { name: /Download retained original|Retrieve exact archived file/ })).not.toBeInTheDocument();
  });

  it("rejects two competing files for the same source identity", async () => {
    const wrong = asset(); wrong.body[0] ^= 1;
    render(<EconomicOriginalSources release={snapshot().release} originalSourceAccess={file(asset(), wrong)} />);
    await read();
    expect(screen.getByRole("status")).toHaveTextContent("integrity could not be confirmed");
  });

  it("verifies a deliberately generated hostile text fixture and renders every tag inert", async () => {
    const original = asset(), release = snapshot().release;
    const literal = '<script>window.UNTRUSTED=true</script><img src="https://example.com/pixel"><iframe srcdoc="unsafe"></iframe>';
    // This is a newly generated, correctly signed local test fixture, not an
    // altered view presented under the historical Python golden identity.
    original.view.pages = [literal];
    original.capture.view_sha256 = await digest(new TextEncoder().encode(canonicalEconomicSourceJson(original.view)));
    const { capture_id: _oldIdentity, ...unsigned } = original.capture;
    original.capture.capture_id = await digest(new TextEncoder().encode(canonicalEconomicSourceJson(unsigned)));
    release.original_sources!.captures = [structuredClone(original.capture)];
    const { container } = render(<EconomicOriginalSources release={release} originalSourceAccess={file(original)} />);
    await read(); await ready();
    expect(textVisible(literal)).toBeVisible();
    expect(container.querySelectorAll("script,img,iframe,object,embed")).toHaveLength(0);
  });

  it("downloads exact recovery-file bytes as an inert attachment with a fixed filename", async () => {
    const original = asset();
    let clicked: { href: string; download: string } | undefined;
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked = { href: this.href, download: this.download };
    });
    render(<EconomicOriginalSources release={snapshot().release} originalSourceAccess={file(original)} />);
    await read(); await ready();
    fireEvent.click(screen.getByRole("button", { name: "Download retained original" }));
    const blob = objectUrl.mock.calls[0][0] as Blob;
    const downloaded = await new Promise<ArrayBuffer>((resolve) => {
      const reader = new FileReader(); reader.onload = () => resolve(reader.result as ArrayBuffer); reader.readAsArrayBuffer(blob);
    });
    expect({ type: blob.type, body: new Uint8Array(downloaded), clicked }).toEqual({ type: "application/octet-stream", body: original.body,
      clicked: { href: "blob:recovery-file-original", download: `economic-source-${original.capture.capture_id}.html` } });
  });

  it("requires the separate FOMC comparison original while leaving the primary readable", async () => {
    render(<EconomicOriginalSources release={snapshot("generated-fomc").release} originalSourceAccess={file(asset("generated-fomc-primary"))} />);
    const primary = screen.getByRole("article", { name: "Primary source 1" });
    const prior = screen.getByRole("article", { name: "Comparison source 2" });
    await read(primary); await ready(primary); await read(prior);
    expect(within(prior).getByRole("status")).toHaveTextContent("Recovery file incomplete");
    expect(within(primary).getByRole("status")).toHaveTextContent("Original verified in this recovery file");
  });

  it.each([false, true])("keeps a research-only preview without source actions when legacy is %s", (legacy) => {
    render(<EconomicOriginalSources release={snapshot("generated-gdp", legacy).release} originalSourceAccess={noFiles} />);
    expect(screen.getByText(/This is a research-only recovery preview/)).toBeVisible();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Publisher's current source ↗" })).toHaveAttribute("href", snapshot().release.source_url);
  });

  it("drops a pending read when the same capture is selected from a different recovery file", async () => {
    const releaseVerification = gateVerification();
    const release = snapshot().release;
    const { rerender } = render(<EconomicOriginalSources release={release} originalSourceAccess={file(asset())} />);
    await read();
    rerender(<EconomicOriginalSources release={release} originalSourceAccess={file()} />);
    await act(async () => releaseVerification());
    expect(screen.getByRole("status")).toHaveTextContent("Recovery file original not opened");
    expect(screen.queryByText("Retained text view")).not.toBeInTheDocument();
    await read();
    expect(screen.getByRole("status")).toHaveTextContent("Recovery file incomplete");
  });

  it("clears a verified result when the recovery file changes without changing the requested capture", async () => {
    const release = snapshot().release;
    const selectedFile = file(asset());
    const { rerender } = render(<EconomicOriginalSources release={release} originalSourceAccess={selectedFile} />);
    await read(); await ready();
    rerender(<EconomicOriginalSources release={release} originalSourceAccess={file()} />);
    expect(screen.queryByRole("button", { name: "Download retained original" })).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Recovery file original not opened");
    rerender(<EconomicOriginalSources release={release} originalSourceAccess={selectedFile} />);
    expect(screen.getByRole("status")).toHaveTextContent("Recovery file original not opened");
  });

  it("discards a pending file result when changing to research-only mode", async () => {
    const releaseVerification = gateVerification();
    const { rerender, unmount } = render(<EconomicOriginalSources release={snapshot().release} originalSourceAccess={file(asset())} />);
    await read();
    rerender(<EconomicOriginalSources release={snapshot().release} originalSourceAccess={noFiles} />);
    await act(async () => releaseVerification());
    expect(screen.queryByText("Retained text view")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    unmount();
  });

  it("keeps a pending verification harmless after its viewer unmounts", async () => {
    const releaseVerification = gateVerification();
    const { unmount, container } = render(<EconomicOriginalSources release={snapshot().release} originalSourceAccess={file(asset())} />);
    await read(); unmount();
    await act(async () => releaseVerification());
    expect(container).toBeEmptyDOMElement();
  });

  it("clears a verified file when switching to stored-research access without checking the browser", async () => {
    const release = snapshot().release;
    const { rerender } = render(<EconomicOriginalSources release={release} originalSourceAccess={file(asset())} />);
    await read(); await ready();
    rerender(<EconomicOriginalSources release={release} />);
    expect(screen.getByRole("status")).toHaveTextContent("Browser file not checked");
    expect(screen.queryByRole("button", { name: "Download retained original" })).not.toBeInTheDocument();
  });

  it("rechecks a changed complete source reference even when its capture ID was not changed", async () => {
    const selectedFile = file(asset()), release = snapshot().release;
    const { rerender } = render(<EconomicOriginalSources release={release} originalSourceAccess={selectedFile} />);
    await read(); await ready();
    const changed = structuredClone(release);
    changed.original_sources!.captures[0].retrieved_at = "2026-09-08T00:00:00Z";
    rerender(<EconomicOriginalSources release={changed} originalSourceAccess={selectedFile} />);
    expect(screen.getByRole("status")).toHaveTextContent("Recovery file original not opened");
    await read();
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("integrity could not be confirmed"));
  });

  it("allows an explicit file-only retry after a failed original is replaced with valid bytes", async () => {
    const release = snapshot().release, broken = asset(); broken.body[0] ^= 1;
    const { rerender } = render(<EconomicOriginalSources release={release} originalSourceAccess={file(broken)} />);
    await read();
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("integrity could not be confirmed"));
    rerender(<EconomicOriginalSources release={release} originalSourceAccess={file(asset())} />);
    await read(); await ready();
  });

  it("retains the copied source even if the caller edits its inputs while verification is pending", async () => {
    const original = asset(), expectedText = original.view.pages[0];
    const releaseVerification = gateVerification();
    render(<EconomicOriginalSources release={snapshot().release} originalSourceAccess={file(original)} />);
    await read();
    original.body.fill(0); original.view.pages[0] = "Changed after selection"; original.capture.release_id = "another-release";
    await act(async () => releaseVerification()); await ready();
    expect(textVisible(expectedText)).toBeVisible();
    expect(screen.queryByText("Changed after selection")).not.toBeInTheDocument();
  });

  it("forwards recovery-file access through an economic attachment", async () => {
    render(<EconomicAttachment economic={snapshot()} originalSourceAccess={file(asset())} />);
    await read(); await ready();
    expect(textVisible(asset().view.pages[0])).toBeVisible();
  });

  it("labels a resumed recovery separately and clears a prior uploaded-file verification", async () => {
    const originals = [asset()], release = snapshot().release;
    const { rerender } = render(<EconomicOriginalSources release={release} originalSourceAccess={{ kind: "file", assets: originals }} />);
    await read(); await ready();
    rerender(<EconomicOriginalSources release={release} originalSourceAccess={{ kind: "file", assets: originals, origin: "saved_recovery" }} />);
    expect(screen.getByRole("status")).toHaveTextContent("Saved recovery original not opened");
    await read();
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Original verified for this saved recovery review"));
    expect(screen.getByRole("status")).toHaveTextContent("loaded from retained browser recovery data");
    expect(screen.queryByText(/Original verified in this recovery file/)).not.toBeInTheDocument();
  });

  it.each(["file", "preview_without_files"] as const)("forwards %s access through a retained calendar publication", async (kind) => {
    render(<CalendarPreparationSection content={calendarContent()} originalSourceAccess={kind === "file" ? file(asset()) : noFiles} />);
    fireEvent.click(screen.getByText(`Publication 1 · ${snapshot().release.title}`));
    if (kind === "file") { await read(); await ready(); }
    else expect(screen.queryByRole("button", { name: "Read retained original" })).not.toBeInTheDocument();
  });
});
