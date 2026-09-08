import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";
import type { DisclosureNarrativeMetric } from "../src/features/company-disclosures/models";
import type { SavedAnswer } from "../src/features/research/answerSnapshot";
import type { InvestigationDraft, InvestigationVersion } from "../src/features/research/investigationModels";
import type { ResearchPin } from "../src/features/research/store";
import { counter, evidencePane } from "./helpers";

const VERSION_PREFIX = "fa-investigation-update-v1:";
const SAVED_AT = "2026-09-08T02:00:00.000Z";
const PRIVATE_FIRST_VIEW = "Private-quartz-V1: demand remains uncertain until definitions align.";
const PRIVATE_LATER_VIEW = "Private-amber-V2: I need a different explanation and more evidence.";
const captured = JSON.parse(readFileSync(new URL("../tests/fixtures/microsoft-narrative-september-2026.json", import.meta.url), "utf8")) as { narrative_metrics: DisclosureNarrativeMetric[] };

// The browser journey is synthetic acceptance using retained source text.
// This fixture makes no new coverage, fresh-source, model, or client-study claim.
function savedResearchFixture(): { pin: ResearchPin; answer: SavedAnswer; metric: DisclosureNarrativeMetric } {
  const metric = structuredClone(captured.narrative_metrics.find((entry) => entry.metric_key === "msft_cloud_revenue" && entry.period_basis === "annual_revenue")!);
  const id = "pin-investigation-browser-fixture";
  const pin: ResearchPin = { id, ticker: "MSFT", savedAt: SAVED_AT, rootId: metric.evidence_id,
    bundle: { id, ticker: "MSFT", title: "Synthetic investigation source fixture", is_synthetic: true, citations: metric.bundle.citations } };
  const answer: SavedAnswer = { id: "answer-investigation-browser-fixture", answerId: "completed-answer-browser-fixture", queryId: 0,
    ticker: "MSFT", requestTicker: "MSFT", tickers: ["MSFT"], savedAt: SAVED_AT,
    question: "Which Cloud scope uncertainty remains in this saved answer?",
    text: "Retained answer fixture: scope comparability needs further investigation.",
    trustLine: "Demo answer on synthetic data · not company-reported", route: "narrative", isSynthetic: true,
    sourceScope: `MSFT · ${metric.filing.accession}`, limitations: ["This isolated fixture is not a complete historical series."],
    report: null, reportPresentation: null, references: metric.bundle.citations.map((citation) => ({ citation: structuredClone(citation) })) };
  return { pin, answer, metric };
}

async function showResearch(page: Page) {
  if ((page.viewportSize()?.width ?? 1440) < 960) await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Evidence", exact: true }).click();
  await page.getByRole("tablist", { name: "Evidence pane", exact: true }).getByRole("tab", { name: "Notes & pins", exact: true }).click();
}

async function selectCompany(page: Page, ticker: "AAPL" | "MSFT") {
  const search = page.getByRole("combobox", { name: "Search companies by ticker or name", exact: true });
  await search.fill(ticker);
  await page.getByRole("listbox", { name: "Matching companies", exact: true }).getByRole("option")
    .filter({ hasText: ticker === "MSFT" ? "Microsoft" : "Apple" }).click();
  await expect(page.getByRole("contentinfo")).toContainText(`Context ${ticker}`);
  await showResearch(page);
}

async function createInvestigation(page: Page, ticker: string, title: string, question: string) {
  const section = page.getByRole("region", { name: `Personal investigations for ${ticker}`, exact: true });
  await section.getByRole("button", { name: "New investigation", exact: true }).click();
  const draft = section.getByRole("region", { name: "Investigation working draft", exact: true });
  await draft.getByRole("textbox", { name: "Investigation title", exact: true }).fill(title);
  await draft.getByRole("textbox", { name: "Research question", exact: true }).fill(question);
  return draft;
}

async function readVersions(page: Page): Promise<InvestigationVersion[]> {
  return page.evaluate((prefix) => Object.keys(localStorage).filter((key) => key.startsWith(prefix))
    .map((key) => JSON.parse(localStorage.getItem(key)!)), VERSION_PREFIX);
}

test("two investigations per company retain and find the exact earlier update after source deletion, reload and phone export", async ({ page }) => {
  test.setTimeout(90_000);
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
  const { pin, answer, metric } = savedResearchFixture();
  const root = pin.bundle.citations.find((citation) => String(citation.n) === pin.rootId)!;
  const raw = pin.bundle.citations.find((citation) => citation.evidence_span?.kind === "raw_filing_source")!;
  const requests: Array<{ path: string; method: string; content: string }> = [];
  page.on("request", (request) => requests.push({ path: new URL(request.url()).pathname, method: request.method(), content: `${request.url()} ${request.postData() ?? ""}` }));
  await page.addInitScript(({ pin, answer }) => {
    // Reload must recover the persisted records and deletion tombstones. Do
    // not reseed the original library when this initialization runs again.
    if (sessionStorage.getItem("investigation-fixture-seeded")) return;
    localStorage.setItem(`fa-research-pin-v2:${pin.id}`, JSON.stringify({ version: 2, id: pin.id, pin }));
    localStorage.setItem(`fa-research-answer-v1:${answer.id}`, JSON.stringify({ version: 1, id: answer.id, answer }));
    sessionStorage.setItem("investigation-fixture-seeded", "true");
  }, { pin, answer });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=MSFT");
  await showResearch(page);
  await page.getByRole("button", { name: "Expand company and research pane", exact: true }).click();
  const section = page.getByRole("region", { name: "Personal investigations for MSFT", exact: true });
  const draft = await createInvestigation(page, "MSFT", "Cloud demand investigation", "Private-quartz-question: is Cloud demand durable?");
  await draft.getByRole("textbox", { name: "My conclusion", exact: true }).fill(PRIVATE_FIRST_VIEW);
  await draft.getByRole("textbox", { name: "My assumptions", exact: true }).fill("I assume the business definition is comparable.");
  await draft.getByRole("textbox", { name: "Open questions", exact: true }).fill("Which customer groups explain the change?");
  await draft.getByRole("textbox", { name: "What would make me reconsider", exact: true }).fill("Reconsider when the next filing changes the definition.");
  await draft.getByText("Add saved evidence or answers", { exact: true }).click();
  await draft.getByRole("button", { name: `Attach MSFT ${root.header || root.metric}`, exact: true }).click();
  await draft.getByRole("button", { name: `Attach MSFT ${answer.question}`, exact: true }).click();
  const pinAttachment = draft.getByRole("article", { name: `Attached evidence: ${root.header || root.metric}`, exact: true });
  const answerAttachment = draft.getByRole("article", { name: `Attached answer: ${answer.question}`, exact: true });
  await pinAttachment.getByRole("combobox", { name: "How this relates to my question", exact: true }).selectOption("supports");
  await pinAttachment.getByRole("textbox", { name: "My explanation", exact: true }).fill("My judgment: the retained definition helps explain the figure.");
  await answerAttachment.getByRole("combobox", { name: "How this relates to my question", exact: true }).selectOption("challenges");
  await answerAttachment.getByRole("textbox", { name: "My explanation", exact: true }).fill("My judgment: the saved answer leaves comparability unresolved.");
  await draft.getByRole("button", { name: "Save update", exact: true }).click();
  const saved = section.getByRole("region", { name: "Saved investigation update", exact: true });
  await expect(saved).toContainText("Update 1 · Read-only snapshot");
  await expect(saved).toContainText(PRIVATE_FIRST_VIEW);
  await expect(saved).toContainText("Supporting · Your classification");
  await expect(saved).toContainText("Opposing · Your classification");
  await expect(saved).toContainText("no automatic monitoring is implied");
  const first = (await readVersions(page))[0];
  const firstBytes = await page.evaluate((key) => localStorage.getItem(key), VERSION_PREFIX + first.id);
  expect(first.content.attachments.map((attachment) => attachment.snapshot)).toEqual([{ kind: "pin", pin }, { kind: "answer", answer }]);

  await saved.getByRole("button", { name: "Start a new draft from this update", exact: true }).click();
  await draft.getByRole("textbox", { name: "My conclusion", exact: true }).fill(PRIVATE_LATER_VIEW);
  await draft.getByRole("button", { name: "Remove attachment from draft", exact: true }).first().click();
  await draft.getByRole("button", { name: "Remove attachment from draft", exact: true }).click();
  await draft.getByRole("button", { name: "Save update", exact: true }).click();
  await expect(saved).toContainText("Update 2 · Read-only snapshot");
  await expect(saved).toContainText(PRIVATE_LATER_VIEW);
  await expect(saved.getByRole("article")).toHaveCount(0);
  const second = (await readVersions(page)).find((version) => version.generation === 2)!;
  expect(second.parentVersionIds).toEqual([first.id]);

  const secondMicrosoft = await createInvestigation(page, "MSFT", "Separate contract investigation", "Does contract duration explain the remaining balance?");
  await secondMicrosoft.getByRole("button", { name: "Save update", exact: true }).click();
  const research = page.getByRole("tabpanel", { name: "Notes & pins", exact: true });
  await research.getByRole("button", { name: `Remove saved source ${root.header || pin.rootId}`, exact: true }).click();
  await research.getByRole("button", { name: `Remove saved answer ${answer.question}`, exact: true }).click();
  expect(await page.evaluate(({ pinId, answerId }) => [JSON.parse(localStorage.getItem(`fa-research-pin-v2:${pinId}`)!),
    JSON.parse(localStorage.getItem(`fa-research-answer-v1:${answerId}`)!)].every((record) => record.deleted === true), { pinId: pin.id, answerId: answer.id })).toBe(true);
  await selectCompany(page, "AAPL");
  for (const [title, question] of [["Apple demand investigation", "How durable is device demand?"], ["Apple capital investigation", "How does capital allocation affect resilience?"]]) {
    const appleDraft = await createInvestigation(page, "AAPL", title, question);
    await appleDraft.getByRole("button", { name: "Save update", exact: true }).click();
  }
  const all = await readVersions(page);
  expect([new Set(all.filter((entry) => entry.ticker === "MSFT").map((entry) => entry.investigationId)).size,
    new Set(all.filter((entry) => entry.ticker === "AAPL").map((entry) => entry.investigationId)).size]).toEqual([2, 2]);
  expect(await page.evaluate((key) => localStorage.getItem(key), VERSION_PREFIX + first.id)).toBe(firstBytes);

  await page.reload();
  await expect(page.getByRole("contentinfo")).toContainText("Context AAPL");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Navigator", exact: true }).click();
  const index = page.getByRole("region", { name: "Investigations across companies", exact: true });
  await index.getByRole("searchbox", { name: "Search investigations", exact: true }).fill("commercial portion LinkedIn");
  await expect(index.getByRole("combobox", { name: "Investigations by company", exact: true })).toHaveValue("");
  const oldResult = index.getByRole("article").filter({ hasText: "Saved update 1" });
  await expect(oldResult).toHaveCount(1);
  await expect(oldResult).toContainText("Cloud demand investigation");
  await expect(oldResult).toContainText("Saved source");
  await oldResult.getByRole("button", { name: "Open this saved update", exact: true }).click();
  await expect(page.getByRole("contentinfo")).toContainText("Context MSFT");
  await expect(saved).toContainText(PRIVATE_FIRST_VIEW);
  await expect(saved).not.toContainText(PRIVATE_LATER_VIEW);
  await expect(saved.getByRole("article")).toHaveCount(2);
  await expect(saved.getByRole("textbox")).toHaveCount(0);
  const exportDownload = page.waitForEvent("download");
  await saved.getByRole("button", { name: "Export this update", exact: true }).click();
  const downloaded = await exportDownload;
  const exported = await readFile((await downloaded.path())!, "utf8");
  expect(downloaded.suggestedFilename()).toContain(first.id);
  expect(exported).toContain(JSON.stringify(first, null, 2));
  expect(exported).toContain("SYNTHETIC DEMO SNAPSHOT");
  expect(exported).toContain("not a verified filing answer");
  expect(exported).toContain(PRIVATE_FIRST_VIEW);
  expect(exported).not.toContain(PRIVATE_LATER_VIEW);
  expect(exported).toContain(String(raw.evidence_span!.source_sha256));
  await saved.scrollIntoViewIfNeeded();
  await page.screenshot({ path: "/tmp/investigations-stage28-saved-phone-20260907.png" });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

  await saved.getByRole("button", { name: "Open attached source", exact: true }).click();
  await expect(evidencePane(page)).toContainText(metric.source_quote);
  await expect(evidencePane(page)).toContainText(metric.filing.accession);
  await evidencePane(page).getByRole("region", { name: "Supporting source context", exact: true })
    .getByRole("button", { name: `Go to source ${raw.n}`, exact: true }).click();
  await expect(evidencePane(page)).toContainText("Original filing metadata");
  await evidencePane(page).getByText("Inspect the original source extract", { exact: true }).click();
  await expect(evidencePane(page).locator("pre")).toContainText(String(raw.evidence_span!.text));
  await expect(evidencePane(page).getByRole("button", { name: "Read document", exact: true })).toHaveCount(0);
  await showResearch(page);
  const retainedAnswer = saved.getByRole("article", { name: `Attached answer: ${answer.question}`, exact: true });
  await retainedAnswer.getByText("Read complete attached snapshot", { exact: true }).click();
  await expect(retainedAnswer).toContainText(answer.text);
  await retainedAnswer.getByRole("button", { name: `Open attached answer source [${pin.rootId}]`, exact: true }).click();
  await expect(evidencePane(page)).toContainText(metric.source_quote);
  await expect(counter(page)).toHaveText("Questions 0 / 40");
  expect(requests.filter((request) => request.path === "/api/answers" && request.method === "POST")).toHaveLength(0);
  expect(requests.some((request) => /Private-quartz|Private-amber|commercial%20portion|commercial\+portion/.test(request.content))).toBe(false);
});

test("a changed saved record remains readable and exports its unavailable save status without replacing the retained update", async ({ page }) => {
  const first: InvestigationVersion = { schemaVersion: 1, id: "update-retained-browser", investigationId: "investigation-retained-browser", ticker: "MSFT",
    createdAt: SAVED_AT, parentVersionIds: [], generation: 1,
    content: { title: "Retained private investigation", question: "Private-zircon-question: what did I believe then?", workingView: "Original browser-confirmed conclusion.",
      assumptions: "Assumptions remain uncertain.", openQuestions: "More sources needed.", reviewTriggers: "Review after the next publication.", attachments: [] } };
  await page.addInitScript(({ prefix, record }) => localStorage.setItem(prefix + record.id, JSON.stringify(record)), { prefix: VERSION_PREFIX, record: first });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=AAPL");
  const index = page.getByRole("region", { name: "Investigations across companies", exact: true });
  await index.getByRole("searchbox", { name: "Search investigations", exact: true }).fill("Private-zircon-question");
  const result = index.getByRole("article");
  await expect(result).toHaveCount(1);
  // Change storage after the result rendered and before click-time hydration.
  // The original in-memory immutable record must stay readable and unconfirmed.
  const changed = { ...first, content: { ...first.content, workingView: "Different content under the same immutable identity." } };
  await page.evaluate(({ key, record }) => localStorage.setItem(key, JSON.stringify(record)), { key: VERSION_PREFIX + first.id, record: changed });
  await result.getByRole("button", { name: "Open this saved update", exact: true }).click();
  const saved = page.getByRole("region", { name: "Saved investigation update", exact: true });
  await expect(saved).toContainText(first.content.workingView);
  await expect(saved).not.toContainText(changed.content.workingView);
  await expect(saved).toContainText("Save status unavailable");
  const exportDownload = page.waitForEvent("download");
  await saved.getByRole("button", { name: "Export this update", exact: true }).click();
  const exported = await readFile((await (await exportDownload).path())!, "utf8");
  expect(exported).toContain("Save status: Save status unavailable");
  expect(exported).toContain(JSON.stringify(first, null, 2));
  expect(exported).not.toContain(changed.content.workingView);
  await expect(saved.getByRole("button", { name: "Start a new draft from this update", exact: true })).toBeDisabled();
  expect(await page.evaluate((key) => JSON.parse(localStorage.getItem(key)!), VERSION_PREFIX + first.id)).toEqual(changed);
  await expect(counter(page)).toHaveText("Questions 0 / 40");
});

test("search inspects and exports the exact original draft before explicitly continuing an editor copy with later changes", async ({ page }) => {
  const draftPrefix = "fa-investigation-draft-v1:";
  const original: InvestigationDraft = { schemaVersion: 1, id: "draft-search-original", investigationId: "investigation-search-original", ticker: "MSFT",
    updatedAt: SAVED_AT, baseVersionIds: [], content: { title: "Private draft inspection", question: "Which explanation should I investigate?",
      workingView: "Private-opal-original-draft: my earlier tentative explanation.", assumptions: "Further evidence is needed.",
      openQuestions: "What is still unknown?", reviewTriggers: "Revisit after the next filing.", attachments: [] } };
  const laterView = "Private-citrine-editor-copy: a different explanation after more thought.";
  await page.addInitScript(({ prefix, draft }) => localStorage.setItem(prefix + draft.id, JSON.stringify(draft)), { prefix: draftPrefix, draft: original });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=AAPL");
  const index = page.getByRole("region", { name: "Investigations across companies", exact: true });
  await index.getByRole("searchbox", { name: "Search investigations", exact: true }).fill("Private-opal-original-draft");
  const originalResult = index.getByRole("article");
  await expect(originalResult).toHaveCount(1);
  await originalResult.getByRole("button", { name: "Open this draft", exact: true }).click();
  const inspected = page.getByRole("region", { name: "Inspected investigation draft", exact: true });
  await expect(inspected).toContainText(original.content.workingView);
  await expect(inspected.getByRole("textbox")).toHaveCount(0);
  await inspected.getByRole("button", { name: "Continue working draft", exact: true }).click();
  const editor = page.getByRole("region", { name: "Investigation working draft", exact: true });
  await editor.getByRole("textbox", { name: "My conclusion", exact: true }).fill(laterView);
  await expect(originalResult).toHaveCount(1);
  await originalResult.getByRole("button", { name: "Open this draft", exact: true }).click();
  await expect(inspected).toContainText(original.content.workingView);
  await expect(inspected).not.toContainText(laterView);
  const exportDownload = page.waitForEvent("download");
  await inspected.getByRole("button", { name: "Export inspected draft", exact: true }).click();
  const exported = await readFile((await (await exportDownload).path())!, "utf8");
  expect(exported).toContain(JSON.stringify(original, null, 2));
  expect(exported).not.toContain(laterView);
  await inspected.getByRole("button", { name: "Continue working draft", exact: true }).click();
  await expect(editor.getByRole("textbox", { name: "My conclusion", exact: true })).toHaveValue(laterView);
  expect(await page.evaluate((prefix) => Object.keys(localStorage).filter((key) => key.startsWith(prefix)).length, draftPrefix)).toBe(2);
  expect(await page.evaluate((key) => JSON.parse(localStorage.getItem(key)!), draftPrefix + original.id)).toEqual(original);
  await expect(counter(page)).toHaveText("Questions 0 / 40");
});
