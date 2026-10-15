// A10 in the mobile project (Pixel 5 device emulation: touch, mobile UA),
// narrowed to a 390px viewport: no page scrolls sideways, one window shows at
// a time with a switcher, the command bar stays on screen, the AI sheet is
// closed (off-screen and not focusable) until its button opens it with focus
// management, and the main controls are at least 44px touch targets.
import { expect, test, type Locator, type Page } from "@playwright/test";

import { collectErrors, commandLine, openTerminal, PAGES, pageTab, run, settledAudit, windowFor } from "./terminal-helpers";

test.use({ viewport: { width: 390, height: 844 } });

const sheet = (page: Page) => page.locator("aside#" + "tm-ai");
const askButton = (page: Page) => page.getByRole("button", { name: "Ask AI", exact: true });

async function tall(locator: Locator, what: string) {
  await expect(locator.first()).toBeVisible();
  const count = await locator.count();
  expect(count, `${what}: none found`).toBeGreaterThan(0);
  for (let index = 0; index < count; index += 1) {
    const box = (await locator.nth(index).boundingBox())!;
    // Rounded: the Pixel 5 device scale (2.75) leaves sub-pixel boxes such as 43.94.
    expect(Math.round(Math.min(box.width, box.height)), `${what} #${index} is ${Math.round(box.width)}×${Math.round(box.height)}`).toBeGreaterThanOrEqual(44);
  }
}

test.beforeEach(async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo" });
});

test("every page fits 390px and shows one window at a time with a switcher", async ({ page }) => {
  test.setTimeout(60_000);
  const errors = collectErrors(page);
  await page.goto("/terminal");
  for (const { tab, windows } of PAGES) {
    await pageTab(page, tab).click();
    await expect(page.locator(".tm-win:visible")).toHaveCount(1);
    const switcher = page.getByRole("navigation", { name: "Windows on this page" });
    await expect(switcher.getByRole("button")).toHaveCount(windows.length);
    for (const fn of windows) {
      await switcher.getByRole("button", { name: new RegExp(`^${fn}( |$)`) }).click();
      await expect(windowFor(page, fn)).toBeVisible();
      await expect(page.locator(".tm-win:visible")).toHaveCount(1);
      const widths = await page.evaluate(() => [document.documentElement.scrollWidth, document.body.scrollWidth, document.querySelector(".term")!.scrollWidth]);
      expect(Math.max(...widths), `${fn} on ${tab} scrolls sideways`).toBeLessThanOrEqual(390);
    }
    const audits = (await settledAudit(page)).filter((audit) => audit.textLength > 0);
    for (const audit of audits) expect(audit.renderFailed, audit.label).toBe(false);
  }
  expect(errors).toEqual([]);
});

test("the command bar stays on screen while the page scrolls", async ({ page }) => {
  await openTerminal(page);
  await page.locator(".term").evaluate((element) => element.scrollTo(0, element.scrollHeight));
  await page.mouse.wheel(0, 2000);
  await expect(commandLine(page)).toBeInViewport();
  await run(page, "MSFT DES");
  await expect(page.getByRole("region", { name: "DES Company snapshot · MSFT" })).toBeVisible();
});

test("the AI sheet is closed and unfocusable by default; its button opens it with focus and Esc returns focus", async ({ page }) => {
  await page.goto("/terminal");
  await expect(askButton(page)).toHaveAttribute("aria-expanded", "false");
  await expect(sheet(page)).toHaveAttribute("data-state", "closed");
  // Off-screen and inert: nothing inside can take focus.
  await expect(sheet(page)).not.toBeInViewport();
  expect(await sheet(page).evaluate((element) => element.inert)).toBe(true);
  // Inert content is outside the accessibility tree and refuses focus.
  await expect(sheet(page).getByRole("textbox", { name: "Ask a question" })).toHaveCount(0);
  expect(await sheet(page).locator("textarea").evaluate((element: HTMLTextAreaElement) => { element.focus(); return document.activeElement === element; })).toBe(false);

  await askButton(page).click();
  await expect(askButton(page)).toHaveAttribute("aria-expanded", "true");
  await expect(sheet(page)).toHaveAttribute("data-state", "open");
  await expect(sheet(page)).toBeInViewport();
  expect(await sheet(page).evaluate((element) => element.inert)).toBe(false);
  await expect(sheet(page).getByRole("textbox", { name: "Ask a question" })).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

  await page.keyboard.press("Escape");
  await expect(sheet(page)).toHaveAttribute("data-state", "closed");
  await expect(askButton(page)).toBeFocused();
});

test("main controls are 44px touch targets", async ({ page }) => {
  await page.goto("/terminal");
  await tall(commandLine(page), "command line");
  await tall(page.getByRole("tablist", { name: "Pages" }).getByRole("tab"), "page tab");
  await tall(page.getByRole("navigation", { name: "Windows on this page" }).getByRole("button"), "window switcher button");
  await tall(page.getByRole("group", { name: /density|text size/i }).getByRole("button"), "density button");
  const frame = page.locator(".tm-win:visible");
  await tall(frame.locator(".tm-win-h button:visible"), "window header button");
  await tall(askButton(page), "Ask AI button");
  await askButton(page).click();
  await tall(sheet(page).getByRole("button", { name: "Close the AI sheet" }), "sheet close button");
  await tall(sheet(page).getByRole("button", { name: "Send" }), "Send button");
});
