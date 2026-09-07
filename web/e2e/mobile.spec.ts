// Under 960px the three panes stack behind a bottom bar (App.tsx MOBILE_PANES,
// global.css .mobiletabs). Runs in the "mobile" project only.
import { expect, test } from "@playwright/test";

import { composer } from "./helpers";

test("the bottom pane bar switches between navigator, workbench and evidence", async ({ page, isMobile }) => {
  test.skip(!isMobile, "the pane bar only exists on a narrow viewport");
  await page.goto("/");

  const bar = page.getByRole("navigation", { name: "Panes" });
  await expect(bar).toBeVisible();
  const navigatorButton = bar.getByRole("button", { name: "Navigator", exact: true });
  const workbenchButton = bar.getByRole("button", { name: "Workbench", exact: true });
  const evidenceButton = bar.getByRole("button", { name: "Evidence", exact: true });
  await expect(navigatorButton).toBeVisible();
  await expect(workbenchButton).toBeVisible();
  await expect(evidenceButton).toBeVisible();

  const navigator = page.getByRole("navigation", { name: "Navigator" });
  const workbench = page.getByRole("region", { name: "Workbench" });
  const evidencePane = page.getByRole("complementary", { name: "Evidence pane" });

  // The workbench is the resting pane.
  await expect(workbenchButton).toHaveAttribute("aria-pressed", "true");
  await expect(workbench).toBeVisible();
  await expect(navigator).toBeHidden();
  await expect(evidencePane).toBeHidden();

  await navigatorButton.click();
  await expect(navigatorButton).toHaveAttribute("aria-pressed", "true");
  await expect(navigator).toBeVisible();
  await expect(navigator).toContainText("Watchlist");
  await expect(workbench).toBeHidden();

  await evidenceButton.click();
  await expect(evidencePane).toBeVisible();
  await expect(page.getByRole("tabpanel", { name: "Company" })).toContainText("Apple Inc.");
  await expect(workbench).toBeHidden();
  await expect(navigator).toBeHidden();

  await workbenchButton.click();
  await expect(workbench).toBeVisible();
  await expect(composer(page)).toBeVisible();
  await expect(evidencePane).toBeHidden();
});

test("phone evidence Hide and the header toggle return to the selected workbench", async ({ page }) => {
  await page.goto("/");
  const workbench = page.getByRole("region", { name: "Workbench" });
  const pane = page.getByRole("complementary", { name: "Evidence pane" });
  const toggle = page.getByRole("button", { name: "Show or hide the evidence pane", exact: true });
  await toggle.click();
  await expect(pane).toBeVisible();
  await pane.getByRole("button", { name: "Hide", exact: true }).click();
  await expect(workbench).toBeVisible();
  await expect(pane).toBeHidden();
  await toggle.click();
  await expect(pane).toBeVisible();
  await toggle.click();
  await expect(workbench).toBeVisible();
  await expect(pane).toBeHidden();
});
