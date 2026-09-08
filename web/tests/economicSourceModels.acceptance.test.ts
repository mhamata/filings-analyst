// @vitest-environment node
import { describe, expect, it } from "vitest";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";
import {
  canonicalEconomicSourceJson,
  normalizeEconomicSourceCapture,
  normalizeEconomicSourceView,
  validEconomicSourcePreservation,
  verifyEconomicSourceAsset,
  verifyEconomicSourceCapture,
} from "../src/features/research/economicSourceModels";
import { normalizeEconomicSnapshot, snapshotEconomicRelease } from "../src/features/research/economicSnapshot";
import type { EconomicSourceAsset } from "../src/features/research/economicSourceModels";
import type { EconomicRelease, EconomicReleasesOut } from "../src/features/economic-releases/models";

// Expected identities come from the Python archive, not a second invocation of
// the TypeScript validator. Generated documents never stand in for real sources.
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value));
const body = (value: string) => Uint8Array.from(atob(value), (character) => character.charCodeAt(0));
const asset = (name: string) => golden.assets.find((item) => item.name === name)!;
const pair = (name: string) => golden.snapshots.find((item) => item.name === name)!;
const unsigned = (value: Record<string, unknown>) => Object.fromEntries(Object.entries(value).filter(([key]) => key !== "capture_id"));
const verifyAsset = (value: unknown) => verifyEconomicSourceAsset(value as EconomicSourceAsset);
async function assetIsValid(value: unknown): Promise<boolean> {
  try { await verifyAsset(value); return true; } catch { return false; }
}
const releaseOf = (value: unknown) => value as EconomicRelease;
const preservation = (value: unknown, release: unknown) => validEconomicSourcePreservation(value, releaseOf(release));

function responseFor(snapshot: { release: unknown; provenance: unknown }): EconomicReleasesOut {
  return { ...(snapshot.provenance as object), releases: [snapshot.release] } as EconomicReleasesOut;
}

// WebCrypto is the real runtime implementation; no digest is mocked. Vitest's
// Node environment also keeps Uint8Array and TextEncoder in the same realm.
describe("independent Python-to-browser economic source acceptance", () => {
  it.each(golden.assets)("preserves the complete Python manifest, view and original bytes for $name", async (item) => {
    const capture = normalizeEconomicSourceCapture(item.capture);
    const view = normalizeEconomicSourceView(item.view);
    expect({ capture, view,
      unsigned: canonicalEconomicSourceJson(unsigned(item.capture)),
      viewJson: canonicalEconomicSourceJson(item.view),
      captureVerified: await verifyEconomicSourceCapture(item.capture),
      assetVerified: await verifyAsset({ capture: item.capture, view: item.view, body: body(item.body_base64) }),
    }).toEqual({ capture: item.capture, view: item.view, unsigned: item.unsigned_canonical_json,
      viewJson: item.view_canonical_json, captureVerified: item.capture, assetVerified: { capture: item.capture, view: item.view, body: body(item.body_base64) } });
  });

  it("uses Python code-point ordering and literal Unicode without changing source text", () => {
    expect(canonicalEconomicSourceJson(golden.unicode_canonical.value)).toBe(golden.unicode_canonical.canonical_json);
  });

  it("keeps decoded-feed and exact-body digests distinct", async () => {
    const item = asset("generated-replacement-feed");
    expect([item.capture.body_sha256 === item.capture.parsed_source_sha256,
      await assetIsValid({ capture: item.capture, view: item.view, body: body(item.body_base64) }),
      await assetIsValid({ capture: item.capture, view: item.view, body: new TextEncoder().encode(item.view.pages[0]) }),
    ]).toEqual([false, true, false]);
  });

  it.each([
    ["unknown owner field", { tenant_id: "another-company" }],
    ["string byte count", { byte_length: "300" }],
    ["fractional byte count", { byte_length: 1.5 }],
    ["zero byte count", { byte_length: 0 }],
    ["oversize byte count", { byte_length: 2_000_001 }],
    ["unsupported schema", { schema_version: 2 }],
    ["boolean schema", { schema_version: true }],
    ["duplicate dependencies", { bindings: ["readings.gdp", "readings.gdp"] }],
    ["unsorted dependencies", { bindings: ["readings.z", "readings.a"] }],
    ["unknown comparison path", { bindings: ["readings.gdp.prior_policy"] }],
    ["URL credentials", { source_url: "https://secret@example.org/source" }],
    ["URL fragment", { source_url: "https://example.org/source#table" }],
    ["URL backslash", { source_url: "https://example.org\\source" }],
    ["header injection", { source_content_type: "text/html\r\nInjected: true" }],
    ["header C1 control", { source_updated_at: "Monday\u0085header" }],
    ["malformed body digest", { body_sha256: "a".repeat(63) }],
    ["unsupported media", { media_type: "javascript" }],
    ["timezone-free clock", { retrieved_at: "2026-09-08T04:58:14.123456" }],
    ["invalid calendar day", { retrieved_at: "2026-02-30T04:58:14.123456Z" }],
    ["noncanonical offset capture clock", { retrieved_at: "2026-09-08T00:58:14.123456-04:00" }],
  ])("rejects %s instead of repairing a supplied immutable manifest", (_name, changes) => {
    expect(normalizeEconomicSourceCapture({ ...asset("generated-unicode-html").capture, ...changes })).toBeNull();
  });

  it("does not read an accessor or silently discard nonenumerable fields", () => {
    let reads = 0;
    const getter = { ...asset("generated-unicode-html").capture };
    Object.defineProperty(getter, "source_url", { enumerable: true, get: () => { reads += 1; return "https://example.org/"; } });
    const hidden = { ...asset("generated-unicode-html").capture };
    Object.defineProperty(hidden, "secret", { value: "hidden" });
    expect([normalizeEconomicSourceCapture(getter), normalizeEconomicSourceCapture(hidden), reads]).toEqual([null, null, 0]);
  });

  it("rejects sparse or annotated dependency arrays without changing their contents", () => {
    const sparse = new Array(2); sparse[1] = "readings.gdp";
    const annotated = Object.assign(["readings.gdp"], { provenance: "unrepresented" });
    expect([sparse, annotated].map((bindings) => normalizeEconomicSourceCapture({ ...asset("generated-unicode-html").capture, bindings }))).toEqual([null, null]);
  });

  it.each([
    ["missing pages", { kind: "text", pages: [] }],
    ["extra text page", { kind: "text", pages: ["one", "two"] }],
    ["extra view fields", { kind: "text", pages: ["one"], html: "<script>run()</script>" }],
    ["unsupported rendition", { kind: "html", pages: ["one"] }],
    ["too many PDF pages", { kind: "pdf_pages", pages: Array.from({ length: 46 }, () => "page") }],
  ])("rejects a %s view instead of rendering or dropping unsupported content", (_name, view) => {
    expect(normalizeEconomicSourceView(view)).toBeNull();
  });

  it("counts the backend's Unicode characters without halving its supported PDF text allowance", () => {
    const view = { kind: "pdf_pages", pages: ["😀".repeat(210_000)] };
    expect(normalizeEconomicSourceView(view)).toEqual(view);
  });

  it.each(["body_sha256", "view_sha256", "release_id", "parser_id", "source_url", "retrieved_at"])("rejects a well-shaped changed %s against the original capture identity", async (field) => {
    const item = asset("generated-unicode-html");
    const values: Record<string, string> = { body_sha256: "0".repeat(64), view_sha256: "1".repeat(64),
      release_id: "another-release", parser_id: "other-parser", source_url: "https://example.org/other", retrieved_at: "2026-09-08T04:58:14.123457Z" };
    await expect(verifyEconomicSourceCapture({ ...item.capture, [field]: values[field] })).rejects.toThrow();
  });

  it("rejects changed or truncated original bytes and a changed view even when source text looks similar", async () => {
    const item = asset("generated-unicode-html"); const original = body(item.body_base64);
    const changed = original.slice(); changed[changed.length - 1] ^= 1;
    const changedView = { ...item.view, pages: [item.view.pages[0].replace("0.0 percent", "0.1 percent")] };
    expect(await Promise.all([
      assetIsValid({ capture: item.capture, view: item.view, body: changed }),
      assetIsValid({ capture: item.capture, view: item.view, body: original.slice(3) }),
      assetIsValid({ capture: item.capture, view: changedView, body: original }),
      assetIsValid({ capture: item.capture, view: asset("generated-pdf").view, body: original }),
    ])).toEqual([false, false, false, false]);
  });

  it("verifies and returns the original copied inputs even if the caller changes them while hashing", async () => {
    const item = clone(asset("generated-unicode-html"));
    const input = { capture: item.capture, view: item.view, body: body(item.body_base64) };
    const expected = { capture: clone(input.capture), view: clone(input.view), body: input.body.slice() };
    const pending = verifyAsset(input);
    input.capture.release_id = "changed-during-verification";
    input.view.pages[0] = "changed-during-verification";
    input.body.fill(0);
    expect(await pending).toEqual(expected);
  });

  it("rejects a self-consistently hashed non-PDF body under a PDF identity", async () => {
    const item = clone(asset("generated-pdf"));
    const original = body(item.body_base64); original[0] = 0;
    const digest = async (bytes: Uint8Array) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new Uint8Array(bytes))))
      .map((byte) => byte.toString(16).padStart(2, "0")).join("");
    item.capture.body_sha256 = await digest(original);
    item.capture.capture_id = await digest(new TextEncoder().encode(canonicalEconomicSourceJson(unsigned(item.capture))));
    expect([await verifyEconomicSourceCapture(item.capture),
      await assetIsValid({ capture: item.capture, view: item.view, body: original }),
    ]).toEqual([item.capture, false]);
  });

  it("keeps the complete FOMC primary and prior source graph with separate clocks and bindings", () => {
    const item = pair("generated-fomc").retained;
    const sources = item.release.original_sources;
    expect([preservation(sources, item.release), sources.required.length,
      sources.captures.map((capture) => [capture.role, capture.bindings, capture.retrieved_at]),
    ]).toEqual([true, 2, [
      ["primary", ["readings.federal_funds_target_range"], "2026-09-08T04:58:14.123456Z"],
      ["comparison", ["readings.federal_funds_target_range.prior_period"], "2026-09-07T18:27:04.987654Z"],
    ]]);
  });

  it.each(["missing prior", "borrowed primary", "duplicate capture", "omitted requirement", "wrong release", "wrong family", "wrong primary clock", "wrong prior binding", "hidden dependency"])("rejects FOMC completeness with %s", (change) => {
    const item = clone(pair("generated-fomc").retained);
    const sources = item.release.original_sources;
    if (change === "missing prior") sources.captures.pop();
    if (change === "borrowed primary") sources.captures[1] = clone(sources.captures[0]);
    if (change === "duplicate capture") (sources.captures as Array<(typeof sources.captures)[number]>).push(clone(sources.captures[1]));
    if (change === "omitted requirement") { sources.captures.pop(); sources.required.pop(); }
    if (change === "wrong release") item.release.id = "other-release";
    if (change === "wrong family") item.release.family = "gdp";
    if (change === "wrong primary clock") item.release.retrieved_at = "2026-09-08T04:58:14.123457Z";
    if (change === "wrong prior binding") sources.captures[1].bindings = ["readings.federal_funds_target_range.prior_estimate"];
    if (change === "hidden dependency") item.release.readings[0].prior_period!.source_url = "https://www.federalreserve.gov/newsevents/pressreleases/monetary20260501a.htm";
    expect(preservation(sources, item.release)).toBe(false);
  });

  it("reports a missing prior as partial and an empty source set as unavailable only with an explanation", () => {
    const item = clone(pair("generated-fomc").retained);
    const partial = { ...item.release.original_sources, status: "partial", captures: item.release.original_sources.captures.slice(0, 1), reason: "Prior statement is missing." };
    const unavailable = { ...partial, status: "unavailable", captures: [] };
    expect([preservation(partial, item.release), preservation(unavailable, item.release),
      preservation({ ...partial, reason: null }, item.release), preservation({ ...unavailable, status: "retained" }, item.release),
    ]).toEqual([true, true, false, false]);
  });

  it("accepts an equivalent release timezone offset while preserving the six-digit captured instant", () => {
    const item = clone(pair("generated-gdp").retained);
    item.release.retrieved_at = "2026-09-08T00:58:14.123456-04:00";
    expect([preservation(item.release.original_sources, item.release), normalizeEconomicSnapshot(item)]).toEqual([true, item]);
  });

  it("cannot relabel the decoded parser hash as the original body hash", () => {
    const item = clone(pair("generated-gdp").retained);
    item.release.source_sha256 = item.release.original_sources.captures[0].body_sha256;
    expect(preservation(item.release.original_sources, item.release)).toBe(false);
  });

  it.each(golden.snapshots)("keeps all legacy and new $name snapshot fields exact without inventing originals", (item) => {
    const oldBytes = JSON.stringify(item.legacy);
    const legacy = normalizeEconomicSnapshot(item.legacy);
    const retained = normalizeEconomicSnapshot(item.retained);
    const { original_sources: _sources, ...financialFields } = item.retained.release;
    expect([JSON.stringify(legacy), retained, financialFields]).toEqual([oldBytes, item.retained, item.legacy.release]);
  });

  it("keeps explicit legacy null distinct from an absent original-source field", () => {
    const item = clone(pair("generated-gdp").legacy);
    const release = { ...item.release, original_sources: null };
    expect(normalizeEconomicSnapshot({ ...item, release })).toEqual({ ...item, release });
  });

  it("rejects unsupported or incomplete supplied source references in a saved snapshot", () => {
    const item = clone(pair("generated-fomc").retained);
    item.release.original_sources.captures.pop();
    expect(normalizeEconomicSnapshot(item)).toBeNull();
  });

  it("captures only the exact displayed source-bearing response and preserves synthetic ownership", () => {
    const item = pair("generated-fomc").retained;
    const response = responseFor(item);
    const saved = snapshotEconomicRelease(releaseOf(item.release), response);
    const stale = clone(item.release); stale.original_sources.captures[0].parser_id = "different-parser";
    expect([saved?.release, saved?.provenance, snapshotEconomicRelease(releaseOf(stale), response)]).toEqual([item.release, item.provenance, null]);
  });
});
