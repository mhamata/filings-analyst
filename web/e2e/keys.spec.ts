// Bring your own key: a string that is not an OpenAI key is rejected before
// any request, and no key text ever reaches browser storage.
import { expect, test } from "@playwright/test";

const BAD_KEY = "not-a-key";

test("a malformed key is rejected and never reaches localStorage", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Settings", exact: true }).click();

  const dialog = page.getByRole("dialog", { name: "Settings" });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("OpenAI API key").fill(BAD_KEY);
  await dialog.getByRole("button", { name: "Save key" }).click();
  await expect(dialog.getByText("That does not look like an OpenAI key.")).toBeVisible();

  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain(BAD_KEY);
  expect(await page.evaluate(() => JSON.stringify(sessionStorage))).not.toContain(BAD_KEY);
  await expect(page.getByRole("button", { name: "key · none", exact: true })).toBeVisible();
});
