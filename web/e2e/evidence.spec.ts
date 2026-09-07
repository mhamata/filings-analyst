// A citation chip opens the evidence pane at that citation; ] and [ step
// through the latest answer's citations. The risk-factors fixture cites three.
import { expect, test } from "@playwright/test";

import { RISK_QUESTION, ask, evidencePane, evidenceTab } from "./helpers";

test("a citation chip opens the evidence pane and ] steps to the next citation", async ({ page }) => {
  await page.goto("/");
  await ask(page, RISK_QUESTION);
  await page.getByRole("button", { name: "Go to source 1", exact: true }).click();

  const tab = evidenceTab(page);
  await expect(tab).toHaveAttribute("aria-selected", "true");
  await expect(tab.locator(".badge")).toHaveText("1");

  const pane = evidencePane(page);
  await expect(pane).toBeVisible();
  await expect(pane).toContainText("Binding · [1]");
  await expect(pane.locator("mark").first()).toBeVisible();

  await page.keyboard.press("]");
  await expect(tab.locator(".badge")).toHaveText("2");
  await expect(pane).toContainText("Binding · [2]");

  await page.keyboard.press("]");
  await expect(pane).toContainText("Binding · [3]");

  await page.keyboard.press("[");
  await expect(pane).toContainText("Binding · [2]");
});
