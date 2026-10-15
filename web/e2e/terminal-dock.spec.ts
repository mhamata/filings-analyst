// A7–A9 on the demo API's real answer stream (CONTRACT-answers-v1): the
// dock's stage line, word count and caret while frames arrive, the verified
// answer at `answer`, rating only at `done`; the 409 and error paths keep the
// question; context follows focus or stays locked; the coverage block and an
// exact filing scope; and citation chips that open the CF reader on the cited
// passage, plus fact and derived cells with their formula and inputs.
import { expect, test, type Page } from "@playwright/test";

import { lastFrame } from "./helpers";
import { pageTab, windowFor } from "./terminal-helpers";

const RISK = "What are the main risk factors Apple lists in its latest 10-K?";
const ANALYSIS = "Analyze Apple's income statement";
const ADVICE = "Should I buy AAPL before earnings?";
const SCOPED_ACCESSION = "demo-AAPL-10-K-2025";

const dock = (page: Page) => page.getByRole("complementary", { name: "AI research" });
const composer = (page: Page) => dock(page).getByRole("textbox", { name: "Ask a question" });
const answers = (page: Page) => dock(page).locator("article.tm-a[data-answer]");
const done = (page: Page) => dock(page).getByRole("status").filter({ hasText: /^Done$/ });

async function ask(page: Page, question: string) {
  await composer(page).fill(question);
  await composer(page).press("Enter");
}

/** Ask and return the parsed final frame of the real stream. */
async function askAndRead(page: Page, question: string) {
  const before = await answers(page).count();
  const response = page.waitForResponse((candidate) => candidate.url().endsWith("/api/answers") && candidate.request().method() === "POST");
  await ask(page, question);
  const body = await (await response).text();
  await expect(answers(page)).toHaveCount(before + 1);
  await expect(done(page)).toHaveCount(before + 1);
  return { card: answers(page).nth(before), done: lastFrame(body, "done") as Record<string, any>, request: (await response).request() };
}

test.beforeEach(async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true, filing_scope_supported: true });
  await page.setViewportSize({ width: 1440, height: 900 });
});

test("streams the stage, word count and caret, then the verified answer, and offers rating only at done", async ({ page }) => {
  // Re-emit the real demo stream one frame at a time behind a gate the test
  // opens. The demo drafts no text, so two contract `progress` frames
  // ({"words": n}, never text) are added after the first status; the done
  // frame is marked rateable (demo answers are not) to show where rating appears.
  await page.addInitScript(() => {
    const original = window.fetch.bind(window);
    const gate = window as unknown as { __nextFrame: (() => void) | null };
    gate.__nextFrame = null;
    window.fetch = async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (!url.endsWith("/api/answers") || (init?.method ?? "GET") !== "POST") return original(input, init);
      const real = await original(input, init);
      const blocks = (await real.text()).split(/\n\n+/).filter((block) => block.trim());
      const first = blocks.findIndex((block) => block.startsWith("event: status"));
      blocks.splice(first + 1, 0, 'event: progress\ndata: {"words": 25}', 'event: progress\ndata: {"words": 50}');
      const last = blocks.length - 1;
      blocks[last] = blocks[last].replace('"query_id":null', '"query_id":990001').replace('"can_rate":false', '"can_rate":true');
      const encoder = new TextEncoder();
      let index = 0;
      const body = new ReadableStream<Uint8Array>({
        async pull(controller) {
          if (index >= blocks.length) { controller.close(); return; }
          await new Promise<void>((resolve) => { gate.__nextFrame = resolve; });
          controller.enqueue(encoder.encode(`${blocks[index++]}\n\n`));
        },
      });
      return new Response(body, { status: real.status, headers: real.headers });
    };
  });
  const release = async () => {
    await page.waitForFunction(() => typeof (window as unknown as { __nextFrame: unknown }).__nextFrame === "function");
    await page.evaluate(() => { const gate = window as unknown as { __nextFrame: (() => void) | null }; const next = gate.__nextFrame!; gate.__nextFrame = null; next(); });
  };

  await page.goto("/terminal");
  await expect(dock(page)).toBeVisible();
  await ask(page, RISK);
  const stage = dock(page).locator(".tm-ai-stage");
  await release(); // status
  await expect(stage).toHaveAttribute("role", "status");
  await expect(stage).toContainText("Reading the filings");
  await expect(dock(page).getByTestId("dock-caret")).toBeVisible();
  await release(); // progress 25
  await expect(stage).toContainText("25 words drafted");
  await release(); // progress 50
  await expect(stage).toContainText("50 words drafted");
  await expect(answers(page)).toHaveCount(0);

  await release(); // answer
  const card = answers(page).first();
  await expect(card).toBeVisible();
  await expect(card).toContainText("Demo answer on synthetic data");
  await expect(dock(page).getByTestId("dock-caret")).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Helpful", exact: true })).toHaveCount(0);

  await release(); // done
  await expect(done(page)).toHaveCount(1);
  await expect(card.getByRole("button", { name: "Helpful", exact: true })).toBeEnabled();
  await expect(composer(page)).toHaveValue("");
});

test("a 409 readiness refusal shows the setup banner and keeps the question in the box", async ({ page }) => {
  await page.route("**/api/answers", (route) => route.fulfill({ status: 409, json: { error: { code: "backend_unavailable", message: "Answers are not configured on this server." } } }));
  await page.goto("/terminal");
  await ask(page, RISK);
  const banner = dock(page).locator(".tm-ai-banner").filter({ hasText: "Answers are not configured on this server." });
  await expect(banner).toBeVisible();
  await expect(banner).toHaveAttribute("role", "status");
  await expect(banner).toContainText(`Your question is kept in the box: “${RISK}”`);
  await expect(composer(page)).toHaveValue(RISK);
  await expect(answers(page)).toHaveCount(0);
});

test("an error frame shows the service banner, keeps the error card and returns the question", async ({ page }) => {
  await page.route("**/api/answers", (route) => route.fulfill({
    status: 200, headers: { "content-type": "text/event-stream" },
    body: 'event: status\ndata: {"label":"Reading the filings","node":"start","draft":0}\n\n'
      + 'event: error\ndata: {"route":"service_error","error_code":"upstream_timeout","message":"The model provider timed out."}\n\n',
  }));
  await page.goto("/terminal");
  await ask(page, RISK);
  const banner = dock(page).locator(".tm-ai-banner.err");
  await expect(banner).toContainText("The model provider timed out.");
  await expect(banner).toContainText("Your question is back in the box.");
  await expect(composer(page)).toHaveValue(RISK);
  await expect(dock(page).getByRole("button", { name: /Retry/ }).first()).toBeVisible();
});

test("the dock context follows the focused window, and a lock keeps its issuer", async ({ page }) => {
  await page.goto("/terminal");
  await pageTab(page, /^Market/).click();
  const context = dock(page).getByRole("group", { name: "Question context" });
  await windowFor(page, "G").locator(".tm-win-t").click();
  await expect(context).toContainText("MSFT");
  await expect(context).toContainText("From G Price chart");
  await dock(page).getByRole("button", { name: "Follows focus" }).click();
  await expect(dock(page).getByRole("button", { name: "Locked · MSFT" })).toBeVisible();
  await windowFor(page, "N").locator(".tm-win-t").click();
  await expect(context).toContainText("MSFT");
  await expect(context).not.toContainText("AAPL");
  await dock(page).getByRole("button", { name: "Locked · MSFT" }).click();
  await expect(context).toContainText("AAPL");
  // Ctrl/Cmd+J asks about the focused window: the composer takes focus.
  await page.keyboard.press("Control+j");
  await expect(composer(page)).toBeFocused();
  await expect(composer(page)).toHaveAttribute("placeholder", /^Ask about N · AAPL/);
});

test("a grounded answer carries the coverage block; a refusal does not", async ({ page }) => {
  await page.goto("/terminal");
  const { card, done: final, request } = await askAndRead(page, RISK);
  expect(request.postDataJSON()).toMatchObject({ question: RISK, context_ticker: "AAPL" });
  expect(request.postDataJSON()).not.toHaveProperty("filing_scope");
  const coverage = card.getByRole("group", { name: "Coverage" });
  await expect(coverage).toContainText("Sources");
  await expect(coverage).toContainText(final.presentation.sources_count);
  await expect(coverage).toContainText("Company corpus · AAPL · all indexed filings");
  await expect(coverage).toContainText("Not searched for demo answers");
  await expect(coverage).toContainText("Answered");

  const refusal = await askAndRead(page, ADVICE);
  expect(refusal.done.route).toBe("refusal");
  await expect(refusal.card).toHaveClass(/refusal/);
  await expect(refusal.card.getByRole("group", { name: "Coverage" })).toHaveCount(0);
});

test("an exact filing scope is sent, enforced by the server and shown; its citation opens CF on the highlighted passage", async ({ page }) => {
  // Demo filing rows carry no accession (live rows do); give the 10-K row the
  // accession the demo answer service and reader know, so the dock can offer it.
  await page.route("**/api/companies/AAPL/filings", async (route) => {
    const response = await route.fetch();
    const data = await response.json();
    data.filings = data.filings.map((row: { form: string }) => (row.form === "10-K" ? { ...row, accession: SCOPED_ACCESSION } : row));
    await route.fulfill({ response, json: data });
  });
  await page.goto("/terminal");
  // Post-mortem already has CF; the citation re-targets it (one CF per page, D8).
  await pageTab(page, /^Post-mortem/).click();
  await windowFor(page, "FA").locator(".tm-win-t").click();
  await dock(page).getByRole("button", { name: /^Sources/ }).click();
  const scope = dock(page).getByRole("group", { name: "Source scope" });
  await scope.getByRole("checkbox", { name: new RegExp(SCOPED_ACCESSION) }).check();
  await expect(dock(page).getByRole("button", { name: /^Sources/ })).toContainText("1 exact filing");

  const { card, done: final, request } = await askAndRead(page, "Brief this filing");
  expect(request.postDataJSON()).toMatchObject({ context_ticker: "AAPL", filing_scope: { ticker: "AAPL", accessions: [SCOPED_ACCESSION] } });
  // Server-enforced: every cited passage comes from the chosen filing.
  const cited = final.citations as { n: number; accession: string; evidence_span: { text: string } }[];
  expect(cited.length).toBeGreaterThan(0);
  expect(new Set(cited.map((citation) => citation.accession))).toEqual(new Set([SCOPED_ACCESSION]));
  const coverage = card.getByRole("group", { name: "Coverage" });
  await expect(coverage).toContainText(`Exact filings · AAPL · ${SCOPED_ACCESSION}. ${final.filing_scope.message}`);
  await expect(coverage).toContainText("Off for exact-filing questions");

  // A9: the chip opens CF on the reader, scrolled to the passage and marked;
  // the marked text is the citation's evidence_span.text.
  const first = cited[0];
  await card.locator(`[data-cite="${first.n}"]`).first().click();
  const cf = page.getByRole("region", { name: "CF Filings & sources · AAPL" });
  await expect(cf).toBeVisible();
  await expect(cf).toContainText(SCOPED_ACCESSION);
  const focused = cf.locator(".document-block.focused");
  await expect(focused).toBeVisible();
  await expect(focused).toBeInViewport();
  const marked = cf.locator("mark");
  await expect(marked.first()).toBeVisible();
  const normalize = (text: string) => text.replace(/\s+/g, " ").trim();
  expect(normalize((await marked.allTextContents()).join(" "))).toBe(normalize(first.evidence_span.text));
  await expect(page.getByRole("tabpanel").locator("section.tm-win").filter({ has: page.locator(".tm-fn", { hasText: /^CF$/ }) })).toHaveCount(1);
  // Evidence screenshot: the CF reader and the dock (cropped to stay small).
  await dock(page).getByRole("button", { name: /^Sources/ }).click();
  await coverage.scrollIntoViewIfNeeded();
  await page.evaluate(() => Promise.all(document.getAnimations().map((animation) => animation.finished)));
  const from = (await cf.boundingBox())!;
  await page.screenshot({ path: "../docs/terminal/screenshots/terminal-dock.png", clip: { x: Math.max(0, from.x - 8), y: 0, width: 1440 - Math.max(0, from.x - 8), height: 900 } });
});

test("fact and derived citations show the cell, formula and inputs in the dock", async ({ page }) => {
  await page.goto("/terminal");
  const { card, done: final } = await askAndRead(page, ANALYSIS);
  expect((final.presentation.citations as { kind: string }[]).some((candidate) => candidate.kind === "fact")).toBe(true);
  const factChip = card.locator('[data-cite^="F"]').first();
  const factMarker = (await factChip.getAttribute("data-cite"))!;
  await factChip.click();
  const factDetail = dock(page).getByRole("region", { name: `Source ${factMarker} detail` });
  await expect(factDetail).toBeVisible();
  await expect(factDetail.locator("table")).toBeVisible();

  const derived = card.locator('[data-cite^="D"]').first();
  const marker = (await derived.getAttribute("data-cite"))!;
  await derived.click();
  const derivedDetail = dock(page).getByRole("region", { name: `Source ${marker} detail` });
  await expect(derivedDetail).toContainText("=");
  await expect(derivedDetail).toContainText(/÷|×|−|\+/);
  await expect(derivedDetail.locator("[data-cite], button").first()).toBeVisible();
});
