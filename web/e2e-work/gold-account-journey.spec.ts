// W6 (Phase 7) real-data journey, HF-9/HF-10 on Gold.com (GOLD, CIK 1591588):
// on the read-only local corpus, pin sentences from GOLD's real filing, build
// an investigation from them plus the retained saved Ford / Gold.com answer,
// save V1 and V2 to the research account (verified by SHA-256), open a new
// browser context, link with the recovery key, restore through the existing
// preview (byte-identical), and export the private and client memo, the table
// CSV and the cited answer, recording each X-Export-Lint header. No answer is
// generated (gate G5): the answer is the retained snapshot the server builder
// used (tests/fixtures/user_work/answer-snapshot.json).
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test, type Locator, type Page } from "@playwright/test";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, "..", "..");
const OUT = process.env.W6_OUT_DIR ?? resolve(REPO, "docs", "workflows");
const EXPORTS = resolve(OUT, "s7-w6-exports");
const SHOTS = resolve(OUT, "screenshots");
const VERSION_PREFIX = "fa-investigation-update-v1:";
const ANSWER_PREFIX = "fa-research-answer-v1:";
const ANSWER = readFileSync(resolve(REPO, "tests", "fixtures", "user_work", "answer-snapshot.json"), "utf8").trim();
const ANSWER_ID = (JSON.parse(ANSWER) as { id: string }).id;

interface ExportRecord { label: string; recordId: string; file: string; status: number; lint: string | null; sha256: string; bytes: number }
const run: { startedAt: string; recordIds: Record<string, string>; pins: { id: string; accession: string; form: string; filed: string }[]; exports: ExportRecord[]; restoredByteIdentical?: boolean } =
  { startedAt: new Date().toISOString(), recordIds: {}, pins: [], exports: [] };

async function openIndexSection(page: Page, name: string) {
  const index = page.getByRole("region", { name: "Investigations across companies", exact: true });
  const summary = index.locator("summary").filter({ hasText: new RegExp(`^${name}$`) });
  if ((await summary.locator("..").getAttribute("open")) === null) await summary.click();
  return index;
}

async function storedVersions(page: Page): Promise<Record<string, string>> {
  return page.evaluate((prefix) => Object.fromEntries(Object.keys(localStorage).filter((key) => key.startsWith(prefix)).sort()
    .map((key) => [key, localStorage.getItem(key)!])), VERSION_PREFIX);
}

async function restoredVersions(page: Page): Promise<Record<string, string>> {
  return page.evaluate((prefix) => {
    const out: Record<string, string> = {};
    for (const key of Object.keys(localStorage).filter((entry) => entry.startsWith("fa-investigation-restore-v1:"))) {
      const batch = JSON.parse(localStorage.getItem(key)!) as { backup: { records: { kind: string; record: { id: string } }[] } };
      for (const item of batch.backup.records) if (item.kind === "version") out[prefix + item.record.id] = JSON.stringify(item.record);
    }
    return Object.fromEntries(Object.entries(out).sort());
  }, VERSION_PREFIX);
}

/** Click one export button, keep the downloaded file and its lint header. */
async function exportFile(page: Page, group: Locator, label: string, recordId: string) {
  const response = page.waitForResponse((candidate) => candidate.url().includes(`/api/work/records/${recordId}/export`));
  const download = page.waitForEvent("download");
  await group.getByRole("button", { name: label, exact: true }).click();
  const [reply, file] = await Promise.all([response, download]);
  const name = file.suggestedFilename();
  const prefix = label.includes("client") ? "client-" : "";
  const target = resolve(EXPORTS, `${prefix}${name}`);
  await file.saveAs(target);
  const bytes = readFileSync(target);
  run.exports.push({ label, recordId, file: `s7-w6-exports/${prefix}${name}`, status: reply.status(), lint: reply.headers()["x-export-lint"] ?? null,
    sha256: createHash("sha256").update(bytes).digest("hex"), bytes: bytes.length });
  expect(reply.status()).toBe(200);
  if (!name.endsWith(".csv")) expect(reply.headers()["x-export-lint"]).toMatch(/^pass; claims=\d+; sources=\d+; errors=0$/);
  await expect(group.getByRole("status")).toContainText(`${name} downloaded.`);
}

/** Pin one sentence of GOLD's latest risk-factor document; returns its filing. */
async function pinSentence(page: Page, index: number) {
  const reader = page.getByRole("tabpanel", { name: "Document", exact: true });
  const sentences = reader.getByRole("group", { name: /^Sentences in paragraph / }).getByRole("button", { name: /^Select sentence/ });
  await expect(sentences.nth(index)).toBeVisible();
  await sentences.nth(index).click();
  const actions = reader.getByRole("region", { name: "Selected sentence actions", exact: true });
  await actions.getByRole("button", { name: "Pin sentence", exact: true }).click();
  await expect(actions.getByRole("status")).toContainText("Passage saved in this browser");
}

test.beforeAll(() => { mkdirSync(EXPORTS, { recursive: true }); mkdirSync(SHOTS, { recursive: true }); });
test.afterAll(() => { writeFileSync(resolve(OUT, "s7-w6-run.json"), JSON.stringify({ ...run, finishedAt: new Date().toISOString() }, null, 2) + "\n"); });

test("the API is live on the read-only corpus and cannot spend on answers", async ({ request }) => {
  // Readiness is computed shortly after start; wait for it rather than racing it.
  await expect.poll(async () => (await (await request.get("/api/runtime")).json()).availability, { timeout: 90_000 }).toBe("healthy");
  const runtime = await (await request.get("/api/runtime")).json();
  expect(runtime).toMatchObject({ mode: "live", is_synthetic: false, availability: "healthy" });
  const refusal = await request.post("/api/answers", { headers: { "X-Requested-With": "filings-analyst" },
    data: { question: "What was Gold.com's revenue in the most recent quarter?", context_ticker: "GOLD", conversation_id: "s7-w6-refusal" } });
  expect(refusal.status()).toBe(409);
  const owner = await (await request.get("/api/work/owner")).json();
  expect(owner).toMatchObject({ enabled: true, durable: true, linked: false });
});

test("Gold.com: pins on real filings, V1 and V2 saved to the account, restored in a new context, exported and linted", async ({ page, browser }) => {
  // The retained saved answer is present in this browser, as after an earlier session.
  await page.addInitScript(({ key, value }) => { if (localStorage.getItem(key) === null) localStorage.setItem(key, value); }, { key: ANSWER_PREFIX + ANSWER_ID, value: `{"version":1,"id":${JSON.stringify(ANSWER_ID)},"answer":${ANSWER}}` });
  await page.goto("/?ticker=GOLD");
  await expect(page.getByRole("contentinfo")).toContainText("Context GOLD");

  // Research account: create and keep the key (shown once).
  let index = await openIndexSection(page, "Research account");
  const account = index.getByRole("region", { name: "Research account", exact: true });
  await expect(account).not.toContainText("Not durable.");
  await account.getByRole("button", { name: "Create research account", exact: true }).click();
  const key = (await account.getByLabel("Recovery key value").textContent())!.trim();
  expect(key).toMatch(/^fa1_[a-z2-7]+$/);
  await account.getByRole("button", { name: "I have stored the key", exact: true }).click();

  // Real filing evidence: two sentences from GOLD's latest risk-factor document.
  const documentResponse = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/documents/GOLD/latest" && response.ok());
  await page.getByRole("button", { name: "Risk factors", exact: true }).click();
  const filing = (await (await documentResponse).json()) as { is_synthetic: boolean; filing: Record<string, string> & { ticker: string; accession: string; form: string } };
  expect(filing.is_synthetic).toBe(false);
  expect(filing.filing.ticker).toBe("GOLD");
  await pinSentence(page, 0);
  await pinSentence(page, 1);
  const pins = await page.evaluate(() => Object.keys(localStorage).filter((key) => key.startsWith("fa-research-pin-v2:")).map((key) => { const record = JSON.parse(localStorage.getItem(key)!); return record.pin ?? record; }));
  expect(pins).toHaveLength(2);
  for (const pin of pins) {
    expect(pin.bundle.is_synthetic).toBe(false);
    run.pins.push({ id: pin.id, accession: filing.filing.accession, form: filing.filing.form, filed: filing.filing.filed ?? filing.filing.filed_at ?? filing.filing.filing_date ?? filing.filing.date ?? "" });
  }

  // HF-9: a named investigation built from those pins and the retained answer.
  await page.getByRole("tablist", { name: "Evidence pane", exact: true }).getByRole("tab", { name: "Notes & pins", exact: true }).click();
  const section = page.getByRole("region", { name: "Personal investigations for GOLD", exact: true });
  await section.getByRole("button", { name: "New investigation", exact: true }).click();
  let draft = section.getByRole("region", { name: "Investigation working draft", exact: true });
  await draft.getByRole("textbox", { name: "Investigation title", exact: true }).fill("Gold.com earnings quality (W6)");
  await draft.getByRole("textbox", { name: "Research question", exact: true }).fill("Do Gold.com's filed risks and earnings bases support the jump in reported earnings while operating cash flow fell?");
  await draft.getByText("Add saved evidence or answers", { exact: true }).click();
  const attach = draft.getByRole("button", { name: /^Attach GOLD / });
  await expect(attach).toHaveCount(3);
  for (let item = 0; item < 3; item += 1) { await attach.nth(item).click(); await expect(attach.nth(item)).toBeDisabled(); }
  await draft.getByRole("button", { name: "Save update", exact: true }).click();
  const status = section.getByRole("group", { name: "Save status", exact: true });
  await expect(status).toContainText("Saved to your research account (verified)");
  const v1 = Object.keys(await storedVersions(page))[0].slice(VERSION_PREFIX.length);
  run.recordIds.v1 = v1;

  // HF-10: V2 records the author's working view.
  await section.getByRole("button", { name: "Start a new draft from this update", exact: true }).click();
  draft = section.getByRole("region", { name: "Investigation working draft", exact: true });
  await draft.getByRole("textbox", { name: "My conclusion", exact: true }).fill("Working view (author): reported earnings rose with revenue; the pinned risk factors explain why cash conversion needs a separate check before relying on the earnings jump.");
  await draft.getByRole("button", { name: "Save update", exact: true }).click();
  await expect(status).toContainText("Saved to your research account (verified)");
  const originals = await storedVersions(page);
  expect(Object.keys(originals)).toHaveLength(2);
  run.recordIds.v2 = Object.keys(originals).map((entry) => entry.slice(VERSION_PREFIX.length)).find((id) => id !== v1)!;
  await page.screenshot({ path: resolve(SHOTS, "s7-w6-v2-verified.png") });

  // Cited answer: save the retained answer to the account and export it.
  const answerCard = page.locator("article.saved-answer").filter({ hasText: "Compare Ford and Gold.com" }).first();
  await answerCard.getByRole("button", { name: "Save to research account", exact: true }).click();
  await expect(answerCard.getByRole("group", { name: "Save status" })).toContainText("Saved to your research account (verified)");
  run.recordIds.answer = ANSWER_ID;
  const answerExports = answerCard.getByRole("group", { name: /^Exports from the account copy of / });
  await exportFile(page, answerExports, "Export cited answer (Markdown)", ANSWER_ID);
  await exportFile(page, answerExports, "Export answer table (CSV)", ANSWER_ID);

  // A new browser context with no storage: link, restore, compare bytes.
  const other = await browser.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
  const second = await other.newPage();
  await second.goto("/?ticker=GOLD");
  expect(await storedVersions(second)).toStrictEqual({});
  index = await openIndexSection(second, "Research account");
  const linked = index.getByRole("region", { name: "Research account", exact: true });
  await linked.getByLabel("Recovery key", { exact: true }).fill(key);
  await linked.getByRole("button", { name: "Link this device", exact: true }).click();
  await expect(linked).toContainText("Linked on this device");
  index = await openIndexSection(second, "Back up or restore investigations");
  const restore = index.getByRole("region", { name: "Restore investigations from a file", exact: true });
  await restore.getByRole("button", { name: "Restore from research account", exact: true }).click();
  await restore.getByRole("button", { name: "Preview selected restore", exact: true }).click();
  await expect(restore.getByLabel("Restore preview")).toContainText("1 investigations · 2 records");
  await second.screenshot({ path: resolve(SHOTS, "s7-w6-restore-preview.png") });
  await restore.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
  await expect(restore.getByRole("status").last()).toContainText("2 records added");
  expect(await restoredVersions(second)).toStrictEqual(originals);
  run.restoredByteIdentical = true;

  // Exports from the restored V2 in the new context.
  await restore.getByText("Inspect record details (2)", { exact: true }).click();
  await restore.getByRole("button", { name: `Inspect recovered update: ${run.recordIds.v2}`, exact: true }).click();
  const saved = second.getByRole("region", { name: "Saved investigation update", exact: true });
  await expect(saved).toContainText("Working view (author)");
  const restoredStatus = second.getByRole("group", { name: "Save status", exact: true });
  await expect(restoredStatus).toContainText("Saved to your research account (verified)");
  const memo = second.getByRole("group", { name: "Exports from the account copy of this update", exact: true });
  for (const label of ["Export memo (private, Markdown)", "Export memo for a client (Markdown)", "Export memo (private, HTML)", "Export table (CSV)"]) {
    await exportFile(second, memo, label, run.recordIds.v2);
  }
  await second.screenshot({ path: resolve(SHOTS, "s7-w6-restored-exports.png") });
  await other.close();
});
