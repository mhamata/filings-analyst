// T10 (phase 9, D9.10) on the demo API with two browser contexts, one research
// account each. Classic panel: A creates a space and a reviewer invite, B
// joins, A shares an investigation version and requests review, B approves,
// A shares a new version that supersedes it and B sees it unapproved with the
// older-approval note, A revokes B, B's space list is empty and the item path
// answers not found. Terminal TEAM window: the same flows up to the approval,
// with axe finding no serious or critical violations in either theme.
//
// Saved versions are written to each research account through the records API
// (the same request the research area's account sync sends); everything about
// spaces goes through the UI.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";

import { openTerminal, run, setTheme, still, windowFor } from "./terminal-helpers";

const CSRF = { "X-Requested-With": "filings-analyst" };
const CONFIRM = /I understand that this exact version is copied into the space, including any private notes/;

interface Saved { recordId: string; sha256: string }

async function newAccount(browser: Browser): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  const created = await page.request.post("/api/work/owner", { headers: CSRF });
  expect(created.status()).toBe(201);
  return page;
}

/** Saves one investigation version to the page's research account. */
async function saveVersion(page: Page, lineage: string, generation: number, parents: string[], workingView: string): Promise<Saved> {
  const recordId = `${lineage}-v${generation}`;
  const createdAt = new Date(Date.UTC(2026, 9, 15, 12, generation)).toISOString();
  const body = JSON.stringify({
    schemaVersion: 3, id: recordId, investigationId: lineage, ticker: "MSFT", createdAt, parentVersionIds: parents, generation,
    content: { title: "Azure margin durability", question: "Does Azure growth hold through the capex cycle?", workingView,
      assumptions: "Capex stays near guidance.", openQuestions: "", reviewTriggers: "Next 10-Q", attachments: [] },
  });
  const saved = await page.request.post("/api/work/records", { headers: CSRF, data: {
    record_id: recordId, kind: "investigation_version", subject: "MSFT", lineage_id: lineage, parent_ids: parents,
    schema_version: 3, client_created_at: createdAt, body } });
  expect(saved.status()).toBeLessThan(300);
  return { recordId, sha256: (await saved.json()).sha256 as string };
}

async function classicSpaces(page: Page): Promise<Locator> {
  await page.goto("/?ticker=MSFT");
  const index = page.getByRole("region", { name: "Investigations across companies", exact: true });
  await index.locator("summary").filter({ hasText: /^Team spaces$/ }).click();
  const panel = index.getByRole("region", { name: "Team spaces", exact: true });
  await expect(panel).toContainText("Not durable.");
  return panel;
}

async function terminalSpaces(page: Page): Promise<Locator> {
  await openTerminal(page);
  await run(page, "TEAM");
  const team = windowFor(page, "TEAM");
  await expect(team).toBeVisible();
  return team.getByRole("region", { name: "Team spaces", exact: true });
}

async function createSpace(panel: Locator, name: string, me: string): Promise<Locator> {
  await panel.locator("summary").filter({ hasText: /^Create a team space$/ }).click();
  const form = panel.getByRole("form", { name: "Create a team space" });
  await form.getByLabel("Space name").fill(name);
  await form.getByLabel("Your display name").fill(me);
  await form.getByRole("button", { name: "Create space" }).click();
  const space = panel.getByRole("region", { name: `Space ${name}` });
  await expect(space).toContainText(`You are ${me} · `);
  return space;
}

async function createInvite(space: Locator, role: string): Promise<string> {
  const form = space.getByRole("form", { name: "Create an invite" });
  await form.getByLabel("Invite role").selectOption(role);
  await form.getByRole("button", { name: "Create invite" }).click();
  const shown = space.getByRole("region", { name: "New invite code" });
  await expect(shown).toContainText("This code is shown only once.");
  const code = (await shown.getByLabel("Invite code value").textContent())!.trim();
  expect(code).toMatch(/^fai1_[a-z2-7]+$/);
  await shown.getByRole("button", { name: "I have handed over the code" }).click();
  await expect(shown).toHaveCount(0);
  return code;
}

async function joinSpace(panel: Locator, code: string, me: string, name: string): Promise<Locator> {
  await panel.locator("summary").filter({ hasText: /^Join with an invite code$/ }).click();
  const form = panel.getByRole("form", { name: "Join a team space" });
  await form.getByLabel("Invite code", { exact: true }).fill(code);
  await form.getByLabel("Your display name").fill(me);
  await form.getByRole("button", { name: "Join space" }).click();
  const space = panel.getByRole("region", { name: `Space ${name}` });
  await expect(space).toContainText(`You are ${me} · `);
  return space;
}

async function share(space: Locator, saved: Saved, supersedes: boolean): Promise<Locator> {
  await space.getByRole("button", { name: "Refresh space" }).click();
  const form = space.getByRole("form", { name: "Share a saved version" });
  await form.getByLabel("Saved version").selectOption(saved.recordId);
  await expect(form.getByRole("option", { name: new RegExp(`SHA-256 ${saved.sha256.slice(0, 12)}`) })).toHaveCount(1);
  if (supersedes) await expect(form.getByLabel("Replaces an earlier shared version")).not.toHaveValue("");
  await expect(form.getByRole("button", { name: "Share this exact version" })).toBeDisabled();
  await form.getByLabel(CONFIRM).check();
  await form.getByRole("button", { name: "Share this exact version" }).click();
  await expect(space.getByRole("region", { name: "Share a saved version" }).getByRole("status")).toContainText("Shared.");
  const item = space.getByRole("region", { name: "Shared item", exact: true });
  await expect(item).toContainText(saved.sha256.slice(0, 12));
  return item;
}

async function requestReview(item: Locator) {
  const form = item.getByRole("form", { name: "Request review" });
  await form.getByRole("combobox", { name: "Reviewer (optional)", exact: true }).selectOption({ index: 1 });
  await form.getByRole("button", { name: "Request review" }).click();
  await expect(item.getByRole("status")).toContainText("Review requested.");
  await expect(item.getByRole("region", { name: "Review trail" })).toContainText("requested review from Ben · ");
}

async function approve(space: Locator, saved: Saved): Promise<Locator> {
  await space.getByRole("button", { name: "Refresh space" }).click();
  await space.getByRole("button", { name: `Open shared item ${saved.sha256.slice(0, 12)}` }).click();
  const item = space.getByRole("region", { name: "Shared item", exact: true });
  await expect(item).toContainText("Does Azure growth hold through the capex cycle?");
  await expect(item.getByRole("region", { name: "Review trail" })).toContainText("requested review");
  await item.getByRole("button", { name: "Approve this version" }).click();
  await expect(item.getByRole("status")).toContainText(`Approved SHA-256 ${saved.sha256.slice(0, 12)}`);
  await expect(item.getByRole("region", { name: "Review trail" })).toContainText(`Ben · `);
  return item;
}

async function axeBlocking(page: Page, where: string): Promise<string[]> {
  await still(page);
  const results = await new AxeBuilder({ page }).analyze();
  const blocking: string[] = [];
  for (const violation of results.violations) {
    const line = `${where}: ${violation.impact} ${violation.id} × ${violation.nodes.length} (${violation.nodes.slice(0, 3).map((node) => node.target.join(" ")).join(" | ")})`;
    if (violation.impact === "serious" || violation.impact === "critical") blocking.push(line);
    else console.log(`axe (not blocking) ${line}`);
  }
  return blocking;
}

test.beforeEach(async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo" });
});

test("T10 classic panel: invite, join, share, review, approve, supersede, revoke", async ({ browser }) => {
  test.setTimeout(90_000);
  const lineage = `inv-t10-${Date.now().toString(36)}`;
  const a = await newAccount(browser);
  const b = await newAccount(browser);
  const v1 = await saveVersion(a, lineage, 1, [], "Growth holds; margins compress two points.");

  // A creates a space and a reviewer invite; B joins with it.
  const spaceA = await createSpace(await classicSpaces(a), "Coverage team", "Ana");
  const code = await createInvite(spaceA, "reviewer");
  const panelB = await classicSpaces(b);
  await expect(panelB).toContainText("You are not a member of any team space.");
  const spaceB = await joinSpace(panelB, code, "Ben", "Coverage team");
  await expect(spaceB.getByRole("region", { name: "Members" })).toContainText("Names are entered by members and are not verified");

  // A shares v1 and asks B to review it; B approves the exact SHA-256.
  const itemA = await share(spaceA, v1, false);
  await requestReview(itemA);
  await approve(spaceB, v1);
  await spaceA.getByRole("button", { name: "Refresh space" }).click();
  await expect(spaceA.getByRole("region", { name: "Shared items" })).toContainText("Approved");

  // A saves and shares v2, superseding v1: B sees it unreviewed, with the note.
  const v2 = await saveVersion(a, lineage, 2, [v1.recordId], "Growth holds; margins compress three points.");
  await share(spaceA, v2, true);
  await spaceB.getByRole("button", { name: "Refresh space" }).click();
  const items = spaceB.getByRole("region", { name: "Shared items" }).getByRole("listitem");
  await expect(items).toHaveCount(2);
  const latest = items.filter({ hasText: v2.sha256.slice(0, 12) });
  await expect(latest).toContainText("Not submitted for review");
  await expect(latest).toContainText("Approved version is older than the latest shared version");
  const earlier = items.filter({ hasText: v1.sha256.slice(0, 12) });
  await expect(earlier).toContainText("Approved");
  await expect(earlier).toContainText("Superseded by a newer shared version");

  // A revokes B. B's open space disappears with a plain message, the list is
  // empty, and the item path answers not found.
  const spaceId = ((await (await a.request.get("/api/work/spaces")).json()).spaces as { space_id: string }[])[0].space_id;
  const itemId = ((await (await a.request.get(`/api/work/spaces/${spaceId}/items`)).json()).items as { item_id: string }[])[0].item_id;
  await spaceA.getByRole("region", { name: "Members" }).getByRole("button", { name: /^Revoke Ben · / }).click();
  await spaceA.getByRole("region", { name: "Members" }).getByRole("button", { name: /^Confirm revoking Ben · / }).click();
  await expect(spaceA.getByRole("region", { name: "Members" }).getByRole("button", { name: /^Revoke Ben · / })).toHaveCount(0);
  await spaceB.getByRole("button", { name: "Refresh space" }).click();
  await expect(panelB.getByRole("status").filter({ hasText: "You no longer have access to Coverage team" })).toBeVisible();
  await expect(panelB.getByRole("region", { name: "Space Coverage team" })).toHaveCount(0);
  await panelB.getByRole("button", { name: "Refresh spaces" }).click();
  await expect(panelB).toContainText("You are not a member of any team space.");
  expect(((await (await b.request.get("/api/work/spaces")).json()).spaces as unknown[])).toHaveLength(0);
  const denied = await b.request.get(`/api/work/spaces/${spaceId}/items/${itemId}`);
  expect(denied.status()).toBe(404);
  expect((await denied.json()).detail?.error?.code ?? (await denied.json()).error?.code).toBe("space_not_found");

  // axe on A's classic panel with the space open.
  expect(await axeBlocking(a, "classic team spaces")).toEqual([]);
  await a.context().close();
  await b.context().close();
});

for (const theme of ["dark", "light"] as const) {
  test(`T10 terminal TEAM window: invite, join, share, review and approve · axe ${theme}`, async ({ browser }) => {
    test.setTimeout(90_000);
    const lineage = `inv-team-${theme}-${Date.now().toString(36)}`;
    const a = await newAccount(browser);
    const b = await newAccount(browser);
    const v1 = await saveVersion(a, lineage, 1, [], "Growth holds.");

    const panelA = await terminalSpaces(a);
    await setTheme(a, theme);
    const spaceA = await createSpace(panelA, "Desk review", "Ana");
    const code = await createInvite(spaceA, "reviewer");
    const spaceB = await joinSpace(await terminalSpaces(b), code, "Ben", "Desk review");
    const itemA = await share(spaceA, v1, false);
    await requestReview(itemA);
    const itemB = await approve(spaceB, v1);
    await expect(itemB).toContainText("Approved by Ben · ");

    const blocking = await axeBlocking(a, `${theme}/TEAM`);
    await setTheme(b, theme);
    blocking.push(...await axeBlocking(b, `${theme}/TEAM reviewer`));
    expect(blocking).toEqual([]);
    await a.context().close();
    await b.context().close();
  });
}
