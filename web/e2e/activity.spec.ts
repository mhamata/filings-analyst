import { expect, test } from "@playwright/test";

test("company activity keeps external headlines separate and opens exact filed events", async ({ page, request }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "News & activity", exact: true }).click();
  const activity = page.getByRole("region", { name: "AAPL company activity" });
  await expect(activity).toContainText("External headline context");
  await activity.getByRole("button", { name: "Pin headline", exact: true }).first().click();
  await expect(activity.getByRole("button", { name: "Unpin headline", exact: true })).toHaveCount(1);
  await page.reload();
  await page.getByRole("tab", { name: "News & activity", exact: true }).click();
  await expect(activity.getByRole("button", { name: "Unpin headline", exact: true })).toHaveCount(1);
  await activity.getByRole("tab", { name: "Insiders", exact: true }).click();
  await expect(activity).toContainText("Partial coverage");
  await expect(activity.locator(".activity-transaction").first()).toBeVisible();
  await activity.getByRole("tab", { name: "Events", exact: true }).click();
  const response = await request.get("/api/companies/AAPL/activity/events");
  const events = await response.json();
  const readable = events.events.find((event: {can_read: boolean}) => event.can_read);
  await activity.getByRole("button", { name: "Read exact filing", exact: true }).first().click();
  await expect(page.getByRole("tabpanel", { name: "Document", exact: true })).toContainText(readable.accession);
  await expect(page.locator("footer.status")).toContainText("Questions 0 / 40");
});

test("calendar downloads contain a real importable event and a display reminder", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  await page.getByRole("button", { name: "Economic", exact: true }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Add to calendar", exact: true }).first().click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/^demo-economic-\d{4}-\d{2}-\d{2}\.ics$/);
  const stream = await file.createReadStream();
  if (!stream) throw new Error("The calendar download was empty.");
  let content = "";
  for await (const chunk of stream) content += chunk.toString();
  expect(content).toContain("BEGIN:VCALENDAR\r\nVERSION:2.0");
  expect(content).toContain("BEGIN:VEVENT");
  expect(content).toContain("TRIGGER:-P1D");
  expect(content).toContain("SYNTHETIC DEMO EVENT");
});
