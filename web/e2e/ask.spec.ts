// Ask a question in demo mode: the hero gives way to the user bubble and the
// synthetic answer card, the sources disclosure expands, the counter charges,
// and rating is absent because a demo answer has no persisted query.
import { expect, test } from "@playwright/test";

import { REVENUE_QUESTION, SOURCES_TITLE, TRUST_LINE, ask, badge, counter, lastFrame, sourcesDisclosure, trustStrip } from "./helpers";

test("asks a question and reads the demo answer card", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: /Ask the filings/ })).toBeVisible();
  await expect(counter(page)).toHaveText("Questions 0 / 40");

  const streamed = page.waitForResponse(
    (response) => response.url().endsWith("/api/answers") && response.request().method() === "POST",
  );
  const card = await ask(page, REVENUE_QUESTION);
  await expect(page.getByText(REVENUE_QUESTION, { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: /Ask the filings/ })).toHaveCount(0);

  await expect(trustStrip(card)).toContainText(TRUST_LINE);
  await expect(badge(card)).toContainText("SYNTHETIC");

  const sources = sourcesDisclosure(page, card);
  const summary = sources.locator(":scope > summary");
  await expect(summary).toContainText(SOURCES_TITLE);
  await expect(sources.getByRole("article").first()).toBeHidden();
  await summary.click();
  await expect(sources.getByRole("article").first()).toBeVisible();
  await expect(sources.getByRole("button", { name: "Open evidence for source 1" })).toBeVisible();

  await expect(counter(page)).toHaveText("Questions 1 / 40");

  // A demo answer carries query_id null and can_rate false: no thumbs.
  await expect(card.getByRole("button", { name: "Helpful", exact: true })).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Not helpful", exact: true })).toHaveCount(0);
  const done = lastFrame(await (await streamed).text(), "done");
  expect(done).not.toBeNull();
  expect(done?.query_id).toBeNull();
  expect(done?.can_rate).toBe(false);
});
