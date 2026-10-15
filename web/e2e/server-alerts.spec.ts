// Phase 8 D8.5/D8.6 on the demo API. A research account is created through
// the API (the same cookie the account panel sets), a server rule is created
// in the terminal ALRT window and appears in the classic alerts pane, and the
// inbox shows an alert, records "shown" once and marks it read; /status
// renders every component; axe finds no serious or critical violations on
// ALRT or /status in either theme.
//
// The demo memory store offers no outside way to create alert events (the
// evaluator writes them; the server report names no demo fixture hook), so
// the inbox, shown and read routes are answered by route mocks that keep the
// event's state. Rules, the owner and /api/status are the real demo API.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";

import { openTerminal, run, setTheme, still, windowFor } from "./terminal-helpers";

const CSRF = { "X-Requested-With": "filings-analyst" };
const EVENT_ID = "e8e8e8e8-0000-4000-8000-000000000001";

async function createOwner(page: Page) {
  const created = await page.request.post("/api/work/owner", { headers: CSRF });
  expect(created.status()).toBe(201);
  expect(await (await page.request.get("/api/work/owner")).json()).toMatchObject({ enabled: true, linked: true, durable: false });
}

interface MockInbox { shownPosts: number; readPosts: number }

/** Serve one alert event for the given rule; shown and read keep their first time. */
async function mockInbox(page: Page, ruleId: () => string): Promise<MockInbox> {
  const counts: MockInbox = { shownPosts: 0, readPosts: 0 };
  let shownAt: string | null = null;
  let readAt: string | null = null;
  const event = () => ({
    event_id: EVENT_ID, rule_id: ruleId(), kind: "8k_items", ticker: "AAPL",
    title: "AAPL 8-K: Item 2.02 Results of Operations and Financial Condition", body: "Apple Inc. filed an 8-K listing Item 2.02 and Item 9.01.",
    accession: "0000320193-26-000101", form: "8-K", items: ["2.02", "9.01"],
    accepted_at: "2026-10-15T20:30:00Z", discovered_at: "2026-10-15T20:31:00Z", created_at: "2026-10-15T20:31:30Z",
    shown_at: shownAt, shown_channel: shownAt ? "web" : null, read_at: readAt,
    source_url: "https://www.sec.gov/Archives/edgar/data/320193/000032019326000101/0000320193-26-000101-index.htm",
    explanation: {
      rule: { rule_id: ruleId(), kind: "8k_items", ticker: "AAPL", label: "AAPL 8-K items 2.02", params: { items: ["2.02"] } },
      filing: { accession: "0000320193-26-000101", form: "8-K", items: ["2.02", "9.01"], accepted_at: "2026-10-15T20:30:00Z", company: "Apple Inc." },
      matched: { items_matched: ["2.02"], items_watched: ["2.02"] },
      checked: "The filing's Form 8-K items against the rule's items", checked_at: "2026-10-15T20:31:30Z",
    },
  });
  await page.route("**/api/alerts/inbox?*", (route: Route) => route.fulfill({ json: { events: [event()], next_cursor: null, durable: false } }));
  await page.route(`**/api/alerts/events/${EVENT_ID}/shown`, async (route: Route) => {
    counts.shownPosts += 1;
    expect(route.request().postDataJSON()).toEqual({ channel: "web" });
    expect(route.request().headers()["x-requested-with"]).toBe("filings-analyst");
    shownAt ??= new Date().toISOString();
    await route.fulfill({ json: event() });
  });
  await page.route(`**/api/alerts/events/${EVENT_ID}/read`, async (route: Route) => {
    counts.readPosts += 1;
    readAt ??= new Date().toISOString();
    await route.fulfill({ json: event() });
  });
  return counts;
}

test.beforeEach(async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo" });
  await page.setViewportSize({ width: 1440, height: 900 });
});

test("ALRT creates a server rule, shows an alert, records shown once and marks it read; the classic pane shows both", async ({ page }) => {
  test.setTimeout(60_000);
  await createOwner(page);
  let ruleId = "";
  const counts = await mockInbox(page, () => ruleId);

  await openTerminal(page);
  await run(page, "ALRT");
  const alrt = windowFor(page, "ALRT");
  await expect(alrt).toBeVisible();
  await expect(alrt).toContainText("kept in your research account");

  const form = alrt.getByRole("form", { name: "New server alert rule" });
  await form.getByLabel("Ticker", { exact: true }).fill("AAPL");
  await form.getByLabel("Rule", { exact: true }).selectOption("8k_items");
  await expect(form.getByRole("checkbox", { name: /2\.02 Results of Operations/ })).toBeChecked();
  const created = page.waitForResponse((response) => response.url().endsWith("/api/alerts/rules") && response.request().method() === "POST");
  await form.getByRole("button", { name: "Save server rule" }).click();
  const response = await created;
  expect(response.status()).toBe(201);
  ruleId = (await response.json()).rule_id;
  await expect(form.getByRole("status")).toContainText("Rule saved for AAPL");
  const rule = alrt.getByRole("article", { name: "AAPL 8-K with chosen items" });
  await expect(rule).toContainText("Items 2.02");

  // The audit trail lists the creation.
  await rule.getByRole("button", { name: "Audit trail" }).click();
  await expect(rule.getByRole("list", { name: /Audit trail for AAPL/ })).toContainText("create");

  // The inbox row carries the rule, filing, SEC times, explanation and link.
  const inbox = alrt.getByRole("region", { name: "Alert inbox" });
  const row = inbox.getByRole("article", { name: /AAPL 8-K: Item 2\.02.*unread/ });
  await expect(row).toContainText("AAPL 8-K items 2.02");
  await expect(row).toContainText("2026-10-15 20:30:00 UTC");
  await expect(row).toContainText("2026-10-15 20:31:00 UTC");
  await expect(row.getByRole("link", { name: "Open the 8-K on SEC.gov ↗" })).toHaveAttribute("href", /sec\.gov\/Archives/);
  await expect.poll(() => counts.shownPosts).toBe(1);
  await expect(row).toContainText("(web)");

  await row.getByRole("button", { name: /^Mark read:/ }).click();
  await expect(inbox.getByRole("article", { name: "AAPL 8-K: Item 2.02 Results of Operations and Financial Condition" })).toBeVisible();
  expect(counts.readPosts).toBe(1);

  // The classic pane reads the same account: the rule, and the alert already shown.
  await page.goto("/");
  await page.getByRole("button", { name: /Manage alerts/ }).click();
  const pane = page.getByRole("region", { name: "Saved source alerts" });
  await expect(pane.getByRole("region", { name: "Alert inbox" }).getByRole("article")).toHaveCount(1);
  await expect(pane.getByRole("region", { name: "Server alert rules" }).getByRole("article", { name: "AAPL 8-K with chosen items" })).toBeVisible();
  await expect(pane.getByRole("button", { name: "Save alert rule", exact: true })).toBeVisible();
  await page.waitForTimeout(500);
  expect(counts.shownPosts).toBe(1);
});

test("without a research account the classic pane keeps browser rules and makes no alert calls", async ({ page }) => {
  const alertCalls: string[] = [];
  page.on("request", (request) => { if (new URL(request.url()).pathname.startsWith("/api/alerts/")) alertCalls.push(request.url()); });
  await page.goto("/");
  await page.getByRole("button", { name: "Manage alerts", exact: true }).click();
  const pane = page.getByRole("region", { name: "Saved source alerts" });
  await expect(pane).toContainText("not linked to a research account");
  await expect(pane.getByRole("button", { name: "Save alert rule", exact: true })).toBeVisible();
  await expect(pane.getByRole("region", { name: "Alert inbox" })).toHaveCount(0);
  expect(alertCalls).toEqual([]);
});

test("/status renders every component and keeps unmeasured visible", async ({ page }) => {
  const body = await (await page.request.get("/api/status")).json();
  await page.goto("/status");
  const list = page.getByRole("list", { name: "Service components" });
  await expect(list.getByRole("listitem")).toHaveCount(Object.keys(body.components).length);
  await expect(list.getByRole("listitem", { name: /^API availability .*: Unmeasured$/ })).toContainText("unmeasured");
  await expect(page.getByRole("heading", { name: "Filings Analyst status", level: 1 })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

for (const theme of ["dark", "light"] as const) {
  test(`axe finds no serious or critical violations on ALRT and /status · ${theme}`, async ({ page }) => {
    test.setTimeout(60_000);
    await createOwner(page);
    await mockInbox(page, () => "11111111-1111-4111-8111-111111111111");
    await openTerminal(page);
    await setTheme(page, theme);
    await run(page, "ALRT");
    const alrt = windowFor(page, "ALRT");
    await expect(alrt.getByRole("region", { name: "Alert inbox" }).getByRole("article")).toHaveCount(1);
    await expect(alrt.getByRole("region", { name: "Server watchlists" })).toBeVisible();
    const blocking: string[] = [];
    const scan = async (where: string) => {
      // The opened window flashes its title bar; scan the settled colours.
      await still(page);
      const results = await new AxeBuilder({ page }).analyze();
      for (const violation of results.violations) {
        const line = `${theme}/${where}: ${violation.impact} ${violation.id} × ${violation.nodes.length} (${violation.nodes.slice(0, 3).map((node) => node.target.join(" ")).join(" | ")})`;
        if (violation.impact === "serious" || violation.impact === "critical") blocking.push(line);
        else console.log(`axe (not blocking) ${line}`);
      }
    };
    await scan("ALRT");
    await page.goto("/status");
    await expect(page.getByRole("list", { name: "Service components" })).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await scan("status");
    expect(blocking).toEqual([]);
  });
}

test("ALRT fits a 390px screen without horizontal overflow", async ({ page }) => {
  await createOwner(page);
  await mockInbox(page, () => "11111111-1111-4111-8111-111111111111");
  await page.setViewportSize({ width: 390, height: 844 });
  await openTerminal(page);
  await run(page, "ALRT");
  const alrt = windowFor(page, "ALRT");
  await expect(alrt.getByRole("region", { name: "Alert inbox" }).getByRole("article")).toHaveCount(1);
  const overflow = await alrt.locator(".tm-win-b").evaluate((body) => body.scrollWidth - body.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});
