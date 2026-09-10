// Exercise the real calendar API, saved browser state and research handoff
// in the same built demo workspace the other end-to-end specs use.
import { expect, test } from "@playwright/test";

test("earnings week navigation and economic filters use the demo calendar API", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  const calendar = page.getByRole("region", { name: "Calendar workspace" });
  await expect(calendar.getByText("DEMO · SYNTHETIC SCHEDULE", { exact: true })).toBeVisible();
  await expect(calendar.getByRole("article", { name: "TSLA earnings on Oct 21, 2026" })).toBeVisible();
  await calendar.getByRole("button", { name: "Next week", exact: true }).click();
  await expect(calendar.getByRole("article", { name: "AAPL earnings on Oct 29, 2026" })).toBeVisible();
  await expect(calendar.getByRole("article", { name: "TSLA earnings on Oct 21, 2026" })).toHaveCount(0);

  await calendar.getByRole("button", { name: "Economic", exact: true }).click();
  await expect(calendar.getByRole("article", { name: /Initial jobless claims/ })).toBeVisible();
  await calendar.getByLabel("High importance only").check();
  await expect(calendar.getByRole("article", { name: /Initial jobless claims/ })).toHaveCount(0);
  await expect(calendar.getByRole("article", { name: /Consumer Price Index/ })).toBeVisible();
});

test("a saved event survives reload and a research action scopes the question to its company", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  const event = page.getByRole("article", { name: "TSLA earnings on Oct 21, 2026" });
  await event.getByRole("button", { name: "Save event", exact: true }).click();
  await page.reload();
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  await expect(event.getByRole("button", { name: "Saved in this browser", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.getByLabel("Saved only").check();
  await expect(page.getByRole("region", { name: "Calendar workspace" }).getByRole("article")).toHaveCount(1);
  const answerRequest = page.waitForRequest((request) => request.url().endsWith("/api/answers") && request.method() === "POST");
  await event.getByRole("button", { name: "Ask what changed" }).click();
  const body = (await answerRequest).postDataJSON();
  expect(body.context_ticker).toBe("TSLA");
  await expect(page.getByRole("tab", { name: "Ask", exact: true })).toHaveAttribute("aria-selected", "true");
});

test("the calendar stays usable on a phone without overflowing the page", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  const calendar = page.getByRole("region", { name: "Calendar workspace" });
  await calendar.getByRole("button", { name: "Economic", exact: true }).click();
  await expect(calendar.getByRole("article", { name: /Consumer Price Index/ })).toBeVisible();
  const layout = await page.evaluate(() => ({
    viewport: window.innerWidth,
    width: document.documentElement.scrollWidth,
    outside: Array.from(document.querySelectorAll("body *"))
      .filter((element) => element.getBoundingClientRect().right > window.innerWidth + 1)
      .slice(0, 10).map((element) => ({ tag: element.tagName, className: element.className, right: element.getBoundingClientRect().right })),
  }));
  expect(layout.width, JSON.stringify(layout)).toBeLessThanOrEqual(layout.viewport);
  const button = calendar.getByRole("button", { name: "Next week", exact: true });
  expect((await button.boundingBox())?.height).toBeGreaterThanOrEqual(44);
});

test("source details open with the keyboard on a phone while demo status stays visible", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  const status = page.getByRole("region", { name: "Calendar source status", exact: true });
  const disclosure = status.locator("details");
  await expect(status.getByText("DEMO · SYNTHETIC SCHEDULE", { exact: true })).toBeVisible();
  await expect(status.getByText(/Illustrative dates and figures/)).toBeVisible();
  await expect(disclosure).not.toHaveAttribute("open");
  await status.locator("summary").focus();
  await page.keyboard.press("Enter");
  await expect(disclosure).toHaveAttribute("open", "");
  await expect(status.getByText(/These are not verified release dates or financial figures/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.keyboard.press("Space");
  await expect(disclosure).not.toHaveAttribute("open");
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("published claims remains reachable on a phone and demo values stay unavailable", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  const calendar = page.getByRole("region", { name: "Calendar workspace" });
  await calendar.getByRole("button", { name: "Economic", exact: true }).click();
  await calendar.getByRole("button", { name: "Published readings", exact: true }).click();
  const readings = page.getByRole("region", { name: "Published economic readings" });
  await readings.getByRole("button", { name: "Jobless claims", exact: true }).click();
  await expect(readings.getByText("No verified published readings are available from this source selection.")).toBeVisible();
  await expect(readings.getByRole("button", { name: "Jobless claims", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(readings.getByRole("article", { name: "Selected published release" })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
