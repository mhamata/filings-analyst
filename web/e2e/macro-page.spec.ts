// The Macro page on the demo API: Alt+6, MACRO and MAC open it; GC, ECST
// and FXC show the recorded publisher samples labelled as demo data with
// their footers; the keyboard flow works without a pointer (arrows, Enter,
// single range keys); the later market windows show their session placeholder.
import { expect, test } from "@playwright/test";

import { collectErrors, openTerminal, pageTab, run, settledAudit, windowFor } from "./terminal-helpers";

test.beforeEach(async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo" });
  await page.setViewportSize({ width: 1440, height: 900 });
});

test("Alt+6, MACRO and MAC open the Macro page", async ({ page }) => {
  await openTerminal(page);
  await page.keyboard.press("Alt+6");
  await expect(pageTab(page, /^Macro/)).toHaveAttribute("aria-selected", "true");
  await pageTab(page, /^Prep/).click();
  await run(page, "MACRO");
  await expect(pageTab(page, /^Macro/)).toHaveAttribute("aria-selected", "true");
  await pageTab(page, /^Prep/).click();
  await run(page, "MAC");
  await expect(pageTab(page, /^Macro/)).toHaveAttribute("aria-selected", "true");
});

test("GC, ECST and FXC show dated demo samples with their sources", async ({ page }) => {
  const errors = collectErrors(page);
  await openTerminal(page);
  await pageTab(page, /^Macro/).click();
  await settledAudit(page);

  const gc = windowFor(page, "GC");
  await expect(gc.getByRole("grid", { name: "Par yields and spreads" })).toBeVisible();
  await expect(gc.getByRole("row").filter({ hasText: /^10Y/ })).toContainText("5.10");
  await expect(gc.locator(".wm-foot")).toContainText("DEMO sample");
  await expect(gc.locator(".wm-foot")).toContainText("as of 2026-10-15");

  const ecst = windowFor(page, "ECST");
  await expect(ecst.locator(".wm-tile")).toHaveCount(9);
  await expect(ecst.locator(".wm-foot")).toContainText("NY Fed");
  await ecst.getByText("Notices").click();
  await expect(ecst.locator(".wm-notices")).toContainText("BLS.gov cannot vouch for the data");

  const fxc = windowFor(page, "FXC");
  await expect(fxc.locator("td[data-cell]")).toHaveCount(64);
  await expect(fxc.locator(".wm-foot")).toContainText("free from the ECB · information only");

  for (const code of ["NRG", "COT", "WMAC"]) await expect(windowFor(page, code)).toContainText(/content arrives in M[23]/);
  expect(errors).toEqual([]);
});

test("the market windows work from the keyboard alone", async ({ page }) => {
  await openTerminal(page);
  await pageTab(page, /^Macro/).click();
  await settledAudit(page);

  const gc = windowFor(page, "GC");
  const first = gc.getByRole("row").filter({ hasText: /^1M/ });
  await first.focus();
  await page.keyboard.press("ArrowDown");
  await expect(gc.getByRole("row").filter({ hasText: /^1\.5M/ })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(gc.getByRole("button", { name: "Back to the curve" })).toBeVisible();
  await page.keyboard.press("5");
  await expect(gc.getByRole("button", { name: "5Y" })).toHaveAttribute("aria-pressed", "true");

  const fxc = windowFor(page, "FXC");
  await fxc.locator('[data-cell="EURUSD"]').focus();
  await page.keyboard.press("ArrowRight");
  await expect(fxc.locator('[data-cell="EURJPY"]')).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(fxc.getByText("JPY per EUR")).toBeVisible();
  await page.keyboard.press("d");
  await expect(fxc.getByRole("button", { name: "1D %" })).toHaveAttribute("aria-pressed", "true");

  const ecst = windowFor(page, "ECST");
  await ecst.locator('[data-cell="cpi"]').focus();
  await page.keyboard.press("Enter");
  await expect(ecst.getByRole("button", { name: "Tiles" })).toBeVisible();
  await page.keyboard.press("y");
  await expect(ecst.getByRole("button", { name: "1Y" })).toHaveAttribute("aria-pressed", "true");
});
