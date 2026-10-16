import { expect, test } from "@playwright/test";

// Live Macro page screenshots for the progress evidence (see the config).
const OUT = process.env.LIVE_SHOT_OUT ?? "../docs/handoffs/markets-m1";
test("macro page live screenshots", async ({ page }) => {
  const curve = page.waitForResponse((r) => r.url().includes("/api/macro/treasury/curve"), { timeout: 60_000 });
  await page.goto("/terminal");
  await page.getByRole("tab", { name: /^Macro/ }).click();
  await curve;
  await page.waitForResponse((r) => r.url().includes("/api/macro/rates"), { timeout: 60_000 }).catch(() => undefined);
  await expect.poll(async () => page.locator(".tm-win-b [role=status]").filter({ hasText: /^Loading/ }).count(), { timeout: 60_000 }).toBe(0);
  await page.waitForTimeout(1500);
  const summary = await page.evaluate(() => [...document.querySelectorAll(".wm-foot")].map((node) => (node.textContent ?? "").split("Notices")[0].trim()));
  console.log("FOOTERS", JSON.stringify(summary));
  console.log("STATES", JSON.stringify(await page.evaluate(() => [...document.querySelectorAll(".wm-line")].map((node) => node.textContent))));
  await page.screenshot({ path: `${OUT}/macro-live-dark.png` });
  for (const fn of ["GC", "ECST", "FXC"]) await page.getByRole("region", { name: new RegExp(`^${fn} `) }).screenshot({ path: `${OUT}/${fn.toLowerCase()}-live.png` });
  await page.getByRole("region", { name: /^GC / }).getByRole("row").filter({ hasText: /^10Y/ }).click();
  await page.getByRole("region", { name: /^GC / }).getByRole("button", { name: "5Y" }).click();
  await page.waitForResponse((r) => r.url().includes("/treasury/history/10Y?range=5Y"), { timeout: 60_000 }).catch(() => undefined);
  await page.waitForTimeout(1500);
  await page.getByRole("region", { name: /^GC / }).screenshot({ path: `${OUT}/gc-10y-5y-live.png` });
  await page.getByRole("button", { name: "Switch between light and dark" }).click();
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/macro-live-light.png` });
});
