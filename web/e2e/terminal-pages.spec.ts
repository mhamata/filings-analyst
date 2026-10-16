// A2 on the demo API: the five terminal pages in both themes and all three
// densities render with no console errors, no horizontal overflow (page or
// window body) and no window render failure; every window settles on data,
// an explicit empty state or an explicit "not available" reason, and no
// issuer window shows another issuer's ticker.
import { expect, test } from "@playwright/test";

import {
  collectErrors, GLOBAL_FUNCTIONS, PAGES, pageTab, setDensity, setTheme, settledAudit, tickersIn, windowFrames,
} from "./terminal-helpers";

/** The default link groups (catalog DEFAULT_GROUPS) and their demo issuers. */
const GROUP_TICKERS = ["AAPL", "MSFT", "NVDA", "AMZN"];

test.beforeEach(async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
  await page.setViewportSize({ width: 1440, height: 900 });
});

for (const theme of ["dark", "light"] as const) {
  for (const density of ["S", "M", "L"] as const) {
    test(`every page renders honest windows · ${theme} · density ${density}`, async ({ page }) => {
      test.setTimeout(90_000);
      const errors = collectErrors(page);
      await page.goto("/terminal");
      await expect(page.getByText("Demo data · synthetic")).toBeVisible();
      await setTheme(page, theme);
      await setDensity(page, density);

      for (const { tab, windows } of PAGES) {
        await pageTab(page, tab).click();
        await expect(pageTab(page, tab)).toHaveAttribute("aria-selected", "true");
        await expect(windowFrames(page)).toHaveCount(windows.length);
        const audits = await settledAudit(page);
        expect(audits.map((audit) => audit.fn)).toEqual(windows);

        for (const audit of audits) {
          const where = `${audit.label} (${theme}, ${density})`;
          expect(audit.renderFailed, `${where} failed to render`).toBe(false);
          // The demo API serves every source a window reads: no source errors.
          expect(audit.failures, `${where} source failures`).toEqual([]);
          // Data, an explicit empty state or an explicit not-available reason.
          expect(audit.textLength > 60 || audit.empty + audit.notAvailable > 0, `${where} shows nothing`).toBe(true);
          expect(audit.bodyOverflow, `${where} overflows its window by ${audit.bodyOverflow}px`).toBeLessThanOrEqual(1);
          if (!GLOBAL_FUNCTIONS.has(audit.fn)) {
            expect(audit.issuer, where).not.toBeNull();
            const others = tickersIn(audit.issuerText, GROUP_TICKERS.filter((ticker) => ticker !== audit.issuer));
            expect(others, `${where} shows another issuer`).toEqual([]);
          }
        }
        const overflow = await page.evaluate(() => [document.documentElement.scrollWidth - window.innerWidth, document.querySelector(".term")!.scrollWidth - document.querySelector(".term")!.clientWidth]);
        expect(Math.max(...overflow), `${tab} page overflows horizontally`).toBeLessThanOrEqual(0);
      }
      expect(errors).toEqual([]);
    });
  }
}
