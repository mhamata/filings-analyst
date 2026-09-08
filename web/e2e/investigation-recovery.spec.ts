import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";
import type { Citation, Report } from "../src/api/answers";
import type { DisclosureNarrativeMetric } from "../src/features/company-disclosures/models";
import type { EconomicReleasesOut } from "../src/features/economic-releases/models";
import type { SavedAnswer } from "../src/features/research/answerSnapshot";
import type { InvestigationDraft, InvestigationVersion } from "../src/features/research/investigationModels";
import type { InvestigationBackup, InvestigationBackupRecord } from "../src/features/research/investigationTransfer";
import type { ResearchPin } from "../src/features/research/store";
import { counter, evidencePane } from "./helpers";

const NOW = "2026-09-08T04:00:00.000Z";
const DRAFT = "fa-investigation-draft-v1:", VERSION = "fa-investigation-update-v1:", RESTORE = "fa-investigation-restore-v1:";
const captured = JSON.parse(readFileSync(new URL("../tests/fixtures/microsoft-narrative-september-2026.json", import.meta.url), "utf8")) as { narrative_metrics: DisclosureNarrativeMetric[] };
const economic = JSON.parse(readFileSync(new URL("../tests/fixtures/economic-investigation-responses.json", import.meta.url), "utf8")) as { responses: Record<string, EconomicReleasesOut> };
const answerRendering = JSON.parse(readFileSync(new URL("../../tests/fixtures/answer_rendering.json", import.meta.url), "utf8")) as { cases: { name: string; result: { report: Report } }[] };

// Synthetic browser acceptance with retained source passages. This tests local
// recovery, not new coverage, source authentication, or customer performance.
function records() {
  const metric = structuredClone(captured.narrative_metrics.find((item) => item.metric_key === "msft_cloud_revenue" && item.period_basis === "annual_revenue")!);
  const pin: ResearchPin = { id: "pin-recovery", ticker: "MSFT", rootId: metric.evidence_id, savedAt: NOW,
    bundle: { id: "pin-recovery", ticker: "MSFT", title: "Synthetic retained Microsoft source", is_synthetic: true, citations: metric.bundle.citations } };
  const report = structuredClone(answerRendering.cases.find((item) => item.name === "demo analysis report")!.result.report);
  const answer: SavedAnswer = { id: "answer-recovery", answerId: "completed-recovery-answer", queryId: 0, ticker: "AAPL", requestTicker: "AAPL", tickers: ["AAPL", "MSFT"],
    savedAt: NOW, question: "Which original evidence remains incomplete?", text: "Retained report and original sources need further interpretation.",
    trustLine: "Synthetic acceptance answer; no live question ran.", route: "narrative", isSynthetic: true, sourceScope: "Original retained scope",
    limitations: ["This is a bounded synthetic recovery fixture."], report, reportPresentation: null,
    references: metric.bundle.citations.map((citation) => ({ citation: structuredClone(citation) as Citation })) };
  const first: InvestigationVersion = { schemaVersion: 1, id: "recovery-cloud-v1", investigationId: "recovery-cloud", ticker: "MSFT", createdAt: NOW, parentVersionIds: [], generation: 1,
    content: { title: "Recovery Cloud", question: "Private-onyx-question: which definition supports my view?", workingView: "Private-onyx-V1: my earlier uncertain explanation.",
      assumptions: "Business scope must remain comparable.", openQuestions: "What source is still missing?", reviewTriggers: "Reconsider after a changed definition.",
      attachments: [ { id: "source", stance: "supports", note: "My classification only.", snapshot: { kind: "pin", pin } },
        { id: "answer", stance: "challenges", note: "My opposing interpretation.", snapshot: { kind: "answer", answer } } ] } };
  const { releases, ...provenance } = structuredClone(economic.responses.ppi);
  const second: InvestigationVersion = { ...structuredClone(first), schemaVersion: 2, id: "recovery-cloud-v2", parentVersionIds: [first.id], generation: 2,
    content: { ...structuredClone(first.content), workingView: "Private-jade-V2: my later explanation includes economic context.", attachments: [
      ...structuredClone(first.content.attachments), { id: "economic", stance: "context", note: "This is economic context, not a company result.",
        snapshot: { kind: "economic", economic: { schemaVersion: 1, id: "economic-recovery", savedAt: NOW, release: releases[0], provenance } } },
    ] } };
  const working: InvestigationDraft = { schemaVersion: 2, id: "recovery-working", investigationId: first.investigationId, ticker: first.ticker, updatedAt: NOW,
    baseVersionIds: [second.id], content: { ...structuredClone(second.content), workingView: "Private-topaz-draft: unfinished reasoning." } };
  const backlog: InvestigationVersion = { ...structuredClone(first), id: "recovery-backlog-v1", investigationId: "recovery-backlog", content: { ...first.content, title: "Recovery Backlog", attachments: [] } };
  const apple: InvestigationVersion = { ...structuredClone(first), id: "recovery-apple-v1", investigationId: "recovery-apple", ticker: "AAPL", content: { ...first.content, title: "Recovery Apple", attachments: [] } };
  const excluded: InvestigationVersion = { ...structuredClone(apple), id: "excluded-apple-v1", investigationId: "excluded-apple", content: { ...apple.content, title: "Excluded private Apple", workingView: "Unselected-secret-violet" } };
  return { first, second, working, backlog, apple, excluded, metric, pin, answer, release: releases[0] };
}
const entry = (record: InvestigationVersion | InvestigationDraft): InvestigationBackupRecord => ({ kind: "generation" in record ? "version" : "draft", record, persistenceAtExport: "saved" });
const fileFor = (items: InvestigationBackupRecord[]): InvestigationBackup => ({ format: "filings-analyst-investigations", schemaVersion: 1,
  id: "backup-parent-recovery", createdAt: NOW, scope: "selected-investigations", records: items, warnings: [] });

async function seed(page: Page, items: Array<InvestigationVersion | InvestigationDraft>) {
  await page.evaluate(({ items, draft, version }) => {
    for (const item of items) localStorage.setItem(("generation" in item ? version : draft) + item.id, JSON.stringify(item));
  }, { items, draft: DRAFT, version: VERSION });
  await page.reload();
}
async function researchKeys(page: Page) {
  return page.evaluate(({ draft, version, restore }) => Object.keys(localStorage).filter((key) => [draft, version, restore].some((prefix) => key.startsWith(prefix))).sort(),
    { draft: DRAFT, version: VERSION, restore: RESTORE });
}
async function showResearch(page: Page) {
  if ((page.viewportSize()?.width ?? 1440) < 960) await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Evidence", exact: true }).click();
  await page.getByRole("tablist", { name: "Evidence pane", exact: true }).getByRole("tab", { name: "Notes & pins", exact: true }).click();
}
async function openTransfer(page: Page) {
  if ((page.viewportSize()?.width ?? 1440) < 960) await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Navigator", exact: true }).click();
  const index = page.getByRole("region", { name: "Investigations across companies", exact: true });
  const summary = index.getByText("Back up or restore investigations", { exact: true });
  const details = summary.locator("..");
  if ((await details.getAttribute("open")) === null) await summary.click();
  return index;
}
async function upload(page: Page, text: string, name = "private-recovery.json") {
  const index = await openTransfer(page);
  const panel = index.getByRole("region", { name: "Restore investigations from a file", exact: true });
  await panel.getByLabel("Investigation recovery file", { exact: true }).setInputFiles({ name, mimeType: name.endsWith(".md") ? "text/markdown" : "application/json", buffer: Buffer.from(text) });
  await expect(panel.getByRole("button", { name: "Preview selected restore", exact: true })).toBeEnabled();
  return panel;
}
function exactExportRecord(markdown: string): InvestigationVersion {
  // Compare the complete independently extracted record. Source field values,
  // absent/null distinctions and array order matter; object insertion order does not.
  const blocks = [...markdown.matchAll(/^## Exact investigation record\n\n(`{3,})text\n([\s\S]*?)\n\1(?=\n|$)/gm)];
  expect(blocks).toHaveLength(1);
  return JSON.parse(blocks[0][2]) as InvestigationVersion;
}
async function download(page: Page, buttonName: string) {
  const pending = page.waitForEvent("download");
  await page.getByRole("button", { name: buttonName, exact: true }).click();
  const item = await pending;
  return { text: await readFile((await item.path())!, "utf8"), name: item.suggestedFilename() };
}

test("a selected research-only backup survives browser loss with embedded source snapshots, old exact export and explicit continuation", async ({ page }) => {
  test.setTimeout(90_000);
  const fixture = records(), requests: Array<{ method: string; path: string; content: string }> = [];
  page.on("request", (request) => requests.push({ method: request.method(), path: new URL(request.url()).pathname, content: `${request.url()} ${request.postData() ?? ""}` }));
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=MSFT");
  await seed(page, [fixture.first, fixture.second, fixture.working, fixture.backlog, fixture.apple, fixture.excluded]);
  const index = await openTransfer(page), backupPanel = index.getByRole("region", { name: "Back up selected investigations", exact: true });
  for (const title of ["MSFT · Recovery Cloud", "MSFT · Recovery Backlog", "AAPL · Recovery Apple"]) {
    await backupPanel.getByRole("checkbox", { name: new RegExp(title) }).check();
  }
  // The older economic fixture never recorded original-file identities. Its
  // exact embedded sources remain recoverable without an original-file claim.
  await backupPanel.getByRole("button", { name: "Prepare research-only backup", exact: true }).click();
  await expect(backupPanel).toContainText("Separate original source files are not included");
  await expect(backupPanel).toContainText("3 investigations · 5 records");
  const downloaded = await download(page, "Download prepared backup"), expected = [fixture.first, fixture.second, fixture.working, fixture.backlog, fixture.apple];
  const parsed = JSON.parse(downloaded.text) as InvestigationBackup;
  expect(parsed.records.map((item) => item.record).sort((a, b) => a.id.localeCompare(b.id))).toEqual(expected.sort((a, b) => a.id.localeCompare(b.id)));
  expect(downloaded.text).not.toContain("Unselected-secret-violet");

  // Clear all local browser storage after downloading. No initialization hook
  // reseeds research; the recovery file is the sole source for the next load.
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  expect(await researchKeys(page)).toEqual([]);
  let restore = await upload(page, downloaded.text, downloaded.name);
  await restore.getByRole("button", { name: "Preview selected restore", exact: true }).click();
  expect(await researchKeys(page)).toEqual([]);
  await expect(restore).toContainText("authorship and factual accuracy remain unverified");
  await restore.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
  await expect(restore.getByRole("status")).toContainText("5 records added");
  expect(await researchKeys(page)).toHaveLength(1);
  await restore.getByText("Inspect record details (5)", { exact: true }).click();
  await restore.getByRole("button", { name: `Inspect recovered update: ${fixture.first.id}`, exact: true }).click();
  const saved = page.getByRole("region", { name: "Saved investigation update", exact: true });
  await expect(saved).toContainText(fixture.first.content.workingView);
  await expect(saved).not.toContainText(fixture.second.content.workingView);
  const oldExport = await download(page, "Export this update");
  expect(exactExportRecord(oldExport.text)).toStrictEqual(fixture.first);
  expect(oldExport.text).toContain("not a verified filing answer");
  await saved.getByRole("button", { name: "Open attached source", exact: true }).click();
  await expect(evidencePane(page)).toContainText(fixture.metric.source_quote);
  await expect(evidencePane(page)).toContainText(fixture.metric.filing.accession);
  await showResearch(page);
  const answer = saved.getByRole("article", { name: `Attached answer: ${fixture.answer.question}`, exact: true });
  await answer.getByText("Read complete attached snapshot", { exact: true }).click();
  await expect(answer).toContainText(fixture.answer.text);
  await expect(answer).toContainText(fixture.answer.limitations[0]);

  restore = (await openTransfer(page)).getByRole("region", { name: "Restore investigations from a file", exact: true });
  await restore.getByRole("button", { name: `Inspect recovered update: ${fixture.second.id}`, exact: true }).click();
  await saved.getByRole("button", { name: "Start a new draft from this update", exact: true }).click();
  const working = page.getByRole("region", { name: "Investigation working draft", exact: true });
  await working.getByRole("textbox", { name: "My conclusion", exact: true }).fill("Private-beryl-V3: continued after recovery.");
  await working.getByRole("button", { name: "Save update", exact: true }).click();
  await expect(saved).toContainText("Update 3 · Read-only snapshot");
  const third = await page.evaluate((prefix) => Object.keys(localStorage).filter((key) => key.startsWith(prefix)).map((key) => JSON.parse(localStorage.getItem(key)!))
    .find((record: InvestigationVersion) => record.generation === 3), VERSION) as InvestigationVersion;
  expect([third.parentVersionIds, third.content.attachments]).toEqual([[fixture.second.id], fixture.second.content.attachments]);

  await page.reload();
  await page.setViewportSize({ width: 390, height: 844 });
  const phoneIndex = await openTransfer(page);
  await phoneIndex.getByRole("searchbox", { name: "Search investigations", exact: true }).fill("Private-beryl-V3");
  await phoneIndex.getByRole("article").filter({ hasText: "Saved update 3" }).getByRole("button", { name: "Open this saved update", exact: true }).click();
  const economicAttachment = saved.getByRole("article", { name: `Attached economic release: ${fixture.release.title}`, exact: true });
  await economicAttachment.getByText("Read complete attached snapshot", { exact: true }).click();
  await expect(economicAttachment.getByRole("article", { name: "Saved published economic release", exact: true })).toContainText(fixture.release.reference_period_label);
  const finalExport = await download(page, "Export this update");
  expect(exactExportRecord(finalExport.text)).toStrictEqual(third);
  await saved.scrollIntoViewIfNeeded();
  await page.screenshot({ path: "/tmp/investigations-stage30-recovered-phone-20260907.png" });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await expect(counter(page)).toHaveText("Questions 0 / 40");
  expect(requests.filter((request) => request.path === "/api/answers" && request.method === "POST")).toHaveLength(0);
  expect(requests.some((request) => /Private-onyx|Private-jade|Private-topaz|Private-beryl|Unselected-secret-violet/.test(request.content))).toBe(false);
});

test("a genuine single-update Markdown export stays incomplete until its original parent is separately recovered", async ({ page }) => {
  const fixture = records();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=MSFT");
  await seed(page, [fixture.first, fixture.second]);
  const index = page.getByRole("region", { name: "Investigations across companies", exact: true });
  await index.getByRole("searchbox", { name: "Search investigations", exact: true }).fill("Private-jade-V2");
  await index.getByRole("article").getByRole("button", { name: "Open this saved update", exact: true }).click();
  const markdown = await download(page, "Export this update");
  expect(exactExportRecord(markdown.text)).toStrictEqual(fixture.second);
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  let restore = await upload(page, markdown.text, markdown.name);
  await expect(restore).toContainText("Single-record recovery");
  await restore.getByRole("button", { name: "Preview selected restore", exact: true }).click();
  await expect(restore).toContainText(`Missing parent updates: ${fixture.first.id}`);
  await restore.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
  await expect(restore.getByRole("status")).toContainText("parent history is incomplete");
  await restore.getByText("Inspect record details (1)", { exact: true }).click();
  await restore.getByRole("button", { name: `Inspect recovered update: ${fixture.second.id}`, exact: true }).click();
  const saved = page.getByRole("region", { name: "Saved investigation update", exact: true });
  await expect(saved).toContainText(fixture.second.content.workingView);
  await expect(saved.getByRole("button", { name: "Start a new draft from this update", exact: true })).toBeDisabled();
  restore = await upload(page, JSON.stringify(fileFor([entry(fixture.first)])), "original-parent.json");
  await restore.getByRole("button", { name: "Preview selected restore", exact: true }).click();
  await restore.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
  await expect(restore.getByRole("status")).toContainText("complete selected records were restored");
  await index.getByRole("searchbox", { name: "Search investigations", exact: true }).fill("Private-jade-V2");
  await index.getByRole("article").getByRole("button", { name: "Open this saved update", exact: true }).click();
  await expect(saved.getByRole("button", { name: "Start a new draft from this update", exact: true })).toBeEnabled();
  expect(await researchKeys(page)).toHaveLength(2);
  restore = await upload(page, markdown.text, markdown.name);
  await restore.getByRole("button", { name: "Preview selected restore", exact: true }).click();
  await restore.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
  await expect(restore.getByRole("status")).toContainText("0 records added; 1 exact duplicates retained");
  expect(await researchKeys(page)).toHaveLength(2);
  await expect(counter(page)).toHaveText("Questions 0 / 40");
});
