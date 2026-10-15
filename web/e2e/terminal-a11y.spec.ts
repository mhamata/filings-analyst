// A11 on the demo API: an axe-core scan of every terminal page in both themes
// with zero serious or critical violations; a keyboard-only journey (open a
// function from the command line, close, move and resize a window, change a
// link group, ask AI, open a citation) with no pointer event at all;
// focus-visible; live regions; the help sheet lists every shortcut; classic
// single-key hotkeys are not bound inside the terminal.
//
// No axe rule is disabled. Moderate findings are reported in the log but do
// not fail the run (the acceptance bar is serious and critical).
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { lastFrame } from "./helpers";
import { commandLine, openTerminal, PAGES, pageTab, setTheme, settledAudit, windowFor } from "./terminal-helpers";

const SCOPED_ACCESSION = "demo-AAPL-10-K-2025";

test.beforeEach(async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo" });
  await page.setViewportSize({ width: 1440, height: 900 });
});

for (const theme of ["dark", "light"] as const) {
  test(`axe finds no serious or critical violations on any page · ${theme}`, async ({ page }) => {
    test.setTimeout(90_000);
    await page.goto("/terminal");
    await setTheme(page, theme);
    const blocking: string[] = [];
    for (const { id, tab } of PAGES) {
      await pageTab(page, tab).click();
      await settledAudit(page);
      const results = await new AxeBuilder({ page }).analyze();
      for (const violation of results.violations) {
        const line = `${theme}/${id}: ${violation.impact} ${violation.id} × ${violation.nodes.length} (${violation.nodes.slice(0, 3).map((node) => node.target.join(" ")).join(" | ")})`;
        if (violation.impact === "serious" || violation.impact === "critical") blocking.push(line);
        else console.log(`axe (not blocking) ${line}`);
      }
    }
    expect(blocking).toEqual([]);
  });
}

/** Presses Tab (or Shift+Tab) until the focused element matches `selector`. */
async function tabTo(page: Page, selector: string, { back = false, max = 80 } = {}) {
  for (let step = 0; step < max; step += 1) {
    if (await page.evaluate((query) => document.activeElement?.matches(query) ?? false, selector)) return;
    await page.keyboard.press(back ? "Shift+Tab" : "Tab");
  }
  throw new Error(`Focus never reached ${selector}`);
}

/** Enter again (keyboard only) while the line refuses because the symbol
 *  directory is still settling; the refusal keeps the typed command. */
async function enterUntilChecked(page: Page) {
  await page.keyboard.press("Enter");
  for (let attempt = 0; attempt < 20 && await page.getByRole("alert").filter({ hasText: /symbol directory is still loading/ }).count(); attempt += 1) {
    await page.waitForTimeout(250);
    await page.keyboard.press("Enter");
  }
}

/** Esc closes the command line's list or message first, then leaves the line. */
async function leaveCommandLine(page: Page) {
  for (let step = 0; step < 3 && await commandLine(page).evaluate((element) => element === document.activeElement); step += 1) await page.keyboard.press("Escape");
  await expect(commandLine(page)).not.toBeFocused();
}

const focusedWindowLabel = (page: Page) => page.evaluate(() => document.activeElement?.closest("section.tm-win")?.getAttribute("aria-label") ?? null);

async function gridRect(page: Page, fn: string) {
  await page.locator("#tm-ws").evaluate((element) => Promise.all(element.getAnimations({ subtree: true }).map((animation) => animation.finished)));
  const area = (await page.locator("#tm-ws").boundingBox())!;
  const box = (await windowFor(page, fn).boundingBox())!;
  const cw = area.width / 24;
  const ch = area.height / 12;
  return { x: Math.round((box.x - area.x - 4) / cw), y: Math.round((box.y - area.y - 4) / ch), w: Math.round((box.width + 8) / cw), h: Math.round((box.height + 8) / ch) };
}

test("a keyboard-only journey: open, close, move, resize, relink, ask AI and open a citation", async ({ page }) => {
  test.setTimeout(90_000);
  // Demo filing rows carry no accession (live rows do); give the 10-K one.
  await page.route("**/api/companies/AAPL/filings", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    data.filings = data.filings.map((row: { form: string }) => (row.form === "10-K" ? { ...row, accession: SCOPED_ACCESSION } : row));
    await route.fulfill({ response, json: data });
  });
  // Count every pointer event: the journey must not produce one.
  await page.addInitScript(() => {
    const counter = window as unknown as { __pointerEvents: number };
    counter.__pointerEvents = 0;
    for (const type of ["pointerdown", "mousedown", "click", "touchstart"]) {
      window.addEventListener(type, (event) => { if ((event as MouseEvent).detail !== 0 || type !== "click") counter.__pointerEvents += 1; }, true);
    }
  });
  await openTerminal(page);
  await expect(windowFor(page, "EVT")).toBeVisible();

  // 1. Open a function from the command line, then close it with Esc Esc.
  await page.keyboard.press("/");
  await expect(commandLine(page)).toBeFocused();
  await page.keyboard.type("G");
  await enterUntilChecked(page);
  await expect(page.getByRole("status").filter({ hasText: /G Price chart/ })).toBeVisible();
  await leaveCommandLine(page);
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(windowFor(page, "G")).toHaveCount(0);

  // 2. Focus NOTE from the command line, then move and resize it with keys.
  await page.keyboard.press("/");
  await page.keyboard.type("NOTE");
  await enterUntilChecked(page);
  await leaveCommandLine(page);
  const before = await gridRect(page, "NOTE");
  await page.keyboard.press("Shift+ArrowRight");
  await expect.poll(() => gridRect(page, "NOTE")).toEqual({ ...before, x: before.x + 1 });
  await page.keyboard.press("Control+Shift+ArrowLeft");
  await expect.poll(() => gridRect(page, "NOTE")).toEqual({ ...before, x: before.x + 1, w: before.w - 1 });

  // 3. F6 reaches a window's link button with a visible focus ring; the
  //    link menu works with arrows and Enter.
  await page.keyboard.press("F6");
  const linkButton = page.locator(":focus");
  await expect(linkButton).toHaveClass(/tm-linkbtn/);
  expect(await linkButton.evaluate((element) => { const style = getComputedStyle(element); return style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0; })).toBe(true);
  const relinked = (await focusedWindowLabel(page))!;
  expect(relinked).toMatch(/· AAPL$/);
  const fn = relinked.split(" ")[0];
  await page.keyboard.press("Enter");
  const menu = page.getByRole("menu", { name: `Link ${fn} to a group` });
  await expect(menu).toBeVisible();
  await expect(menu.getByRole("menuitemradio").first()).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(menu.getByRole("menuitemradio", { name: /Amber · MSFT/ })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("region", { name: relinked.replace(/AAPL$/, "MSFT") })).toBeVisible();
  // The multi-issuer warning is a polite live region; toasts are too.
  await expect(page.locator(".tm-warn[role=status]")).toContainText("2 issuers on this page");
  await expect(page.locator(".tm-toasts")).toHaveAttribute("aria-live", "polite");

  // 4. Ask AI about an AAPL window, with an exact filing chosen by keyboard.
  for (let step = 0; step < 8 && !/· AAPL$/.test((await focusedWindowLabel(page)) ?? ""); step += 1) await page.keyboard.press("F6");
  expect(await focusedWindowLabel(page)).toMatch(/· AAPL$/);
  await page.keyboard.press("Control+j");
  const composer = page.getByRole("complementary", { name: "AI research" }).getByRole("textbox", { name: "Ask a question" });
  await expect(composer).toBeFocused();
  await tabTo(page, "button.tm-rb-btn", { back: true });
  await page.keyboard.press("Enter");
  // Wait (without a pointer) for the issuer's filings to list in the panel. The
  // disabled web-background checkbox is visible while filings still load, so
  // wait for an enabled filing checkbox before tabbing (a race seen in S3.6).
  const filingBox = "#tm-ai-scope input[type=checkbox]:not([disabled])";
  await expect(page.locator(filingBox).first()).toBeVisible();
  await tabTo(page, filingBox);
  await expect(page.locator(":focus")).toHaveAttribute("type", "checkbox");
  await page.keyboard.press("Space");
  await expect(page.getByRole("button", { name: /^Sources/ })).toContainText("1 exact filing");
  await page.keyboard.press("Control+j");
  await expect(composer).toBeFocused();
  const response = page.waitForResponse((candidate) => candidate.url().endsWith("/api/answers") && candidate.request().method() === "POST");
  await page.keyboard.type("Brief this filing");
  await page.keyboard.press("Enter");
  const final = lastFrame(await (await response).text(), "done") as { citations: { n: number; evidence_span: { text: string } }[] };
  await expect(page.getByRole("complementary", { name: "AI research" }).getByRole("status").filter({ hasText: /^Done$/ })).toHaveCount(1);

  // 5. Reach a citation chip with Shift+Tab and open it with Enter.
  await tabTo(page, "[data-cite]", { back: true });
  const marker = (await page.locator(":focus").getAttribute("data-cite"))!;
  await page.keyboard.press("Enter");
  const cf = page.getByRole("region", { name: "CF Filings & sources · AAPL" });
  await expect(cf.locator("mark").first()).toBeVisible();
  const cited = final.citations.find((citation) => String(citation.n) === marker)!;
  const normalize = (text: string) => text.replace(/\s+/g, " ").trim();
  expect(normalize((await cf.locator("mark").allTextContents()).join(" "))).toBe(normalize(cited.evidence_span.text));

  expect(await page.evaluate(() => (window as unknown as { __pointerEvents: number }).__pointerEvents)).toBe(0);
});

test("the help sheet lists every terminal shortcut, and classic single-key hotkeys stay unbound", async ({ page }) => {
  await page.goto("/terminal");
  await expect(windowFor(page, "EVT")).toBeVisible();
  const theme = await page.locator("html").getAttribute("data-theme");
  const density = await page.locator(".term").getAttribute("data-term-density");
  // Classic hotkeys: digits switch work tabs, [ ] move panes, t/d/e/N toggle
  // classic views. None of them may act inside the terminal.
  for (const key of ["1", "2", "[", "]", "t", "d", "e", "N"]) await page.keyboard.press(key);
  await expect(pageTab(page, /^Prep/)).toHaveAttribute("aria-selected", "true");
  expect(await page.locator("html").getAttribute("data-theme")).toBe(theme);
  expect(await page.locator(".term").getAttribute("data-term-density")).toBe(density);
  await expect(page.locator("section.tm-win")).toHaveCount(6);

  await page.keyboard.press("?");
  const help = page.getByRole("dialog", { name: "Keyboard" });
  await expect(help).toBeVisible();
  for (const keys of ["`", "/", "Ctrl/⌘ K", "Alt 1–5", "F6", "Shift ←↑→↓", "Ctrl/⌘ Shift ←↑→↓", "Ctrl M", "Ctrl/⌘ Z", "Esc Esc", "Ctrl/⌘ J", "?"]) {
    await expect(help.getByText(keys, { exact: true }).first()).toBeVisible();
  }
  await expect(help).toContainText("Earnings event (EVT): a release stays the current state for 45 days; a scheduled print within 14 days takes over");
  await expect(help).toContainText("Link, pin and page changes are not undoable.");
  await page.keyboard.press("Escape");
  await expect(help).toHaveCount(0);
});
