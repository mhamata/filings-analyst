import { test, expect, type BrowserContext, type Page } from "@playwright/test";
import { build } from "esbuild";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type * as Harness from "../tests/economicSourceAssets.harness";
import type { EconomicSourceCapture, EconomicSourceView } from "../src/features/research/economicSourceModels";

declare global { interface Window { economicSourceAssetsHarness: typeof Harness } }
interface Fixture { name: string; capture: EconomicSourceCapture; view: EconomicSourceView; body_base64: string }
const assets = (JSON.parse(readFileSync(new URL("../src/features/research/__fixtures__/economic-sources/cross-language-golden.json", import.meta.url), "utf8")) as { assets: Fixture[] }).assets;
const fixture = (name: string) => assets.find((value) => value.name === name)!;
const html = fixture("generated-unicode-html"), feed = fixture("generated-replacement-feed");
let bundle: string;

test.beforeAll(async () => {
  const result = await build({ entryPoints: [fileURLToPath(new URL("../tests/economicSourceAssets.harness.ts", import.meta.url))],
    bundle: true, write: false, format: "iife", globalName: "economicSourceAssetsHarness", target: "es2022" });
  bundle = result.outputFiles[0].text;
});
async function open(page: Page) {
  await page.goto("/economicSourceAssets-harness"); await page.addScriptTag({ content: bundle });
}
test.beforeEach(async ({ context, page }) => {
  await context.route("**/economicSourceAssets-harness", (route) => route.fulfill({ contentType: "text/html", body: "<!doctype html><title>Original asset service test</title>" }));
  await context.route("**/api/**", (route) => route.abort("blockedbyclient"));
  await open(page);
});
async function serve(context: BrowserContext, selected: Fixture[] = assets) {
  const requests: Array<{ path: string; method: string; data: string | null; referrer: string | undefined }> = [];
  await context.route("**/api/calendar/economic/sources/**", async (route) => {
    const request = route.request(), path = new URL(request.url()).pathname;
    requests.push({ path, method: request.method(), data: request.postData(), referrer: request.headers().referer });
    const source = selected.find((value) => path === `/api/calendar/economic/sources/${value.capture.capture_id}`
      || path === `/api/calendar/economic/sources/${value.capture.capture_id}/original`);
    if (!source) return route.fulfill({ status: 404, contentType: "application/json", body: "{}" });
    return path.endsWith("/original")
      ? route.fulfill({ contentType: "application/octet-stream", body: Buffer.from(source.body_base64, "base64") })
      : route.fulfill({ contentType: "application/json", body: JSON.stringify({ capture: source.capture, view: source.view }) });
  });
  return requests;
}
const save = (page: Page, selected = [html]) => page.evaluate((values) => window.economicSourceAssetsHarness.attemptSave(values), selected.map((value) => value.capture));
const read = (page: Page, selected = html) => page.evaluate((value) => window.economicSourceAssetsHarness.attemptRead(value), selected.capture);
const counts = (page: Page) => page.evaluate(() => window.economicSourceAssetsHarness.counts());

test("retains exact cross-language originals and reopens all of them after reload with the API unavailable", async ({ context, page }) => {
  const requests = await serve(context);
  expect(await save(page, assets)).toEqual({ status: "saved" });
  expect(requests).toHaveLength(assets.length * 2);
  expect(requests.every((request) => request.method === "GET" && !request.data && !request.referrer)).toBe(true);
  await context.route("**/api/**", (route) => route.abort("blockedbyclient"));
  await open(page);
  for (const source of assets) expect(await read(page, source)).toEqual({ status: "read", capture: source.capture, view: source.view, body_base64: source.body_base64 });
  expect(await counts(page)).toEqual({ bodies: assets.length, views: assets.length, captures: assets.length });
  expect(await page.evaluate(() => localStorage.length)).toBe(0);
});

test("local missing reads never request an API or publisher source", async ({ context, page }) => {
  const requests = await serve(context);
  expect(await read(page)).toEqual({ status: "missing" }); expect(requests).toEqual([]);
});

test("repeated observations keep separate identities while exact retries deduplicate their shared bytes", async ({ context, page }) => {
  const other = structuredClone(html);
  other.capture = await page.evaluate((value) => window.economicSourceAssetsHarness.differentCapture(value as EconomicSourceCapture, 2), html.capture) as typeof other.capture;
  const requests = await serve(context, [html, other]);
  expect(await save(page, [html, other])).toEqual({ status: "saved" });
  expect(await save(page, [html, other])).toEqual({ status: "saved" });
  expect(await counts(page)).toEqual({ bodies: 1, views: 1, captures: 2 });
  expect(requests).toHaveLength(4);
  expect((await read(page, other)).capture?.source_url).toBe(html.capture.source_url);
});

test("two distinct original bodies at one mutable URL reopen their exact earlier and later vintages", async ({ context, page }) => {
  const other = await page.evaluate(async (first) => {
    const body = new TextEncoder().encode("\uFEFF<html><body>Generated second-vintage table.\nFootnote two: 原本 🦉.</body></html>");
    const view = { kind: "text" as const, pages: ["Generated second-vintage table.\nFootnote two: 原本 🦉."] };
    const hash = async (bytes: Uint8Array) => Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", new Uint8Array(bytes))),
      (value) => value.toString(16).padStart(2, "0")).join("");
    const later = new Date(Date.parse(first.capture.retrieved_at) + 60_000).toISOString()
      .replace(/(\.\d{3})Z$/, (_match, fraction: string) => fraction === ".000" ? "Z" : `${fraction}000Z`);
    const fields = { ...first.capture, release_id: "generated-second-vintage", parser_id: "generated-vintage-html-v1",
      retrieved_at: later, body_sha256: await hash(body), byte_length: body.byteLength,
      parsed_source_sha256: null, view_sha256: await hash(new TextEncoder().encode(window.economicSourceAssetsHarness.canonicalEconomicSourceJson(view))) };
    const { capture_id: _previous, ...unsigned } = fields;
    const capture = { ...unsigned, capture_id: await hash(new TextEncoder().encode(window.economicSourceAssetsHarness.canonicalEconomicSourceJson(unsigned))) };
    return { name: "generated-second-vintage", capture, view, body_base64: btoa(Array.from(body, (value) => String.fromCharCode(value)).join("")) };
  }, html);
  expect(other.capture.source_url).toBe(html.capture.source_url);
  expect(other.capture.body_sha256).not.toBe(html.capture.body_sha256);
  expect(other.capture.capture_id).not.toBe(html.capture.capture_id);
  expect(Date.parse(other.capture.retrieved_at)).toBeGreaterThan(Date.parse(html.capture.retrieved_at));
  await serve(context, [html, other]);
  expect(await save(page, [html, other])).toEqual({ status: "saved" });
  await context.route("**/api/**", (route) => route.abort("blockedbyclient")); await open(page);
  expect(await read(page, html)).toEqual({ status: "read", capture: html.capture, view: html.view, body_base64: html.body_base64 });
  expect(await read(page, other)).toEqual({ status: "read", capture: other.capture, view: other.view, body_base64: other.body_base64 });
  expect(await counts(page)).toEqual({ bodies: 2, views: 2, captures: 2 });
});

test("caller edits after an async save or read begins cannot change the source being verified", async ({ context, page }) => {
  await serve(context);
  const result = await page.evaluate(async (original) => {
    const requested = [structuredClone(original)];
    const saving = window.economicSourceAssetsHarness.attemptSave(requested);
    requested[0].release_id = "edited-after-click"; requested.splice(0);
    const saved = await saving;
    const readInput = structuredClone(original), reading = window.economicSourceAssetsHarness.attemptRead(readInput);
    readInput.source_url = "https://different.example/source";
    return { saved, reading: await reading };
  }, html.capture);
  expect(result.saved).toEqual({ status: "saved" }); expect(result.reading.capture).toEqual(html.capture);
});

test("caller mutation of a returned body or view cannot rewrite the retained original", async ({ context, page }) => {
  await serve(context); await save(page);
  await page.evaluate(async (capture) => {
    const asset = await window.economicSourceAssetsHarness.readEconomicSourceAsset(capture as EconomicSourceCapture);
    asset!.body[0] = 0; asset!.view.pages[0] = "changed"; asset!.capture.release_id = "changed";
  }, html.capture);
  expect(await read(page)).toEqual({ status: "read", capture: html.capture, view: html.view, body_base64: html.body_base64 });
});

for (const store of ["bodies", "views", "captures"] as const) {
  test(`corrupted ${store} remain untouched and cannot trigger an automatic repair fetch`, async ({ context, page }) => {
    const requests = await serve(context); await save(page);
    await page.evaluate(async ({ source, store }) => {
      const key = store === "bodies" ? source.body_sha256 : store === "views" ? source.view_sha256 : source.capture_id;
      await window.economicSourceAssetsHarness.tamper(store, key, store === "bodies" ? new Uint8Array(source.byte_length) : "altered original");
    }, { source: html.capture, store });
    expect((await read(page)).code).toBe("integrity"); expect((await save(page)).code).toBe("integrity");
    expect(requests).toHaveLength(2); expect(await counts(page)).toEqual({ bodies: 1, views: 1, captures: 1 });
  });
}

test("missing objects return missing but an existing undefined body remains an integrity error", async ({ context, page }) => {
  await serve(context); await save(page);
  await page.evaluate((capture) => window.economicSourceAssetsHarness.tamper("bodies", capture.body_sha256, undefined, true), html.capture);
  expect(await read(page)).toEqual({ status: "missing" });
  await page.evaluate((capture) => window.economicSourceAssetsHarness.tamper("bodies", capture.body_sha256, undefined), html.capture);
  expect((await read(page)).code).toBe("integrity");
});

test("a quota abort leaves no partial set and a retry preserves already saved originals", async ({ context, page }) => {
  const pdf = fixture("generated-pdf"); await serve(context); await save(page, [pdf]);
  const failed = await page.evaluate(async (values) => {
    const original = IDBObjectStore.prototype.add;
    IDBObjectStore.prototype.add = function (value, key) {
      if (this.name === "views") throw new DOMException("Simulated quota failure", "QuotaExceededError");
      return original.call(this, value, key);
    };
    try { return await window.economicSourceAssetsHarness.attemptSave(values); }
    finally { IDBObjectStore.prototype.add = original; }
  }, [html.capture, feed.capture]);
  expect(failed.code).toBe("storage"); expect(await counts(page)).toEqual({ bodies: 1, views: 1, captures: 1 });
  expect((await read(page, pdf)).body_base64).toBe(pdf.body_base64);
  expect(await save(page, [html, feed])).toEqual({ status: "saved" });
  expect(await counts(page)).toEqual({ bodies: 3, views: 3, captures: 3 });
});

test("a lost commit acknowledgement stays unconfirmed and an exact retry reuses its saved files", async ({ context, page }) => {
  const requests = await serve(context);
  const result = await page.evaluate(async (capture) => {
    const original = IDBDatabase.prototype.transaction;
    IDBDatabase.prototype.transaction = function (...args: Parameters<typeof original>) {
      const transaction = original.apply(this, args);
      if (args[1] === "readwrite") Object.defineProperty(transaction, "oncomplete", { configurable: true, set: () => undefined });
      return transaction;
    };
    try { return await window.economicSourceAssetsHarness.attemptSave([capture]); }
    finally { IDBDatabase.prototype.transaction = original; }
  }, html.capture);
  expect(result.code).toBe("unconfirmed"); expect(await counts(page)).toEqual({ bodies: 1, views: 1, captures: 1 });
  expect(await save(page)).toEqual({ status: "saved" }); expect(requests).toHaveLength(2);
});

test("a readback failure never reports saved and its exact retry confirms the existing files", async ({ context, page }) => {
  const requests = await serve(context);
  const result = await page.evaluate(async (capture) => {
    const original = IDBDatabase.prototype.transaction; let committed = false;
    IDBDatabase.prototype.transaction = function (...args: Parameters<typeof original>) {
      if (committed && args[1] === "readonly") throw new DOMException("Readback unavailable", "UnknownError");
      const transaction = original.apply(this, args);
      if (args[1] === "readwrite") transaction.addEventListener("complete", () => { committed = true; });
      return transaction;
    };
    try { return await window.economicSourceAssetsHarness.attemptSave([capture]); }
    finally { IDBDatabase.prototype.transaction = original; }
  }, html.capture);
  expect(result.code).toBe("unconfirmed"); expect(await save(page)).toEqual({ status: "saved" });
  expect(requests).toHaveLength(2);
});

test("two tabs can save overlapping sets without losing or replacing any original", async ({ context, page }) => {
  await serve(context); const second = await context.newPage(); await open(second);
  const results = await Promise.all([save(page, [html, feed]), save(second, [html, fixture("generated-pdf")])]);
  expect(results).toEqual([{ status: "saved" }, { status: "saved" }]);
  expect(await counts(page)).toEqual({ bodies: 3, views: 3, captures: 3 });
});

test("duplicate decoded API fields fail closed before downloading an original", async ({ context, page }) => {
  const requests = await serve(context);
  await context.route(`**/sources/${html.capture.capture_id}`, (route) => route.fulfill({ contentType: "application/json",
    body: `{"capture":${JSON.stringify(html.capture)},"\\u0063apture":${JSON.stringify(html.capture)},"view":${JSON.stringify(html.view)}}` }));
  expect((await save(page)).code).toBe("integrity"); expect(requests).toEqual([]);
  expect(await counts(page)).toEqual({ bodies: 0, views: 0, captures: 0 });
});

test("wrong response ownership cannot borrow a valid original from another capture", async ({ context, page }) => {
  const requests = await serve(context);
  await context.route(`**/sources/${html.capture.capture_id}`, (route) => route.fulfill({ contentType: "application/json",
    body: JSON.stringify({ capture: feed.capture, view: feed.view }) }));
  expect((await save(page)).code).toBe("integrity"); expect(requests).toEqual([]);
});

test("decoded stream limits hold despite a misleading short content-length header", async ({ page }) => {
  const result = await page.evaluate(async (source) => {
    const original = window.fetch; let cancelled = false;
    window.fetch = async (path) => String(path).endsWith("/original")
      ? new Response(new ReadableStream<Uint8Array>({ start(controller) { controller.enqueue(new Uint8Array(source.capture.byte_length + 1)); },
        cancel() { cancelled = true; } }), { headers: { "content-type": "application/octet-stream", "content-length": "1" } })
      : new Response(JSON.stringify({ capture: source.capture, view: source.view }), { headers: { "content-type": "application/json" } });
    try { const saved = await window.economicSourceAssetsHarness.attemptSave([source.capture]); return { saved, cancelled }; }
    finally { window.fetch = original; }
  }, html);
  expect(result.saved.code).toBe("integrity"); expect(result.cancelled).toBe(true);
  expect(await counts(page)).toEqual({ bodies: 0, views: 0, captures: 0 });
});

test("invalid UTF-8 metadata is rejected instead of silently replacing original characters", async ({ page }) => {
  const result = await page.evaluate(async (capture) => {
    const original = window.fetch;
    window.fetch = async () => new Response(new Uint8Array([0xff]), { headers: { "content-type": "application/json" } });
    try { return await window.economicSourceAssetsHarness.attemptSave([capture]); } finally { window.fetch = original; }
  }, html.capture);
  expect(result.code).toBe("integrity");
});

test("a stalled archive fetch times out without leaving partial objects", async ({ page }) => {
  const result = await page.evaluate(async (capture) => {
    const original = window.fetch; window.fetch = () => new Promise(() => undefined);
    try { return await window.economicSourceAssetsHarness.attemptSave([capture]); } finally { window.fetch = original; }
  }, html.capture);
  expect(result.code).toBe("network"); expect(await counts(page)).toEqual({ bodies: 0, views: 0, captures: 0 });
});

test("identical repeated references do not consume the distinct-source limit", async ({ context, page }) => {
  const requests = await serve(context);
  expect(await save(page, Array.from({ length: 129 }, () => html))).toEqual({ status: "saved" });
  expect(requests).toHaveLength(2);
});

test("too many distinct sources and oversized sets fail before network or partial writes", async ({ context, page }) => {
  const requests = await serve(context);
  const result = await page.evaluate(async (capture) => {
    const many = await Promise.all(Array.from({ length: 129 }, (_, index) => window.economicSourceAssetsHarness.differentCapture(capture as EconomicSourceCapture, index)));
    const large = await Promise.all(Array.from({ length: 13 }, (_, index) => window.economicSourceAssetsHarness.differentCapture(capture as EconomicSourceCapture, index, true)));
    return [await window.economicSourceAssetsHarness.attemptSave(many), await window.economicSourceAssetsHarness.attemptSave(large)];
  }, html.capture);
  expect(result.map((value) => value.code)).toEqual(["storage", "storage"]); expect(requests).toEqual([]);
});

test("the local capture ceiling aborts the whole requested set without evicting existing records", async ({ context, page }) => {
  await serve(context); await read(page);
  await page.evaluate(async () => {
    const request = indexedDB.open(window.economicSourceAssetsHarness.ECONOMIC_SOURCE_DATABASE_NAME, 1);
    const database = await new Promise<IDBDatabase>((resolve) => { request.onsuccess = () => resolve(request.result); });
    const transaction = database.transaction("captures", "readwrite");
    for (let index = 0; index < 5000; index++) transaction.objectStore("captures").add("Reserved recovery record", index.toString(16).padStart(64, "0"));
    await new Promise<void>((resolve) => { transaction.oncomplete = () => resolve(); }); database.close();
  });
  expect((await save(page)).code).toBe("storage"); expect(await counts(page)).toEqual({ bodies: 0, views: 0, captures: 5000 });
});

test("an unsupported future browser database is preserved and cannot be reset by a read", async ({ page }) => {
  await page.evaluate(async () => {
    const request = indexedDB.open(window.economicSourceAssetsHarness.ECONOMIC_SOURCE_DATABASE_NAME, 2);
    request.onupgradeneeded = () => request.result.createObjectStore("future-records");
    await new Promise<void>((resolve) => { request.onsuccess = () => { request.result.close(); resolve(); }; });
  });
  expect((await read(page)).code).toBe("integrity");
  expect(await page.evaluate(async () => (await indexedDB.databases()).map((item) => item.version))).toEqual([2]);
});

test("a blocked connection fails explicitly and its late open cannot change the database", async ({ page }) => {
  await read(page);
  const result = await page.evaluate(async (capture) => {
    const factory = indexedDB, original = factory.open.bind(factory), heldRequest = original(window.economicSourceAssetsHarness.ECONOMIC_SOURCE_DATABASE_NAME, 1);
    const held = await new Promise<IDBDatabase>((resolve) => { heldRequest.onsuccess = () => resolve(heldRequest.result); });
    factory.open = ((name: string) => original(name, 2)) as typeof factory.open;
    try { return await window.economicSourceAssetsHarness.attemptRead(capture); }
    finally { factory.open = original; held.close(); }
  }, html.capture);
  expect(result.code).toBe("storage");
  await expect.poll(() => page.evaluate(async () => (await indexedDB.databases()).map((item) => item.version))).toEqual([1]);
});

test.describe("offline original-source import", () => {
  test("exports locally read originals into a separate browser context with both FOMC owners and no source API", async ({ browser, context, page }) => {
    const selected = [fixture("generated-fomc-primary"), fixture("generated-fomc-comparison"), fixture("retained-michigan-html")];
    await serve(context, selected); expect(await save(page, selected)).toEqual({ status: "saved" });
    const exported = await Promise.all(selected.map((source) => read(page, source)));
    const destination = await browser.newContext({ baseURL: new URL(page.url()).origin });
    try {
      await destination.route("**/economicSourceAssets-harness", (route) => route.fulfill({ contentType: "text/html", body: "<!doctype html><title>Offline import destination</title>" }));
      let sourceRequests = 0;
      await destination.route("**/api/**", (route) => { sourceRequests++; return route.abort("blockedbyclient"); });
      const restored = await destination.newPage(); await open(restored);
      expect(await read(restored, selected[0])).toEqual({ status: "missing" });
      const result = await restored.evaluate(async (values) => window.economicSourceAssetsHarness.attemptImport(
        window.economicSourceAssetsHarness.fixtureAssets(values as Array<{ capture: EconomicSourceCapture; view: EconomicSourceView; body_base64: string }>)), exported);
      expect(result).toEqual({ status: "saved" }); await open(restored);
      for (const source of selected) expect(await read(restored, source)).toEqual({ status: "read", capture: source.capture, view: source.view, body_base64: source.body_base64 });
      expect(sourceRequests).toBe(0); expect(await counts(restored)).toEqual({ bodies: 3, views: 3, captures: 3 });
      expect(await restored.evaluate(() => localStorage.length)).toBe(0);
    } finally { await destination.close(); }
  });

  for (const change of ["body", "view", "capture"] as const) {
    test(`one altered ${change} rejects the entire imported set before any storage write`, async ({ page }) => {
      const result = await page.evaluate(async ({ sources, change }) => {
        const values = window.economicSourceAssetsHarness.fixtureAssets(sources);
        if (change === "body") values[1].body[0] ^= 1;
        if (change === "view") values[1].view.pages[0] += " altered";
        if (change === "capture") values[1].capture.release_id = "altered-owner";
        return window.economicSourceAssetsHarness.attemptImport(values);
      }, { sources: [html, feed], change });
      expect(result.code).toBe("integrity"); expect(await page.evaluate(() => indexedDB.databases())).toEqual([]);
    });
  }

  test("duplicate offline imports add nothing and cannot overwrite a corrupted existing original", async ({ page }) => {
    const results = await page.evaluate(async (sources) => {
      const values = window.economicSourceAssetsHarness.fixtureAssets(sources);
      const first = await window.economicSourceAssetsHarness.attemptImport(values);
      const second = await window.economicSourceAssetsHarness.attemptImport(values);
      await window.economicSourceAssetsHarness.tamper("bodies", values[0].capture.body_sha256, new Uint8Array(values[0].body.length));
      const third = await window.economicSourceAssetsHarness.attemptImport(values);
      const raw = await window.economicSourceAssetsHarness.raw("bodies", values[0].capture.body_sha256);
      return { first, second, third, corruptedBodyKept: raw instanceof Uint8Array && raw.every((byte) => byte === 0) };
    }, [html, feed]);
    expect(results.first).toEqual({ status: "saved" }); expect(results.second).toEqual({ status: "saved" });
    expect(results.third.code).toBe("integrity"); expect(results.corruptedBodyKept).toBe(true);
    expect(await counts(page)).toEqual({ bodies: 2, views: 2, captures: 2 });
  });

  test("quota abort preserves prior originals and leaves no partially imported set", async ({ page }) => {
    const pdf = fixture("generated-pdf");
    await page.evaluate((sources) => window.economicSourceAssetsHarness.attemptImport(window.economicSourceAssetsHarness.fixtureAssets(sources)), [pdf]);
    const result = await page.evaluate(async (sources) => {
      const original = IDBObjectStore.prototype.add;
      IDBObjectStore.prototype.add = function (value, key) {
        if (this.name === "views") throw new DOMException("Simulated import quota", "QuotaExceededError");
        return original.call(this, value, key);
      };
      try { return await window.economicSourceAssetsHarness.attemptImport(window.economicSourceAssetsHarness.fixtureAssets(sources)); }
      finally { IDBObjectStore.prototype.add = original; }
    }, [html, feed]);
    expect(result.code).toBe("storage"); expect(await counts(page)).toEqual({ bodies: 1, views: 1, captures: 1 });
    expect((await read(page, pdf)).body_base64).toBe(pdf.body_base64);
    expect(await page.evaluate((sources) => window.economicSourceAssetsHarness.attemptImport(window.economicSourceAssetsHarness.fixtureAssets(sources)), [html, feed])).toEqual({ status: "saved" });
  });

  test("lost import acknowledgement remains unconfirmed and exact offline retry confirms the existing set", async ({ page }) => {
    const result = await page.evaluate(async (sources) => {
      const original = IDBDatabase.prototype.transaction;
      IDBDatabase.prototype.transaction = function (...args: Parameters<typeof original>) {
        const transaction = original.apply(this, args);
        if (args[1] === "readwrite") Object.defineProperty(transaction, "oncomplete", { configurable: true, set: () => undefined });
        return transaction;
      };
      try { return await window.economicSourceAssetsHarness.attemptImport(window.economicSourceAssetsHarness.fixtureAssets(sources)); }
      finally { IDBDatabase.prototype.transaction = original; }
    }, [html, feed]);
    expect(result.code).toBe("unconfirmed"); expect(await counts(page)).toEqual({ bodies: 2, views: 2, captures: 2 });
    expect(await page.evaluate((sources) => window.economicSourceAssetsHarness.attemptImport(window.economicSourceAssetsHarness.fixtureAssets(sources)), [html, feed])).toEqual({ status: "saved" });
    expect(await counts(page)).toEqual({ bodies: 2, views: 2, captures: 2 });
  });

  test("input mutation after import starts cannot change any captured body view or owner", async ({ page }) => {
    const result = await page.evaluate(async (sources) => {
      const values = window.economicSourceAssetsHarness.fixtureAssets(sources);
      const importing = window.economicSourceAssetsHarness.attemptImport(values);
      for (const value of values) { value.body.fill(0); value.view.pages[0] = "Changed after click"; value.capture.release_id = "changed-owner"; }
      values.splice(0);
      return importing;
    }, [html, feed]);
    expect(result).toEqual({ status: "saved" });
    for (const source of [html, feed]) expect(await read(page, source)).toEqual({ status: "read", capture: source.capture, view: source.view, body_base64: source.body_base64 });
  });

  test("129 distinct small owners import offline in one transaction while 5001 fail without changing them", async ({ page }) => {
    const result = await page.evaluate(async (source) => {
      const original = IDBDatabase.prototype.transaction; let writes = 0;
      IDBDatabase.prototype.transaction = function (...args: Parameters<typeof original>) {
        if (args[1] === "readwrite") writes++; return original.apply(this, args);
      };
      const base = window.economicSourceAssetsHarness.fixtureAssets([source])[0];
      try {
        const captures = await Promise.all(Array.from({ length: 129 }, (_, index) => window.economicSourceAssetsHarness.differentCapture(base.capture, index)));
        const imported = await window.economicSourceAssetsHarness.attemptImport(captures.map((capture) => ({ ...base, capture })));
        const firstWrites = writes;
        const excessive = await Promise.all(Array.from({ length: 5001 }, (_, index) => window.economicSourceAssetsHarness.differentCapture(base.capture, index)));
        const rejected = await window.economicSourceAssetsHarness.attemptImport(excessive.map((capture) => ({ ...base, capture })));
        const reopened = await window.economicSourceAssetsHarness.attemptRead(captures[128]);
        return { imported, rejected, firstWrites, writes, reopened };
      } finally { IDBDatabase.prototype.transaction = original; }
    }, html);
    expect(result.imported).toEqual({ status: "saved" }); expect(result.firstWrites).toBe(1);
    expect(result.rejected.code).toBe("storage"); expect(result.writes).toBe(1);
    expect(result.reopened.body_base64).toBe(html.body_base64);
    expect(await counts(page)).toEqual({ bodies: 1, views: 1, captures: 129 });
  });

  test("conflicting shared-body lengths cannot bypass validation through deduplication", async ({ page }) => {
    const result = await page.evaluate(async (source) => {
      const first = window.economicSourceAssetsHarness.fixtureAssets([source])[0];
      const shortened = first.body.slice(0, -1);
      const different = await window.economicSourceAssetsHarness.differentCapture({ ...first.capture, byte_length: shortened.byteLength }, 2);
      return window.economicSourceAssetsHarness.attemptImport([first, { ...first, capture: different, body: shortened }]);
    }, html);
    expect(result.code).toBe("integrity"); expect(await page.evaluate(() => indexedDB.databases())).toEqual([]);
  });

  test("simultaneous offline imports preserve overlapping source sets without duplicate files", async ({ context, page }) => {
    const second = await context.newPage(); await open(second);
    const invoke = (target: Page, sources: Fixture[]) => target.evaluate((values) => window.economicSourceAssetsHarness.attemptImport(window.economicSourceAssetsHarness.fixtureAssets(values)), sources);
    expect(await Promise.all([invoke(page, [html, feed]), invoke(second, [feed, fixture("generated-pdf")])])).toEqual([{ status: "saved" }, { status: "saved" }]);
    expect(await counts(page)).toEqual({ bodies: 3, views: 3, captures: 3 });
  });
});
