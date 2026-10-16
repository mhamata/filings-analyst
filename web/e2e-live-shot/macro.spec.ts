import { expect, test } from "@playwright/test";

// Live Macro page screenshots for the progress evidence (see the config).
const OUT = process.env.LIVE_SHOT_OUT ?? "../docs/handoffs/markets-m1";
test("macro page live screenshots", async ({ page }) => {
  test.setTimeout(300_000);
  // A fresh server answers NRG before EIA's slow release page has been read;
  // warm it as a running server would be, so the footer carries the date.
  await expect.poll(async () => (await (await page.request.get("/api/macro/energy")).json()).release_date, { timeout: 60_000, intervals: [3000] }).toBeTruthy();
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
  for (const fn of ["GC", "ECST", "FXC", "NRG", "COT"]) await page.getByRole("region", { name: new RegExp(`^${fn} `) }).screenshot({ path: `${OUT}/${fn.toLowerCase()}-live.png` });
  await page.getByRole("region", { name: /^GC / }).getByRole("row").filter({ hasText: /^10Y/ }).click();
  await page.getByRole("region", { name: /^GC / }).getByRole("button", { name: "5Y" }).click();
  await page.waitForResponse((r) => r.url().includes("/treasury/history/10Y?range=5Y"), { timeout: 60_000 }).catch(() => undefined);
  await page.waitForTimeout(1500);
  await page.getByRole("region", { name: /^GC / }).screenshot({ path: `${OUT}/gc-10y-5y-live.png` });
  const nrg = page.getByRole("region", { name: /^NRG / });
  await nrg.getByRole("row").filter({ hasText: /^Crude ex SPR/ }).click();
  await page.waitForResponse((r) => r.url().includes("/energy/history?series=crude"), { timeout: 60_000 }).catch(() => undefined);
  await page.waitForTimeout(1500);
  await nrg.screenshot({ path: `${OUT}/nrg-crude-1y-live.png` });
  await nrg.getByRole("button", { name: "Back to the energy table" }).click();
  const cot = page.getByRole("region", { name: /^COT / });
  await cot.getByRole("row").filter({ hasText: /^10Y note/ }).click();
  await page.waitForResponse((r) => r.url().includes("/cot/history?contract=043602"), { timeout: 60_000 }).catch(() => undefined);
  await page.waitForTimeout(1500);
  await cot.screenshot({ path: `${OUT}/cot-10y-5y-live.png` });
  await cot.getByRole("button", { name: "Back to the positions" }).click();
  await page.getByRole("button", { name: "Switch between light and dark" }).click();
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/macro-live-light.png` });
});
