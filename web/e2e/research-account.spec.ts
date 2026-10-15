// W3 (Phase 7): saved research mirrors to a research account on the demo API
// (memory store, labelled not durable). Saving an update verifies the account
// copy; an interrupted account save shows "not confirmed" and an idempotent
// retry verifies it; a second browser context with no storage links with the
// recovery key and restores through the existing preview with byte-identical
// versions; a terminal layout and a note version are saved and restored/listed.
import { expect, test, type Page } from "@playwright/test";

import { openTerminal, run, setDensity, windowFor } from "./terminal-helpers";

const VERSION_PREFIX = "fa-investigation-update-v1:";

async function showResearch(page: Page) {
  await page.getByRole("tablist", { name: "Evidence pane", exact: true }).getByRole("tab", { name: "Notes & pins", exact: true }).click();
}

async function openAccount(page: Page) {
  const index = page.getByRole("region", { name: "Investigations across companies", exact: true });
  for (const name of ["Research account", "Back up or restore investigations"]) {
    const summary = index.locator("summary").filter({ hasText: new RegExp(`^${name}$`) });
    if ((await summary.locator("..").getAttribute("open")) === null) await summary.click();
  }
  return index;
}

async function createAccount(page: Page): Promise<string> {
  const index = await openAccount(page);
  const panel = index.getByRole("region", { name: "Research account", exact: true });
  await expect(panel).toContainText("Not durable.");
  await panel.getByRole("button", { name: "Create research account", exact: true }).click();
  const key = (await panel.getByLabel("Recovery key value").textContent())!.trim();
  expect(key).toMatch(/^fa1_[a-z2-7]+$/);
  await panel.getByRole("button", { name: "I have stored the key", exact: true }).click();
  await expect(panel).toContainText("Linked on this device");
  return key;
}

/** Versions held by restore journals (the store reads restored records from
 * them), keyed like native records, re-serialised exactly as the store does. */
async function restoredVersions(page: Page): Promise<Record<string, string>> {
  return page.evaluate(({ prefix, restore }) => {
    const out: Record<string, string> = {};
    for (const key of Object.keys(localStorage).filter((entry) => entry.startsWith(restore))) {
      const batch = JSON.parse(localStorage.getItem(key)!) as { backup: { records: { kind: string; record: { id: string } }[] } };
      for (const item of batch.backup.records) if (item.kind === "version") out[prefix + item.record.id] = JSON.stringify(item.record);
    }
    return Object.fromEntries(Object.entries(out).sort());
  }, { prefix: VERSION_PREFIX, restore: "fa-investigation-restore-v1:" });
}

async function storedVersions(page: Page): Promise<Record<string, string>> {
  return page.evaluate((prefix) => Object.fromEntries(Object.keys(localStorage).filter((key) => key.startsWith(prefix)).sort()
    .map((key) => [key, localStorage.getItem(key)!])), VERSION_PREFIX);
}

test("saved updates mirror to the account, retry after an interruption, and restore byte-identical in a new context", async ({ page, browser }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=MSFT");
  const key = await createAccount(page);

  await showResearch(page);
  const section = page.getByRole("region", { name: "Personal investigations for MSFT", exact: true });
  await section.getByRole("button", { name: "New investigation", exact: true }).click();
  const draft = section.getByRole("region", { name: "Investigation working draft", exact: true });
  await draft.getByRole("textbox", { name: "Investigation title", exact: true }).fill("Account sync W3");
  await draft.getByRole("textbox", { name: "Research question", exact: true }).fill("Does the account keep exact bytes? é ✓ “quotes”");
  await draft.getByRole("button", { name: "Save update", exact: true }).click();

  // V1: local save first, then the account copy verified by SHA-256.
  const status = section.getByRole("group", { name: "Save status", exact: true });
  await expect(status).toContainText("Saved on this device");
  await expect(status).toContainText("Saved to your research account (verified)");

  // V2 with the account save interrupted: local save still succeeds.
  await section.getByRole("button", { name: "Start a new draft from this update", exact: true }).click();
  await section.getByRole("region", { name: "Investigation working draft", exact: true }).getByRole("textbox", { name: "Research question", exact: true })
    .fill("Second version, saved while the account is unreachable.");
  let aborted = 0;
  await page.route("**/api/work/records", async (route) => {
    if (route.request().method() === "POST") { aborted += 1; await route.abort("connectionreset"); } else await route.continue();
  });
  await section.getByRole("button", { name: "Save update", exact: true }).click();
  await expect(status).toContainText("Account copy not confirmed — Retry");
  await expect(section.getByRole("region", { name: "Saved investigation update", exact: true })).toContainText("Update 2");
  expect(aborted).toBe(1);
  await page.unroute("**/api/work/records");
  const retry = page.waitForResponse((response) => response.url().endsWith("/api/work/records") && response.request().method() === "POST");
  await status.getByRole("button", { name: "Retry account save", exact: true }).click();
  expect([200, 201]).toContain((await retry).status());
  await expect(status).toContainText("Saved to your research account (verified)");

  const originals = await storedVersions(page);
  expect(Object.keys(originals)).toHaveLength(2);
  await page.screenshot({ path: "test-results/w3-verified.png" });

  // A fresh context: no storage, no cookies. Link with the key and restore.
  const other = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const second = await other.newPage();
  await second.goto("/?ticker=MSFT");
  expect(await storedVersions(second)).toStrictEqual({});
  const index = await openAccount(second);
  const panel = index.getByRole("region", { name: "Research account", exact: true });
  await panel.getByLabel("Recovery key", { exact: true }).fill(key);
  await panel.getByRole("button", { name: "Link this device", exact: true }).click();
  await expect(panel).toContainText("Linked on this device");
  const restore = index.getByRole("region", { name: "Restore investigations from a file", exact: true });
  await restore.getByRole("button", { name: "Restore from research account", exact: true }).click();
  await restore.getByRole("button", { name: "Preview selected restore", exact: true }).click();
  const preview = restore.getByRole("region", { name: "Restore preview" }).or(restore.getByLabel("Restore preview"));
  await expect(preview).toContainText("1 investigations · 2 records");
  await restore.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
  await expect(restore.getByRole("status").last()).toContainText("2 records added");
  expect(await restoredVersions(second)).toStrictEqual(originals);
  // The account copies themselves are the exact original strings.
  const accountBodies = await second.evaluate(async (ids) => Object.fromEntries(await Promise.all(ids.map(async (id) =>
    [id, (await (await fetch(`/api/work/records/${id}`)).json()).body as string]))), Object.keys(originals).map((key) => key.slice(VERSION_PREFIX.length)));
  expect(Object.fromEntries(Object.entries(accountBodies).map(([id, body]) => [VERSION_PREFIX + id, body]))).toStrictEqual(originals);
  const restoredUpdate = second.getByRole("region", { name: "Investigations across companies", exact: true });
  await expect(restoredUpdate).toContainText("Account sync W3");
  await second.screenshot({ path: "test-results/w3-restored.png" });
  await other.close();
});

test("a terminal layout is saved to the account and restored; a note version and a checklist grade are saved and listed", async ({ page }) => {
  await openTerminal(page);
  await run(page, "NOTE");
  const note = windowFor(page, "NOTE");
  await note.getByText("Research account and saved layouts", { exact: true }).click();
  const panel = note.getByRole("region", { name: "Research account", exact: true });
  await panel.getByRole("button", { name: "Create research account", exact: true }).click();
  await panel.getByRole("button", { name: "I have stored the key", exact: true }).click();

  // Layout: save, change, restore; the local fa-terminal-v1 record returns to the saved state.
  const layouts = panel.getByRole("group", { name: "Terminal layouts in your account", exact: true });
  const savedState = await page.evaluate(() => JSON.parse(localStorage.getItem("fa-terminal-v1") ?? "null")?.state ?? null);
  await layouts.getByLabel("Layout name").fill("Prep desk");
  await layouts.getByRole("button", { name: "Save layout to account", exact: true }).click();
  await expect(layouts.getByRole("status")).toHaveText("Layout saved to your research account (verified).");
  const saved = await page.evaluate(() => JSON.parse(localStorage.getItem("fa-terminal-v1")!).state);
  expect(savedState === null || JSON.stringify(savedState) === JSON.stringify(saved)).toBe(true);
  await setDensity(page, saved.density === "l" ? "S" : "L");
  await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem("fa-terminal-v1")!).state.density)).not.toBe(saved.density);
  await windowFor(page, "NOTE").getByRole("button", { name: "Restore layout: Prep desk", exact: true }).click();
  await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem("fa-terminal-v1")!).state)).toStrictEqual(saved);

  // Note version and checklist grade, saved as dated account records and listed.
  const restored = windowFor(page, "NOTE");
  const issuer = (await restored.getByRole("textbox", { name: /^Research notes for / }).getAttribute("aria-label"))!.replace("Research notes for ", "");
  await restored.getByRole("textbox", { name: `Research notes for ${issuer}` }).fill("Margins carry the thesis; watch the next 10-Q.");
  const history = restored.getByRole("group", { name: "Account history", exact: true });
  await history.getByRole("button", { name: "Save note version", exact: true }).click();
  await expect(history.getByRole("status")).toHaveText("Note version saved to your research account (verified).");
  await expect(history.getByRole("list", { name: "Note versions" }).getByRole("listitem")).toHaveCount(1);
  await expect(history.getByRole("list", { name: "Note versions" })).toContainText(/UTC · \d+ characters/);
  await history.getByRole("button", { name: "Save checklist", exact: true }).click();
  await expect(history.getByRole("status")).toContainText("Checklist saved to your research account (verified) and graded at");
  await expect(history.getByRole("list", { name: "Grade history" }).getByRole("listitem")).toHaveCount(1);
  await expect(restored).toContainText("Graded on the server at");
});
