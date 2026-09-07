import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page, request }) => {
  const response = await request.get("/api/runtime");
  expect((await response.json()).is_synthetic).toBe(true);
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Settings", exact: true })).toBeVisible();
});

test("keyboard tab navigation changes selection and focus in displayed order", async ({ page }) => {
  const workbench = page.getByRole("tablist", { name: "Workbench", exact: true });
  await workbench.getByRole("tab", { name: "Ask", exact: true }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(workbench.getByRole("tab", { name: "Search", exact: true })).toBeFocused();
  await expect(workbench.getByRole("tab", { name: "Search", exact: true })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("End");
  await expect(workbench.getByRole("tab", { name: "Grid", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowRight");
  await expect(workbench.getByRole("tab", { name: "Ask", exact: true })).toBeFocused();
  await page.keyboard.press("ArrowLeft");
  await expect(workbench.getByRole("tab", { name: "Grid", exact: true })).toBeFocused();
  await page.keyboard.press("Home");
  await expect(workbench.getByRole("tab", { name: "Ask", exact: true })).toBeFocused();
  const evidence = page.getByRole("tablist", { name: "Evidence pane", exact: true });
  await evidence.getByRole("tab", { name: "Company", exact: true }).focus();
  await page.keyboard.press("End");
  await expect(evidence.getByRole("tab", { name: "Reader", exact: true })).toBeFocused();
  await page.keyboard.press("Home");
  await expect(evidence.getByRole("tab", { name: "Company", exact: true })).toBeFocused();
});

test("settings traps focus, suppresses background shortcuts and restores its opener", async ({ page }) => {
  const opener = page.getByRole("button", { name: "Settings", exact: true });
  await opener.click();
  const dialog = page.getByRole("dialog", { name: "Settings", exact: true });
  const close = dialog.getByRole("button", { name: "Close settings" });
  await expect(close).toBeFocused();
  // The request fixture checks server mode; the browser still loads its own
  // runtime query before this final demo-only control joins the focus order.
  const reset = dialog.getByRole("button", { name: "Reset demo data", exact: true });
  await expect(reset).toBeVisible();
  await expect(reset).toBeEnabled();
  await expect(close).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(reset).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(close).toBeFocused();
  for (let index = 0; index < 18; index += 1) {
    await page.keyboard.press("Tab");
    await expect.poll(() => dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true);
  }
  await close.focus();
  const theme = await page.locator("html").getAttribute("data-theme");
  for (const key of ["t", "e", "2", "?", "/", "Control+k", "Meta+k"]) await page.keyboard.press(key);
  await expect(close).toBeFocused();
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme!);
  await expect(page.locator("#wtab-ask")).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(opener).toBeFocused();
  await page.keyboard.press("/");
  await expect(page.getByRole("combobox", { name: "Search companies by ticker or name" })).toBeFocused();
});

test("Follow system reacts to OS appearance changes while an explicit theme stays fixed", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("radio", { name: "Follow system" }).check();
  await page.keyboard.press("Escape");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("radio", { name: "Dark terminal" }).check();
  await page.keyboard.press("Escape");
  await page.emulateMedia({ colorScheme: "dark" });
  await page.emulateMedia({ colorScheme: "light" });
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});

test("fullscreen chart uses the shared modal trap and keeps its own chart keys", async ({ page }) => {
  await page.getByRole("tab", { name: "Chart", exact: true }).click();
  await expect(page.getByRole("tabpanel", { name: "Chart", exact: true }).getByRole("group", { name: /AAPL price chart/ })).toBeVisible();
  await page.getByRole("button", { name: "Fullscreen", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Chart workspace", exact: true });
  const exit = dialog.getByRole("button", { name: "Exit fullscreen" });
  await expect(exit).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(dialog.getByText("How these chart indicators are calculated", { exact: true })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(exit).toBeFocused();
  await page.keyboard.press("Control+k");
  await page.keyboard.press("2");
  await expect(exit).toBeFocused();
  const plot = dialog.getByRole("group", { name: /AAPL price chart/ });
  await plot.focus();
  await page.keyboard.press("Home");
  await expect(dialog.getByRole("slider", { name: "Inspect price bar" })).toHaveValue("0");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Fullscreen", exact: true })).toBeFocused();
});

test("phone settings keeps focus inside and restores mobile pane controls on close", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const opener = page.getByRole("button", { name: "Settings", exact: true });
  await opener.click();
  const dialog = page.getByRole("dialog", { name: "Settings", exact: true });
  const reset = dialog.getByRole("button", { name: "Reset demo data", exact: true });
  await expect(reset).toBeVisible();
  await expect(reset).toBeEnabled();
  await expect(dialog.getByRole("button", { name: "Close settings" })).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(reset).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(dialog.getByRole("button", { name: "Close settings" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(opener).toBeFocused();
  await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Evidence", exact: true }).click();
  await expect(page.getByRole("tablist", { name: "Evidence pane", exact: true })).toBeVisible();
});
