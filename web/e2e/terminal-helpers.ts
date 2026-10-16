// Shared steps for the terminal acceptance specs (S3.5): page and window
// locators, a console-error collector, and the honest-state audit every
// window must pass (data, an explicit empty state, or a "not available"
// reason; never a render failure, a stuck loader or another issuer's data).
// Used by the demo specs in e2e/ and the local-corpus spec in e2e-corpus/.
import { expect, type Locator, type Page } from "@playwright/test";

export const PAGES: { id: string; tab: RegExp; windows: string[] }[] = [
  { id: "prep", tab: /^Prep/, windows: ["EVT", "ERN", "EE", "GUID", "NOTE", "G"] },
  { id: "live", tab: /^Live print/, windows: ["EVT", "TR", "N", "G", "QM"] },
  { id: "post", tab: /^Post-mortem/, windows: ["EVT", "EE", "CF", "FA", "NOTE"] },
  { id: "company", tab: /^Company/, windows: ["DES", "PROF", "VAL", "KPI", "FA", "OWN"] },
  { id: "market", tab: /^Market/, windows: ["QM", "CAL", "N", "G", "ECO"] },
  { id: "macro", tab: /^Macro/, windows: ["GC", "ECST", "FXC", "NRG", "COT", "WMAC"] },
];

/** Functions whose window lists several issuers by design (no window issuer). */
export const GLOBAL_FUNCTIONS = new Set(["QM", "CAL", "ECO", "GC", "ECST", "FXC", "NRG", "COT", "WMAC"]);

export const commandLine = (page: Page): Locator => page.getByRole("combobox", { name: "Command line" });
export const pageTab = (page: Page, name: RegExp): Locator => page.getByRole("tablist", { name: "Pages" }).getByRole("tab", { name });
/** Window frames on the visible page. Window bodies hold labelled sections of
 *  their own, so frames are counted by class rather than by region role. */
export const windowFrames = (page: Page): Locator => page.getByRole("tabpanel").locator("section.tm-win");
export const windowFor = (page: Page, fn: string): Locator => page.getByRole("tabpanel").getByRole("region", { name: new RegExp(`^${fn} `) });

const DIRECTORY_LOADING = /The symbol directory is still loading/;

/** Opens the terminal and waits for the symbol directory (/api/symbols), which
 *  the command line needs before it can check any ticker. */
export async function openTerminal(page: Page, path = "/terminal"): Promise<void> {
  const directory = page.waitForResponse((response) => new URL(response.url()).pathname === "/api/symbols" && response.ok());
  await page.goto(path);
  await directory;
}

/** Runs a command. Under load the directory can still be settling into the
 *  store; the line then refuses honestly ("still loading") and keeps the
 *  text, so Enter is pressed again until the refusal no longer says that. */
export async function run(page: Page, command: string): Promise<void> {
  await commandLine(page).fill(command);
  await commandLine(page).press("Enter");
  for (let attempt = 0; attempt < 20 && await page.getByRole("alert").filter({ hasText: DIRECTORY_LOADING }).count(); attempt += 1) {
    await page.waitForTimeout(250);
    await commandLine(page).fill(command);
    await commandLine(page).press("Enter");
  }
}

/** Wait until every animation and transition on the page has finished. */
export async function still(page: Page): Promise<void> {
  await page.evaluate(() => Promise.all(document.getAnimations().map((animation) => animation.finished)));
}

/** Console errors and uncaught page errors, collected from now on. */
export function collectErrors(page: Page, ignore: RegExp[] = []): string[] {
  const errors: string[] = [];
  const keep = (text: string) => { if (!ignore.some((pattern) => pattern.test(text))) errors.push(text); };
  page.on("console", (message) => { if (message.type() === "error") keep(message.text()); });
  page.on("pageerror", (error) => keep(error.message));
  return errors;
}

export async function setTheme(page: Page, theme: "dark" | "light"): Promise<void> {
  if ((await page.locator("html").getAttribute("data-theme")) !== theme) {
    await page.getByRole("button", { name: "Switch between light and dark" }).click();
  }
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
}

export async function setDensity(page: Page, density: "S" | "M" | "L"): Promise<void> {
  const button = page.getByRole("button", { name: new RegExp(`^${density} \\(`) });
  await button.click();
  await expect(button).toHaveAttribute("aria-pressed", "true");
}

export interface WindowAudit {
  label: string;
  fn: string;
  issuer: string | null;
  loading: string[];
  failures: string[];
  notAvailable: number;
  empty: number;
  textLength: number;
  bodyOverflow: number;
  renderFailed: boolean;
  text: string;
  /** Visible text minus labelled peer-comparison sections. */
  issuerText: string;
}

/** Reads every window on the visible page: its loaders, failures, honest
 *  notes, text and horizontal overflow (scrollWidth beyond clientWidth). */
export async function auditWindows(page: Page): Promise<WindowAudit[]> {
  return page.getByRole("tabpanel").evaluate((panel) => [...panel.querySelectorAll<HTMLElement>("section.tm-win")].map((frame) => {
    const label = frame.getAttribute("aria-label") ?? "";
    const body = frame.querySelector<HTMLElement>(".tm-win-b")!;
    const statuses = [...body.querySelectorAll<HTMLElement>("[role=status]")].map((node) => (node.textContent ?? "").trim());
    const text = (body.innerText ?? "").trim();
    // Peer comparisons name other issuers by design (VAL's labelled "Peer
    // medians" group); everything else must stay on the window's issuer.
    const own = body.cloneNode(true) as HTMLElement;
    own.querySelectorAll("[aria-label*='Peer' i]").forEach((node) => node.remove());
    return {
      issuerText: (own.textContent ?? "").trim(),
      label,
      fn: label.split(" ")[0],
      issuer: label.includes(" · ") ? label.split(" · ").at(-1)!.trim() : null,
      loading: statuses.filter((status) => /^Loading\b/.test(status)),
      failures: statuses.filter((status) => /could not (?:load|be loaded)|Calendar unavailable|failed to render/i.test(status)),
      notAvailable: body.querySelectorAll(".wa-na, .wb-na, [role=note]").length + (/not available|unavailable/i.test(text) ? 1 : 0),
      empty: body.querySelectorAll(".wa-empty, .wb-empty, .calendar-empty").length + (/\bno\b[^.]{0,60}\b(?:found|listed|filed|indexed|yet|rows|results|events)/i.test(text) ? 1 : 0),
      textLength: text.length,
      bodyOverflow: body.scrollWidth - body.clientWidth,
      renderFailed: /failed to render\./.test(text),
      text,
    };
  }));
}

/** Polls until no window on the page is still loading, then returns the audit. */
export async function settledAudit(page: Page, timeout = 20_000): Promise<WindowAudit[]> {
  await expect.poll(async () => (await auditWindows(page)).flatMap((audit) => audit.loading), { timeout, intervals: [250, 500, 1000] }).toEqual([]);
  // A loaded source can start a dependent request (e.g. ERN's bars); settle once more.
  await page.waitForTimeout(300);
  await expect.poll(async () => (await auditWindows(page)).flatMap((audit) => audit.loading), { timeout, intervals: [250, 500, 1000] }).toEqual([]);
  return auditWindows(page);
}

/** Tickers that look like issuer symbols in a window's visible text. */
export function tickersIn(text: string, candidates: readonly string[]): string[] {
  return candidates.filter((ticker) => new RegExp(`(?<![A-Z0-9.$-])${ticker.replace(".", "\\.")}(?![A-Z0-9])`).test(text));
}
