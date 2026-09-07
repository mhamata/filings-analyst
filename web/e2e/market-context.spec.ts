import { expect, test } from "@playwright/test";

test("quote details preserve the demo snapshot and its twenty-session volume calculation", async ({ page, request }) => {
  const stats = await (await request.get("/api/market/AAPL/stats")).json();
  await page.goto("/");
  // The default company Overview contains the market snapshot.
  const details = page.getByRole("region", { name: "Quote details", exact: true });
  await expect(details).toContainText("Illustrative synthetic statistics");
  const range = details.getByRole("group", { name: "Day range statistics range" });
  await expect(range).toContainText(`Statistics quote ${stats.ranges[0].value.toLocaleString("en-US", { maximumSignificantDigits: 21 })} USD`);
  const volume = details.getByRole("group", { name: "Volume context" });
  await expect(volume).toContainText("Average volume · prior 20 sessions");
  await expect(volume).toContainText(stats.volume_context.average.toLocaleString("en-US", { maximumSignificantDigits: 21 }));
  await volume.getByText("Volume window", { exact: true }).click();
  await expect(volume).toContainText(stats.volume_context.from_date);
  await expect(volume).toContainText(stats.volume_context.to_date);
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});
