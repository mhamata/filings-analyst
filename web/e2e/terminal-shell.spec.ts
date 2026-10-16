// The v3 terminal shell at /terminal on the demo API: pages render without
// console errors, the palette refuses unknown words and opens TICKER FN,
// windows snap, swap, tile and undo, link groups drive the multi-issuer
// warning, the layout survives a reload, and 390px shows one window at a time.
import { expect, test, type Locator, type Page } from "@playwright/test";

const PAGES: { tab: RegExp; windows: string[] }[] = [
  { tab: /^Prep/, windows: ["EVT", "ERN", "EE", "GUID", "NOTE", "G"] },
  { tab: /^Live print/, windows: ["EVT", "TR", "N", "G", "QM"] },
  { tab: /^Post-mortem/, windows: ["EVT", "EE", "CF", "FA", "NOTE"] },
  { tab: /^Company/, windows: ["DES", "PROF", "VAL", "KPI", "FA", "OWN"] },
  { tab: /^Market/, windows: ["QM", "CAL", "N", "G", "ECO"] },
  { tab: /^Macro/, windows: ["GC", "ECST", "FXC", "NRG", "COT", "WMAC"] },
];

const commandLine = (page: Page) => page.getByRole("combobox", { name: "Command line" });
const windowFor = (page: Page, fn: string) => page.getByRole("tabpanel").getByRole("region", { name: new RegExp(`^${fn} `) });
// Window bodies hold labelled sections of their own (S3.2/S3.3), so window
// frames are counted by class rather than by every region in the panel.
const windowFrames = (page: Page) => page.getByRole("tabpanel").locator("section.tm-win");
const pageTab = (page: Page, name: RegExp) => page.getByRole("tablist", { name: "Pages" }).getByRole("tab", { name });
const warning = (page: Page) => page.locator(".tm-warn[role=status]");

/** Runs a command, re-pressing Enter while the directory is still loading
 *  (the line refuses honestly and keeps the text; see terminal-helpers). */
async function run(page: Page, command: string) {
  await commandLine(page).fill(command);
  await commandLine(page).press("Enter");
  for (let attempt = 0; attempt < 20 && await page.getByRole("alert").filter({ hasText: /symbol directory is still loading/ }).count(); attempt += 1) {
    await page.waitForTimeout(250);
    await commandLine(page).fill(command);
    await commandLine(page).press("Enter");
  }
}

/** Wait until window moves and resizes have finished animating. */
async function settle(page: Page) {
  await page.locator("#tm-ws").evaluate((element) => Promise.all(element.getAnimations({ subtree: true }).map((animation) => animation.finished)));
}

/** Wait until every animation and transition on the page has finished. */
async function still(page: Page) {
  await page.evaluate(() => Promise.all(document.getAnimations().map((animation) => animation.finished)));
}

/** A window's grid rect, read back from its on-screen position. */
async function gridRect(page: Page, fn: string) {
  await settle(page);
  const area = (await page.locator("#tm-ws").boundingBox())!;
  const box = (await windowFor(page, fn).boundingBox())!;
  const cw = area.width / 24;
  const ch = area.height / 12;
  return {
    x: Math.round((box.x - area.x - 4) / cw), y: Math.round((box.y - area.y - 4) / ch),
    w: Math.round((box.width + 8) / cw), h: Math.round((box.height + 8) / ch),
  };
}

async function cell(page: Page) {
  const area = (await page.locator("#tm-ws").boundingBox())!;
  return { area, cw: area.width / 24, ch: area.height / 12 };
}

/** Drag from the centre of `handle` by whole cells, checking the ghost mid-way. */
async function dragBy(page: Page, handle: Locator, columns: number, rows: number) {
  await settle(page);
  const { cw, ch } = await cell(page);
  const box = (await handle.boundingBox())!;
  const start = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  await page.mouse.move(start.x, start.y);
  await page.mouse.down();
  await page.mouse.move(start.x + (columns * cw) / 2, start.y + (rows * ch) / 2, { steps: 4 });
  await expect(page.locator(".tm-ghost")).toBeVisible();
  await expect(page.locator("#tm-ws")).toHaveClass(/dragging/);
  await page.mouse.move(start.x + columns * cw, start.y + rows * ch, { steps: 4 });
  await page.mouse.up();
  await expect(page.locator(".tm-ghost")).toBeHidden();
  await expect(page.locator("#tm-ws")).not.toHaveClass(/dragging/);
}

test.beforeEach(async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
});

test("five pages render their windows in both themes with v3 tokens and no console errors", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/terminal");
  await expect(page.getByText("Demo data · synthetic")).toBeVisible();
  await expect(page.getByRole("link", { name: "Open classic workspace" })).toHaveAttribute("href", "/");
  for (const { tab, windows } of PAGES) {
    await pageTab(page, tab).click();
    await expect(pageTab(page, tab)).toHaveAttribute("aria-selected", "true");
    await expect(windowFrames(page)).toHaveCount(windows.length);
    for (const fn of windows) {
      await expect(windowFor(page, fn)).toBeVisible();
      await expect(windowFor(page, fn)).not.toContainText("failed to render");
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  }

  const tokens = () => page.locator(".term").evaluate((element) => {
    const style = getComputedStyle(element);
    const win = getComputedStyle(element.querySelector(".tm-win")!);
    return { accent: style.getPropertyValue("--accent").trim(), text: win.getPropertyValue("--text").trim(), font: style.fontFamily };
  });
  await pageTab(page, /^Prep/).click();
  expect(await tokens()).toEqual({ accent: "#6E8BFF", text: "#E7EAF0", font: expect.stringMatching(/^Geist/) });
  await still(page);
  await page.screenshot({ path: "/tmp/s31-terminal-dark.png" });
  await page.getByRole("button", { name: "Switch between light and dark" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  expect(await tokens()).toMatchObject({ accent: "#4A5FE0", text: "#0E1420" });
  await still(page);
  await page.screenshot({ path: "/tmp/s31-terminal-light.png" });
  expect(errors).toEqual([]);

  // The classic workspace keeps IBM Plex behind the new font token.
  await page.goto("/");
  expect(await page.evaluate(() => getComputedStyle(document.body).fontFamily)).toMatch(/^"IBM Plex Sans"/);
  await expect(page.getByRole("link", { name: "Open terminal" })).toHaveAttribute("href", "/terminal");
});

test("the palette refuses an unknown symbol and opens TICKER FN with its options", async ({ page }) => {
  await page.goto("/terminal");
  const regions = windowFrames(page);
  await expect(regions).toHaveCount(6);

  await run(page, "ZZZZ DES");
  await expect(page.getByRole("alert")).toContainText("ZZZZ is not an issuer or function. Nothing changed.");
  await expect(commandLine(page)).toHaveValue("ZZZZ DES");
  await expect(regions).toHaveCount(6);

  await commandLine(page).fill("AAP");
  const options = page.getByRole("listbox", { name: "Suggestions" }).getByRole("option");
  await expect(options.first()).toContainText("AAPL");
  await expect(options.first()).toHaveAttribute("aria-selected", "true");
  await commandLine(page).press("Tab");
  await expect(commandLine(page)).toHaveValue("AAPL ");
  await commandLine(page).pressSequentially("DES");
  await commandLine(page).press("Enter");
  await expect(page.getByRole("status").filter({ hasText: "Red group → AAPL · DES Company snapshot" })).toBeVisible();
  await expect(page.getByRole("region", { name: "DES Company snapshot · AAPL" })).toContainText("Apple Inc.");

  // A4: no adjusted basis exists, so FA shows GAAP with a visible notice.
  await run(page, "MSFT FA Q ADJ");
  const fa = page.getByRole("region", { name: "FA Financial statements · MSFT" });
  await expect(fa.getByRole("group", { name: "Periods" }).getByRole("button", { name: "Quarterly" })).toHaveAttribute("aria-pressed", "true");
  await expect(fa.getByRole("group", { name: "Basis" }).getByRole("button", { pressed: true })).toHaveCount(1);
  await expect(fa.getByRole("note").filter({ hasText: "Adjusted basis not available." })).toContainText("Showing GAAP as reported.");
  await expect(fa.locator("caption").first()).toContainText("GAAP as reported");
  await expect(page.getByRole("region", { name: "EVT Earnings event · MSFT" })).toBeVisible();
});

test("a function code that is also a listed ticker means the function; $ forces the issuer and shows its coverage", async ({ page }) => {
  // The demo directory has no FA or G; add the real collisions (First
  // Advantage, Genpact) and FA's coverage as the API reports a directory
  // symbol outside the corpus.
  await page.route("**/api/symbols*", async (route) => {
    const response = await route.fetch();
    const rows = (await response.json()) as [string, string][];
    await route.fulfill({ response, json: [...rows, ["FA", "First Advantage Corporation"], ["G", "Genpact Limited"]] });
  });
  await page.route("**/api/companies/FA", (route) => route.fulfill({ json: {
    ticker: "FA", name: "First Advantage Corporation", cik: 1210677, ingested: false, indexed: false, coverage: null, examples: [],
    can_ingest: false, ingest_unavailable_reason: "Ingestion is operator-only on this deployment." } }));
  await page.goto("/terminal");
  await pageTab(page, /^Company/).click();
  await windowFor(page, "DES").click();

  await run(page, "G");
  await expect(page.getByRole("region", { name: "G Price chart · AAPL" })).toBeVisible();
  await run(page, "FA Q ADJ");
  await expect(page.getByRole("region", { name: "FA Financial statements · AAPL" }).getByRole("note").filter({ hasText: "Adjusted basis not available." })).toBeVisible();

  await windowFor(page, "DES").click();
  await run(page, "$FA DES");
  const des = page.getByRole("region", { name: "DES Company snapshot · FA" });
  await expect(des).toContainText("FA is not in the indexed corpus.");
  await expect(des).toContainText("Ingestion is operator-only on this deployment.");
  await expect(des).not.toContainText("Apple Inc.");
});

test("closing a window offers Undo in its toast, and Undo restores it in place", async ({ page }) => {
  await page.goto("/terminal");
  const before = await gridRect(page, "GUID");
  await windowFor(page, "GUID").getByRole("button", { name: "Close GUID" }).click();
  await expect(windowFor(page, "GUID")).toHaveCount(0);
  await page.locator(".tm-toast").filter({ hasText: /GUID/ }).getByRole("button", { name: "Undo" }).click();
  await expect(windowFor(page, "GUID")).toBeVisible();
  await expect.poll(() => gridRect(page, "GUID")).toEqual(before);
  await expect(windowFrames(page)).toHaveCount(6);
});

test("drags snap to the grid with a ghost, and a drop onto another window is rejected", async ({ page }) => {
  await page.goto("/terminal");
  await windowFor(page, "G").getByRole("button", { name: "Close G" }).click();
  await expect(windowFor(page, "G")).toHaveCount(0);
  const note = windowFor(page, "NOTE");
  expect(await gridRect(page, "NOTE")).toEqual({ x: 8, y: 6, w: 8, h: 6 });

  await dragBy(page, note.locator(".tm-win-t"), 8, 0);
  await expect.poll(() => gridRect(page, "NOTE")).toEqual({ x: 16, y: 6, w: 8, h: 6 });

  // Three rows up overlaps ERN and EE below their title bands: rejected.
  await dragBy(page, note.locator(".tm-win-t"), 0, -3);
  await expect(page.getByText("That space is taken. Drop on a title bar to swap.")).toBeVisible();
  await expect.poll(() => gridRect(page, "NOTE")).toEqual({ x: 16, y: 6, w: 8, h: 6 });

  // The corner handle resizes, never below 4 x 3 cells.
  await dragBy(page, note.locator(".tm-rz.se"), -10, -10);
  await expect.poll(() => gridRect(page, "NOTE")).toEqual({ x: 16, y: 6, w: 4, h: 3 });
});

test("a drop on a title bar swaps, and tile and undo restore the layout", async ({ page }) => {
  await page.goto("/terminal");
  const ern = await gridRect(page, "ERN");
  const evt = await gridRect(page, "EVT");
  const { cw } = await cell(page);
  const handle = windowFor(page, "EVT").locator(".tm-win-t");
  const from = (await handle.boundingBox())!;
  const to = (await windowFor(page, "ERN").locator(".tm-win-t").boundingBox())!;
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(from.x + from.width / 2 + cw, from.y + from.height / 2, { steps: 3 });
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 6 });
  await expect(page.locator(".tm-ghost.swap")).toBeVisible();
  await page.mouse.up();
  await expect(page.getByText("Swapped EVT and ERN.")).toBeVisible();
  await expect.poll(() => gridRect(page, "EVT")).toEqual(ern);
  await expect.poll(() => gridRect(page, "ERN")).toEqual(evt);

  const before = await Promise.all(PAGES[0].windows.map((fn) => gridRect(page, fn)));
  await page.getByRole("button", { name: "Tile open windows" }).click();
  await expect(page.getByText("Tiled 6 open windows. Nothing was opened or closed.")).toBeVisible();
  await expect(windowFrames(page)).toHaveCount(6);
  await page.getByRole("navigation", { name: "Workspace pages" }).getByRole("button", { name: "Undo" }).click();
  await expect(page.getByText("Undid: tile.")).toBeVisible();
  await expect.poll(() => Promise.all(PAGES[0].windows.map((fn) => gridRect(page, fn)))).toEqual(before);
});

test("keyboard moves, resizes, undoes, maximizes and cycles windows", async ({ page }) => {
  await page.goto("/terminal");
  await windowFor(page, "G").getByRole("button", { name: "Close G" }).click();
  await page.getByRole("navigation", { name: "Open windows" }).getByRole("button", { name: "NOTE AAPL" }).click();
  await expect(page.getByRole("navigation", { name: "Open windows" }).getByRole("button", { name: "NOTE AAPL" })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Shift+ArrowRight");
  await expect.poll(() => gridRect(page, "NOTE")).toEqual({ x: 9, y: 6, w: 8, h: 6 });
  await page.keyboard.press("Control+Shift+ArrowLeft");
  await expect.poll(() => gridRect(page, "NOTE")).toEqual({ x: 9, y: 6, w: 7, h: 6 });
  // Keyboard changes within 1.5 s are one undo step.
  await page.keyboard.press("Control+z");
  await expect.poll(() => gridRect(page, "NOTE")).toEqual({ x: 8, y: 6, w: 8, h: 6 });

  await page.keyboard.press("Control+m");
  await expect(windowFor(page, "NOTE")).toHaveClass(/max/);
  await page.keyboard.press("Control+m");
  await expect(windowFor(page, "NOTE")).not.toHaveClass(/max/);

  await page.keyboard.press("F6");
  await expect(windowFor(page, "EVT").getByRole("button", { name: /link group/ })).toBeFocused();
  await page.keyboard.press("Alt+5");
  await expect(pageTab(page, /^Market/)).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("/");
  await expect(commandLine(page)).toBeFocused();
});

test("link group changes re-target windows and drive the multi-issuer warning", async ({ page }) => {
  await page.goto("/terminal");
  await pageTab(page, /^Market/).click();
  await expect(warning(page)).toHaveText("2 issuers on this page: AAPL · MSFT");

  await windowFor(page, "G").getByRole("button", { name: /Amber link group/ }).click();
  const menu = page.getByRole("menu", { name: "Link G to a group" });
  await expect(menu.getByRole("menuitemradio", { name: /Amber · MSFT/ })).toHaveAttribute("aria-checked", "true");
  await menu.getByRole("menuitemradio", { name: /Red · AAPL/ }).click();
  await expect(warning(page)).toBeEmpty();
  await expect(page.getByRole("region", { name: "G Price chart · AAPL" })).toBeVisible();

  // Pin the chart, then move the red group: the pinned chart keeps its issuer.
  await windowFor(page, "G").getByRole("button", { name: /Red link group/ }).click();
  await page.getByRole("menuitemcheckbox", { name: "Pin to AAPL (stop following)" }).click();
  await page.getByRole("navigation", { name: "Open windows" }).getByRole("button", { name: "N AAPL" }).click();
  await run(page, "NVDA");
  await expect(page.locator(".tm-toast").filter({ hasText: "Red group → NVDA · 1 window updated · 1 kept their issuer (AAPL)." })).toBeVisible();
  await expect(page.getByRole("region", { name: "N News & filings feed · NVDA" })).toBeVisible();
  await expect(page.getByRole("region", { name: "G Price chart · AAPL" })).toBeVisible();
  await expect(warning(page)).toHaveText("2 issuers on this page: NVDA · AAPL");
});

test("the layout persists across a reload and Reset restores the defaults", async ({ page }) => {
  await page.goto("/terminal");
  await windowFor(page, "EE").getByRole("button", { name: "Close EE" }).click();
  await page.getByRole("button", { name: "L (large text)" }).click();
  await page.reload();
  await expect(windowFrames(page)).toHaveCount(5);
  await expect(page.getByRole("button", { name: "L (large text)" })).toHaveAttribute("aria-pressed", "true");

  await page.keyboard.press("?");
  const help = page.getByRole("dialog", { name: "Keyboard" });
  await expect(help).toContainText("Undo covers open, close, split, move, resize, swap, tile and keyboard moves.");
  await help.getByRole("button", { name: "Reset layout…" }).click();
  await help.getByRole("button", { name: "Reset layout", exact: true }).click();
  await expect(help).toHaveCount(0);
  await expect(windowFrames(page)).toHaveCount(6);
  expect(await page.evaluate(() => localStorage.getItem("fa-terminal-v1"))).toBeNull();
});

test.describe("390px narrow mode", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("shows one window at a time with a switcher and never scrolls sideways", async ({ page }) => {
    await page.goto("/terminal");
    for (const { tab, windows } of PAGES) {
      await pageTab(page, tab).click();
      await expect(page.locator(".tm-win:visible")).toHaveCount(1);
      const switcher = page.getByRole("navigation", { name: "Windows on this page" });
      await expect(switcher.getByRole("button")).toHaveCount(windows.length);
      const widths = await page.evaluate(() => [document.documentElement.scrollWidth, document.querySelector(".term")!.scrollWidth]);
      expect(Math.max(...widths)).toBeLessThanOrEqual(390);
    }
    await pageTab(page, /^Prep/).click();
    const switcher = page.getByRole("navigation", { name: "Windows on this page" });
    await switcher.getByRole("button", { name: "ERN AAPL" }).click();
    await expect(windowFor(page, "ERN")).toBeVisible();
    await expect(windowFor(page, "EVT")).toBeHidden();
    await expect(commandLine(page)).toBeVisible();
    await run(page, "MSFT DES");
    await expect(page.getByRole("region", { name: "DES Company snapshot · MSFT" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await still(page);
    await page.screenshot({ path: "/tmp/s31-terminal-390.png" });
  });
});
