import { expect, test, type Locator } from "@playwright/test";
import type { AnswerResult, Citation } from "../src/api/answers";
import type { ChangesOut } from "../src/features/changes/models";
import type { DocumentOut, FilingSearchOut } from "../src/features/documents/models";
import { answerCards, evidencePane, lastFrame } from "./helpers";

test("literal source selection survives saved research and placement while a wording question keeps both exact filings", async ({ page }) => {
  test.setTimeout(60_000);
  const runtime = await page.request.get("/api/runtime");
  expect(await runtime.json()).toMatchObject({ mode: "demo", is_synthetic: true, filing_scope_supported: true });
  // Capture only this isolated page's copy action, never the system clipboard.
  await page.addInitScript(() => Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
    writeText: async (value: string) => { Object.defineProperty(window, "__copiedPassage", { configurable: true, value }); },
  } }));
  let requests = 0;
  page.on("request", (request) => { if (request.url().endsWith("/api/answers") && request.method() === "POST") requests += 1; });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=AAPL");
  await page.getByRole("tab", { name: "Search", exact: true }).click();
  const search = page.getByRole("tabpanel", { name: "Search", exact: true });
  await search.getByLabel("Words or phrase").fill('"tariffs"');
  const searchResponse = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/search");
  await search.getByRole("button", { name: "Search filings" }).click();
  const hits = await (await searchResponse).json() as FilingSearchOut;
  expect(hits.is_synthetic).toBe(true);
  const older = hits.results.find((hit) => hit.filing.accession === "demo-AAPL-10-K-2024")!;
  expect(older).toBeTruthy();
  const result = search.getByRole("article").filter({ hasText: older.filing.accession }).first();
  const snippet = result.locator(":scope > p").first();
  expect(await snippet.textContent()).toBe(older.snippet);
  expect(await snippet.locator("mark").allTextContents()).toEqual(older.snippet.match(/tariffs/gi));
  await search.getByLabel("Words or phrase").fill("unsubmitted replacement");
  expect(await snippet.textContent()).toBe(older.snippet);
  expect(await snippet.locator("mark").allTextContents()).toEqual(older.snippet.match(/tariffs/gi));

  const documentResponse = page.waitForResponse((response) => new URL(response.url()).pathname.endsWith(`/documents/AAPL/${older.filing.accession}`));
  await result.getByRole("button", { name: "Read passage in filing" }).click();
  const source = await (await documentResponse).json() as DocumentOut;
  expect(source.filing.accession).toBe(older.filing.accession);
  const block = source.blocks.find((candidate) => candidate.kind === "paragraph")!;
  const wide = page.getByRole("tabpanel", { name: "Document", exact: true });
  const groupName = `Sentences in paragraph ${block.id}`;
  const paragraph = wide.getByRole("group", { name: groupName, exact: true });
  expect(await paragraph.textContent()).toBe(block.text);
  const sentences = paragraph.getByRole("button", { name: /^Select sentence/ });
  expect(await sentences.count()).toBeGreaterThanOrEqual(2);
  const selectedText = (await sentences.nth(1).textContent())!;
  const start = (await sentences.first().textContent())!.length;
  expect(block.text.slice(start, start + selectedText.length)).toBe(selectedText);
  await sentences.first().focus();
  await page.keyboard.press("ArrowRight");
  await expect(sentences.nth(1)).toBeFocused();
  await expect(sentences.nth(1)).toHaveAttribute("aria-pressed", "false");
  await page.keyboard.press("Enter");
  await expect(sentences.nth(1)).toBeFocused();
  await expect(sentences.nth(1)).toHaveAttribute("aria-pressed", "true");
  const actions = wide.getByRole("region", { name: "Selected sentence actions", exact: true });
  expect(await actions.locator("blockquote").textContent()).toBe(selectedText);
  await expect(actions.getByRole("button", { name: "Ask about this sentence", exact: true })).toBeEnabled();
  await actions.getByRole("button", { name: "Copy sentence with citation", exact: true }).click();
  await expect(actions.getByRole("status")).toContainText("Passage and source reference copied.");
  const copied = await page.evaluate(() => (window as unknown as { __copiedPassage: string }).__copiedPassage);
  expect(copied.startsWith(`SYNTHETIC DEMO PASSAGE\n${selectedText}\n\n`)).toBe(true);
  expect(copied).toContain(`${source.filing.ticker} · ${source.filing.form} · ${source.filing.accession} · ${source.selected_section}`);
  expect(copied).toContain(`Document ${source.filing.document_id} · Block ${block.id}`);
  expect(copied).toContain(`Selected source text offsets [${start}, ${start + selectedText.length})`);
  await actions.getByRole("button", { name: "Pin sentence", exact: true }).click();
  await expect(actions.getByRole("status")).toContainText("Passage saved in this browser");
  // Verify the durable snapshot retains the original graph identity and only
  // the selected sentence; no test-side source or answer is injected.
  const saved = await page.evaluate(() => Object.keys(localStorage).filter((key) => key.startsWith("fa-research-pin-v2:")).map((key) => JSON.parse(localStorage.getItem(key)!)));
  const pin = saved.find((record) => record.pin?.bundle?.citations?.[0]?.reader_block === block.id)?.pin;
  expect(pin).toBeTruthy();
  expect(pin.bundle.citations[0]).toMatchObject({ ticker: "AAPL", accession: source.filing.accession, document_id: source.filing.document_id,
    reader_block: block.id, chunk_ids: block.chunk_ids, snippet: selectedText, evidence_span: { text: selectedText },
    reader_selection: { start, end: start + selectedText.length, text: selectedText } });
  await actions.getByRole("button", { name: "Clear sentence selection", exact: true }).click();

  await page.getByRole("tab", { name: "Changes", exact: true }).click();
  const comparisonResponse = await page.request.get("/api/companies/AAPL/changes");
  const comparison = await comparisonResponse.json() as ChangesOut;
  expect(comparison.is_synthetic).toBe(true);
  const row = comparison.rows.find((candidate) => candidate.status === "added")!;
  expect(row.latest?.text).toBeTruthy();
  const changes = page.getByRole("region", { name: "Filing changes", exact: true });
  const rowCard = changes.getByRole("article", { name: "Added wording", exact: true }).filter({ hasText: row.latest!.text }).first();
  // Recheck runtime immediately before the only answer submission in this
  // scenario. A reused live development server must never receive this POST.
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
  const outbound = page.waitForRequest((request) => request.url().endsWith("/api/answers") && request.method() === "POST");
  const answerResponse = page.waitForResponse((response) => response.url().endsWith("/api/answers") && response.request().method() === "POST");
  await rowCard.getByRole("button", { name: "Ask about this wording", exact: true }).click();
  const request = (await outbound).postDataJSON();
  const pair = [comparison.prior!.accession, comparison.latest!.accession];
  expect(request).toMatchObject({ context_ticker: "AAPL", filing_scope: { ticker: "AAPL", accessions: pair }, enrich: false, charge: true });
  expect(request.question).toContain(JSON.stringify(row.latest!.text));
  expect(request.question).toContain("This does not establish that the subject is absent from the filing.");
  expect(request.question.length).toBeLessThanOrEqual(2000);
  const response = await answerResponse;
  expect(response.ok()).toBe(true);
  const resultAnswer = lastFrame(await response.text(), "done") as unknown as AnswerResult;
  expect(resultAnswer).toBeTruthy();
  expect(resultAnswer.is_synthetic).toBe(true);
  expect(resultAnswer.filing_scope?.ticker).toBe("AAPL");
  expect(resultAnswer.filing_scope?.accessions.slice().sort()).toEqual(pair.slice().sort());
  await expect(page.getByRole("status").filter({ hasText: /^Done$/ })).toBeVisible();
  const answer = answerCards(page).last();
  await expect(answer).toContainText("Selected filing scope · AAPL");
  if (resultAnswer.verification_failed || resultAnswer.evidence_unavailable || ["refusal", "out_of_scope"].includes(resultAnswer.route)) {
    expect(resultAnswer.citations).toEqual([]);
    await expect(answer).toContainText(/could not|cannot|unavailable|unable|refus/i);
  } else {
    expect(resultAnswer.answer).toContain("Selected synthetic source excerpts demonstrate filing scope.");
    expect(resultAnswer.citations.length).toBeGreaterThan(0);
    expect(resultAnswer.citations.every((citation: Citation) => citation.ticker === "AAPL" && pair.includes(citation.accession!))).toBe(true);
    await expect(answer).toContainText("They are not an AI-generated filing brief.");
  }
  expect(requests).toBe(1);
  await page.getByRole("button", { name: "New conversation", exact: true }).click();
  await expect(answerCards(page)).toHaveCount(0);
  await page.getByRole("tab", { name: "Notes & pins", exact: true }).click();
  const research = page.getByRole("tabpanel", { name: "Notes & pins", exact: true });
  const savedPin = research.getByRole("article").filter({ hasText: selectedText.trim() });
  await expect(savedPin).toContainText("Synthetic demo snapshot");
  await savedPin.getByRole("button", { name: "Open saved source", exact: true }).click();
  await expect(evidencePane(page)).toContainText(selectedText.trim());
  await page.getByRole("button", { name: "Show MSFT in the console", exact: true }).click();
  await evidencePane(page).getByRole("button", { name: "Read document", exact: true }).click();
  const assertSelection = async (reader: Locator) => {
    await expect(reader.locator(".document-meta .mono")).toHaveText(source.filing.accession);
    await expect(reader.getByRole("button", { name: "Latest MSFT 10-K", exact: true })).toBeVisible();
    const restored = reader.getByRole("group", { name: groupName, exact: true });
    expect(await restored.textContent()).toBe(block.text);
    await expect(restored.getByRole("button", { name: /^Select sentence 2:/ })).toHaveAttribute("aria-pressed", "true");
    expect(await reader.getByRole("region", { name: "Selected sentence actions", exact: true }).locator("blockquote").textContent()).toBe(selectedText);
  };
  await assertSelection(wide);
  await wide.getByRole("region", { name: "Selected sentence actions" }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: "/tmp/research-interactions-reader-wide-20260907.png" });
  await wide.getByRole("button", { name: "Read alongside workspace", exact: true }).click();
  const pane = page.getByRole("tabpanel", { name: "Reader", exact: true });
  await assertSelection(pane);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Evidence", exact: true }).click();
  await assertSelection(pane);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await pane.getByRole("region", { name: "Selected sentence actions" }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: "/tmp/research-interactions-reader-phone-20260907.png" });
  await pane.getByRole("button", { name: "Wide view", exact: true }).click();
  await assertSelection(wide);
  await expect(page.getByLabel("Filing content")).toHaveCount(1);
  expect(requests).toBe(1);
});
