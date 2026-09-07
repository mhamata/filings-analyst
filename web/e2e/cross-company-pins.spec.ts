import { expect, test } from "@playwright/test";
import type { DocumentOut } from "../src/features/documents/models";
import { counter, evidencePane } from "./helpers";

test("a pin saved under another active company is discoverable and restores its exact sentence without a question", async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
  let answerRequests = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/answers" && request.method() === "POST") answerRequests += 1;
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=AAPL");
  const sourceResponse = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/documents/AAPL/latest");
  await page.getByRole("button", { name: "Risk factors", exact: true }).click();
  const source = await (await sourceResponse).json() as DocumentOut;
  expect(source.is_synthetic).toBe(true);
  expect(source.filing.ticker).toBe("AAPL");
  const block = source.blocks.find((entry) => entry.kind === "paragraph")!;
  const reader = page.getByRole("tabpanel", { name: "Document", exact: true });
  const paragraph = reader.getByRole("group", { name: `Sentences in paragraph ${block.id}`, exact: true });
  const sentences = paragraph.getByRole("button", { name: /^Select sentence/ });
  // The response arrives before React replaces the opening-filing state.
  // Wait for the actual source controls, then retain the source-shape check.
  await expect(paragraph).toBeVisible();
  await expect(sentences.nth(1)).toBeVisible();
  expect(await sentences.count()).toBeGreaterThanOrEqual(2);
  const selected = (await sentences.nth(1).textContent())!;
  const start = (await sentences.first().textContent())!.length;
  await sentences.first().focus(); await page.keyboard.press("ArrowRight"); await page.keyboard.press("Enter");
  await expect(sentences.nth(1)).toHaveAttribute("aria-pressed", "true");

  const search = page.getByRole("combobox", { name: "Search companies by ticker or name", exact: true });
  await search.fill("MSFT");
  await page.getByRole("listbox", { name: "Matching companies", exact: true }).getByRole("option").filter({ hasText: "Microsoft" }).click();
  await expect(page.getByRole("contentinfo")).toContainText("Context MSFT");
  const actions = reader.getByRole("region", { name: "Selected sentence actions", exact: true });
  expect(await actions.locator("blockquote").textContent()).toBe(selected);
  await actions.getByRole("button", { name: "Pin sentence", exact: true }).click();
  await expect(actions.getByRole("status")).toContainText("Passage saved in this browser");
  const saved = await page.evaluate(() => Object.keys(localStorage).filter((key) => key.startsWith("fa-research-pin-v2:"))
    .map((key) => JSON.parse(localStorage.getItem(key)!)).filter((record) => record.pin).map((record) => record.pin));
  expect(saved).toHaveLength(1);
  expect(saved[0]).toMatchObject({ ticker: "AAPL", bundle: { ticker: "AAPL", is_synthetic: true, citations: [{ ticker: "AAPL",
    accession: source.filing.accession, document_id: source.filing.document_id, chunk_ids: block.chunk_ids,
    reader_block: block.id, reader_selection: { start, end: start + selected.length, text: selected }, snippet: selected }] } });

  await page.getByRole("tab", { name: "Ask", exact: true }).click();
  await page.getByRole("button", { name: "New conversation", exact: true }).click();
  await page.reload();
  await expect(page.getByRole("contentinfo")).toContainText("Context MSFT");
  const index = page.getByRole("region", { name: "Saved pins across companies", exact: true });
  const pin = index.getByRole("article").filter({ hasText: source.filing.accession });
  await expect(pin).toHaveCount(1);
  await expect(pin).toContainText("AAPL");
  await expect(pin).toContainText("Synthetic demo");
  await index.scrollIntoViewIfNeeded();
  await page.screenshot({ path: "/tmp/cross-company-pins-wide-20260907.png" });
  await pin.getByRole("button", { name: "Open saved source", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(evidencePane(page)).toContainText(`Binding · [${saved[0].rootId}]`);
  await expect(evidencePane(page)).toContainText(source.filing.accession);
  await expect(evidencePane(page)).toContainText(selected.trim());
  await expect(page.getByRole("contentinfo")).toContainText("Context MSFT");
  await evidencePane(page).getByRole("button", { name: "Read document", exact: true }).click();
  await expect(reader.locator(".document-meta .mono")).toHaveText(source.filing.accession);
  await expect(reader.getByRole("group", { name: `Sentences in paragraph ${block.id}`, exact: true })
    .getByRole("button", { name: /^Select sentence 2:/ })).toHaveAttribute("aria-pressed", "true");
  expect(await reader.getByRole("region", { name: "Selected sentence actions", exact: true }).locator("blockquote").textContent()).toBe(selected);

  await page.setViewportSize({ width: 390, height: 844 });
  const panes = page.getByRole("navigation", { name: "Panes", exact: true });
  await panes.getByRole("button", { name: "Navigator", exact: true }).click();
  await index.getByRole("combobox", { name: "Pins by company", exact: true }).selectOption("AAPL");
  await pin.scrollIntoViewIfNeeded();
  await page.screenshot({ path: "/tmp/cross-company-pins-phone-20260907.png" });
  await pin.getByRole("button", { name: "Open saved source", exact: true }).click();
  await expect(evidencePane(page)).toBeVisible();
  await expect(evidencePane(page)).toContainText(source.filing.accession);
  await expect(page.getByRole("contentinfo")).toContainText("Context MSFT");
  await panes.getByRole("button", { name: "Navigator", exact: true }).click();
  await pin.getByRole("button", { name: "Open AAPL notes", exact: true }).click();
  const research = page.getByRole("tabpanel", { name: "Notes & pins", exact: true });
  await expect(research.getByRole("textbox", { name: "Notes for AAPL", exact: true })).toBeVisible();
  await expect(research.getByRole("article").filter({ hasText: selected.trim() })).toContainText("Synthetic demo snapshot");
  await expect(page.getByRole("contentinfo")).toContainText("Context AAPL");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await expect(counter(page)).toHaveText("Questions 0 / 40");
  expect(answerRequests).toBe(0);
});
