// Real demo answers exercise browser persistence and source reopening without
// another answer request. Clipboard writes are captured inside this isolated
// page so acceptance never changes the user's system clipboard.
import { expect, test } from "@playwright/test";
import type { AnswerResult } from "../src/api/answers";
import { ANALYSIS_QUESTION, answerCards, ask, evidencePane, lastFrame } from "./helpers";

for (const clear of ["new conversation", "reload"] as const) {
  test(`a completed report copies and saves its sources and survives ${clear} as personal research`, async ({ page }) => {
    // A reused local server must still be demo before the test submits a
    // question; accidental live preview reuse cannot spend model credits.
    const runtime = await page.request.get("/api/runtime");
    expect((await runtime.json()).mode).toBe("demo");
    await page.addInitScript(() => {
      Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
        writeText: async (text: string) => {
          Object.defineProperty(window, "__copiedAnswer", { configurable: true, value: text });
        },
      } });
    });
    let answerRequests = 0;
    page.on("request", (request) => {
      if (request.url().endsWith("/api/answers") && request.method() === "POST") answerRequests += 1;
    });
    await page.goto("/?ticker=MSFT");
    const response = page.waitForResponse((result) => result.url().endsWith("/api/answers") && result.request().method() === "POST");
    const card = await ask(page, ANALYSIS_QUESTION);
    const result = lastFrame(await (await response).text(), "done") as unknown as AnswerResult;
    expect(result.report?.ticker).toBe("MSFT");
    const report = result.report!;
    const revenue = report.headline.find((row) => row.key === "revenue")!;
    expect(revenue.latest?.unit).toBe("USD");
    expect(revenue.latest!.value).toBeGreaterThan(1_000_000_000);
    const readableRevenue = `$${(revenue.latest!.value / 1_000_000_000).toFixed(1)}B`;
    const reportRevenue = `${readableRevenue} (${revenue.latest!.value} USD)`;
    const marker = revenue.latest!.evidence_id!;

    await card.getByRole("button", { name: "Copy with citations", exact: true }).click();
    await expect(card.getByRole("status").filter({ hasText: "Answer copied with its source references" })).toBeVisible();
    const copied = await page.evaluate(() => (window as unknown as { __copiedAnswer: string }).__copiedAnswer);
    expect(copied).toContain("SYNTHETIC DEMO ANSWER");
    expect(copied).toContain("Saved under: MSFT · Original company context: MSFT");
    expect(copied).toContain(result.answer);
    expect(copied).toContain(`Report: ${report.frame.title}`);
    expect(copied).toContain(reportRevenue);
    expect(copied).toContain(revenue.latest!.period_label);
    expect(copied).toContain(revenue.prior!.period_label);
    expect(copied).toContain("Chart data");
    expect(copied).toContain(`Exact value: ${revenue.latest!.value} USD`);
    // Every supplied reference must remain in the exported source section;
    // formula arithmetic/closure adversaries are covered by the unit suite.
    const references = copied.split("Synthetic demo references").at(-1)!;
    expect(result.citations.length).toBeGreaterThan(10);
    for (const citation of result.citations) {
      expect(references, `Copied source [${citation.n}]`).toMatch(new RegExp(`^\\[${citation.n}\\] `, "m"));
    }

    await card.getByRole("button", { name: "Save answer", exact: true }).click();
    await expect(card.getByRole("status").filter({ hasText: "Answer saved in this browser under MSFT Notes & pins." })).toBeVisible();
    await page.getByRole("tab", { name: "Report", exact: true }).click();
    const completed = page.getByRole("region", { name: "Latest completed report for MSFT", exact: true });
    await expect(completed.getByTestId("report")).toBeVisible();
    await expect(completed).toContainText("From this conversation");
    await expect(completed).toContainText(readableRevenue);
    expect(answerRequests).toBe(1);
    if (clear === "new conversation") {
      await completed.getByRole("heading", { name: "Latest completed report · MSFT", exact: true }).evaluate((element) => element.scrollIntoView({ block: "start" }));
      await page.screenshot({ path: "/tmp/answer-reuse-retained-report-20260907.png" });
    }

    if (clear === "reload") {
      await page.reload();
    } else {
      // New conversation is an Ask toolbar action, not a Report blueprint.
      await page.getByRole("tab", { name: "Ask", exact: true }).click();
      await page.getByRole("button", { name: "New conversation", exact: true }).click();
    }
    await page.getByRole("tab", { name: "Report", exact: true }).click();
    await expect(completed).toContainText("Run a blueprint to create a report.");
    await expect(completed.getByTestId("report")).toHaveCount(0);
    await expect(answerCards(page)).toHaveCount(0);

    await page.getByRole("tab", { name: "Notes & pins", exact: true }).click();
    const research = page.getByRole("tabpanel", { name: "Notes & pins", exact: true });
    const saved = research.getByRole("article").filter({ has: page.getByRole("heading", { name: ANALYSIS_QUESTION, exact: true }) });
    await expect(saved).toContainText("Synthetic demo answer snapshot");
    await expect(saved).toContainText("Saved in this browser");
    await saved.getByText("Read saved answer and sources", { exact: true }).click();
    const savedReport = saved.getByRole("region", { name: "Saved report", exact: true });
    await expect(savedReport).toBeVisible();
    await expect(savedReport).toContainText(report.frame.title);
    await expect(savedReport).toContainText(readableRevenue);
    await expect(savedReport).not.toContainText(`(${revenue.latest!.value} USD)`);
    await expect(savedReport).toContainText(revenue.latest!.period_label);
    await expect(savedReport).toContainText(revenue.prior!.period_label);
    if (clear === "new conversation") {
      await savedReport.getByRole("heading", { name: report.frame.title, exact: true }).evaluate((element) => element.scrollIntoView({ block: "start" }));
      await page.screenshot({ path: "/tmp/answer-reuse-saved-report-20260907.png" });
    }
    await savedReport.getByRole("checkbox", { name: "Show exact values", exact: true }).check();
    await expect(savedReport).toContainText(reportRevenue);
    await savedReport.getByRole("button", { name: `Open saved source [${marker}]`, exact: true }).first().click();
    await expect(evidencePane(page)).toContainText(`Binding · [${marker}]`);
    await expect(evidencePane(page)).toContainText("MSFT");
    await expect(evidencePane(page)).toContainText(readableRevenue);
    await expect(answerCards(page)).toHaveCount(0);
    expect(answerRequests).toBe(1);
  });
}
