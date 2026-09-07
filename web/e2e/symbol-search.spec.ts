// The "/" hotkey focuses the command bar's symbol search; typing ranks the
// directory, the arrow keys and Enter pick a company, and the console and the
// status bar follow the new symbol.
import { expect, test } from "@playwright/test";

test("the / hotkey focuses the symbol search and the keyboard picks a company", async ({ page }) => {
  await page.goto("/");
  const search = page.getByRole("combobox", { name: "Search companies by ticker or name" });
  await expect(search).toHaveRole("combobox");
  const listbox = page.getByRole("listbox", { name: "Matching companies" });
  const status = page.getByRole("contentinfo");

  // The console starts on AAPL, so move away first to make the pick observable.
  await page.keyboard.press("/");
  await expect(search).toBeFocused();
  await page.keyboard.type("microsoft");
  await expect(listbox.getByRole("option", { name: /Microsoft Corporation/ })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(status).toContainText("Context MSFT");
  await expect(search).not.toBeFocused();

  await page.keyboard.press("/");
  await expect(search).toBeFocused();
  await page.keyboard.type("apple");
  await expect(listbox).toBeVisible();
  await expect(listbox.getByRole("option", { name: /Apple Inc\./ })).toBeVisible();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");

  await expect(status).toContainText("Context AAPL");
  await expect(page.getByRole("tabpanel", { name: "Company" })).toContainText("Apple Inc.");
  await expect(search).toHaveValue("");
  await expect(listbox).toBeHidden();
});
