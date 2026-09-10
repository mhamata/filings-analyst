import { expect, test } from "@playwright/test";

for (const width of [390, 320]) {
  test(`the ${width}px header keeps search and all phone actions reachable`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
    let answerRequests = 0;
    page.on("request", (request) => {
      if (new URL(request.url()).pathname === "/api/answers" && request.method() === "POST") answerRequests += 1;
    });
    await page.goto("/?ticker=AAPL");
    const header = page.getByRole("banner");
    await expect(header.getByRole("heading", { name: "Filings Analyst", exact: true })).toBeAttached();
    await expect(header.getByRole("button", { name: "Toggle theme", exact: true })).toBeHidden();
    await expect(header.getByRole("button", { name: "Toggle density", exact: true })).toBeHidden();
    const input = header.getByRole("combobox", { name: "Search companies by ticker or name", exact: true });
    const inputBounds = (await input.boundingBox())!;
    expect(inputBounds.width).toBeGreaterThanOrEqual(130);
    expect(inputBounds.height).toBeGreaterThanOrEqual(44);
    let previousRight = inputBounds.x + inputBounds.width;
    for (const name of ["Show or hide the evidence pane", "Settings", "Keyboard shortcuts"]) {
      const button = header.getByRole("button", { name, exact: true });
      await expect(button).toBeVisible();
      const bounds = (await button.boundingBox())!;
      expect(bounds.width).toBeGreaterThanOrEqual(44);
      expect(bounds.height).toBeGreaterThanOrEqual(44);
      expect(bounds.x).toBeGreaterThanOrEqual(previousRight);
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
      previousRight = bounds.x + bounds.width;
    }

    await input.fill("MSFT");
    const menu = page.getByRole("listbox", { name: "Matching companies", exact: true });
    const match = menu.getByRole("option").filter({ hasText: "Microsoft" });
    await expect(match).toBeVisible();
    const menuBounds = (await menu.boundingBox())!;
    const headerBounds = (await header.boundingBox())!;
    expect(menuBounds.x).toBeGreaterThanOrEqual(0);
    expect(menuBounds.width).toBeGreaterThanOrEqual(width - 20);
    expect(menuBounds.x + menuBounds.width).toBeLessThanOrEqual(width);
    expect(menuBounds.y).toBeGreaterThanOrEqual(headerBounds.y + headerBounds.height - 1);
    if (width === 390) await page.screenshot({ path: "/tmp/mobile-header-search-20260907.png" });
    await match.click();
    await expect(page.getByRole("contentinfo")).toContainText("Context MSFT");

    const settings = header.getByRole("button", { name: "Settings", exact: true });
    await settings.click();
    const drawer = page.getByRole("dialog", { name: "Settings", exact: true });
    await drawer.getByRole("radiogroup", { name: "Theme", exact: true }).getByRole("radio", { name: "Light paper", exact: true }).check();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await drawer.getByRole("radiogroup", { name: "Density", exact: true }).getByRole("radio", { name: "Compact density", exact: true }).check();
    await expect(page.locator("html")).toHaveAttribute("data-density", "compact");
    await drawer.getByRole("button", { name: "Close settings", exact: true }).click();
    await expect(settings).toBeFocused();
    // The phone only hides duplicate buttons, so physical-keyboard shortcuts
    // remain available as well as the drawer's accessible radio controls.
    await page.keyboard.press("t");
    await page.keyboard.press("d");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await expect(page.locator("html")).toHaveAttribute("data-density", "comfortable");
    await header.getByRole("button", { name: "Keyboard shortcuts", exact: true }).click();
    const help = page.getByRole("dialog", { name: "Keyboard shortcuts", exact: true });
    await expect(help).toContainText("Toggle theme, toggle density");
    await help.getByRole("button", { name: "Close", exact: true }).click();
    await header.getByRole("button", { name: "Show or hide the evidence pane", exact: true }).click();
    await expect(page.getByRole("complementary", { name: "Evidence pane", exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect(answerRequests).toBe(0);
  });
}
