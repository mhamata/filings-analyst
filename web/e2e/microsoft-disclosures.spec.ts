import { readFile } from "node:fs/promises";
import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import type { CompanyDisclosuresOut, DisclosureNarrativeMetric } from "../src/features/company-disclosures/models";
import type { DocumentOut } from "../src/features/documents/models";
import { counter, evidencePane } from "./helpers";

const captured = JSON.parse(readFileSync(new URL("../tests/fixtures/microsoft-narrative-september-2026.json", import.meta.url), "utf8")) as { narrative_metrics: DisclosureNarrativeMetric[] };

// This is an isolated interface fixture built from saved source text. Its data,
// evidence bundles and document responses are explicitly synthetic in the UI.
// It proves navigation/persistence/export behavior, not fresh SEC coverage.
function interfaceFixture(): CompanyDisclosuresOut {
  const metrics = structuredClone(captured.narrative_metrics) as unknown as DisclosureNarrativeMetric[];
  for (const metric of metrics) {
    metric.bundle.is_synthetic = true;
    metric.bundle.title = `Isolated Microsoft interface fixture · ${metric.label}`;
    metric.notes.push("Isolated interface fixture using retained source text; this test does not establish live coverage.");
  }
  const filings = [...new Map(metrics.map((metric) => [metric.filing.accession, metric.filing])).values()];
  return { ticker: "MSFT", company: "Microsoft · isolated interface fixture", tables: [], narrative_metrics: metrics,
    source: "DEMO DATA · ISOLATED MICROSOFT INTERFACE FIXTURE", coverage: "synthetic", is_synthetic: true, availability: "healthy",
    message: "Isolated interface fixture using saved source text. Live source acceptance is separate.", notes: ["Synthetic browser acceptance mode."],
    versions: filings.map((filing) => ({ accession: filing.accession, form: filing.form, filing_date: filing.filing_date,
      report_date: filing.report_date, tables: 0, narrative_metrics: metrics.filter((metric) => metric.filing.accession === filing.accession).length,
      message: "Isolated browser source observations." })) };
}

async function showCompany(page: Page) {
  if ((page.viewportSize()?.width ?? 1440) < 960) await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Evidence", exact: true }).click();
  await page.getByRole("tablist", { name: "Evidence pane", exact: true }).getByRole("tab", { name: "Company", exact: true }).click();
}

test("Microsoft quarter and annual metrics preserve context through history, source visits, saving and phone exports", async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
  const data = interfaceFixture(), metrics = data.narrative_metrics!;
  const quarter = metrics.find((metric) => metric.metric_key === "msft_cloud_revenue" && metric.period_basis === "quarterly_revenue")!;
  const annual = metrics.find((metric) => metric.metric_key === "msft_cloud_revenue" && metric.period_basis === "annual_revenue")!;
  const definitionId = quarter.supporting_evidence!.find((entry) => entry.role === "definition")!.evidence_id;
  const definition = quarter.bundle.citations.find((source) => String(source.n) === definitionId)!;
  const raw = annual.bundle.citations.find((source) => source.evidence_span?.kind === "raw_filing_source")!;
  const documentRequests: URL[] = [];
  let answerRequests = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/answers" && request.method() === "POST") answerRequests += 1;
  });
  await page.route("**/api/companies/MSFT/disclosures", (route) => route.fulfill({ json: data }));
  await page.route("**/api/documents/MSFT/**", (route) => {
    const url = new URL(route.request().url());
    const source = metrics.flatMap((metric) => metric.bundle.citations).find((citation) =>
      url.pathname.endsWith(`/${citation.accession}`) && String(citation.document_id) === url.searchParams.get("document_id")
      && Array.isArray(citation.chunk_ids) && citation.chunk_ids.includes(Number(url.searchParams.get("chunk_id")))
      && citation.evidence_span?.kind === "filing_text");
    if (!source) return route.abort();
    documentRequests.push(url);
    const filing = metrics.find((metric) => metric.filing.accession === source.accession && metric.filing.document_id === source.document_id)!.filing;
    const chunk = Number(url.searchParams.get("chunk_id")), section = source.section ?? "7";
    const blockId = `isolated-msft-${filing.document_id}-${chunk}`;
    const document: DocumentOut = { filing, documents: [{ id: filing.document_id, filename: filing.filename,
      doc_type: filing.doc_type, source_url: filing.source_url }],
      sections: [{ label: section, title: "Retained source context · isolated fixture", block_count: 1 }], selected_section: section,
      blocks: [{ id: blockId, kind: "paragraph", text: String(source.evidence_span!.chunk_content), table_rows: [], chunk_ids: [chunk] }],
      coverage: { kind: "synthetic", detail: "Isolated document fixture using retained source text.", source_verified: true },
      source: "DEMO DATA · ISOLATED DOCUMENT FIXTURE", is_synthetic: true, availability: "healthy", message: "Synthetic browser acceptance mode.",
      offset: 0, limit: 100, total_blocks: 1, has_more: false, focus_anchor: blockId, focus_text: source.snippet };
    return route.fulfill({ json: document });
  });

  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=MSFT");
  await page.getByRole("tablist", { name: "Company sections", exact: true }).getByRole("tab", { name: "Segments & KPIs", exact: true }).click();
  await page.getByRole("button", { name: "Expand company and research pane", exact: true }).click();
  const disclosures = page.getByRole("region", { name: "MSFT historical segments and operating metrics", exact: true });
  await expect(disclosures).toContainText("ISOLATED MICROSOFT INTERFACE FIXTURE");
  await disclosures.getByRole("combobox", { name: "Disclosure type", exact: true }).selectOption("operating_metrics");
  await disclosures.getByRole("combobox", { name: "Filing version", exact: true }).selectOption(quarter.filing.accession);
  const reported = disclosures.getByRole("region", { name: "Operating metrics reported in filing text", exact: true });
  await expect(reported.getByRole("article")).toHaveCount(3);
  await expect(reported).toContainText("59,300,000,000 USD · reported rounded amount");
  await expect(reported).toContainText("Quarterly revenue");
  await expect(reported).toContainText("+43% year over year");
  await expect(reported).toContainText("Unverified");

  // The exhibit value's definition is from the separately identified annual
  // filing. Reader navigation must retain that supporting source's ownership.
  await reported.getByRole("button", { name: `Open ${quarter.label} ${quarter.period_label} filing source`, exact: true }).click();
  await expect(evidencePane(page)).toContainText("Synthetic demo data");
  await evidencePane(page).getByRole("region", { name: "Supporting source context", exact: true })
    .getByRole("button", { name: `Go to source ${definitionId}`, exact: true }).click();
  await expect(evidencePane(page)).toContainText(`10-K filed ${definition.filed_date}`);
  await expect(evidencePane(page)).toContainText(String(definition.accession));
  await evidencePane(page).getByRole("button", { name: "Read document", exact: true }).click();
  await expect(page.getByLabel("Filing content", { exact: true })).toContainText(definition.snippet!);
  expect(documentRequests.at(-1)?.pathname).toBe(`/api/documents/MSFT/${definition.accession}`);
  expect(documentRequests.at(-1)?.searchParams.get("document_id")).toBe(String(definition.document_id));
  expect(documentRequests.at(-1)?.searchParams.get("chunk_id")).toBe(String((definition.chunk_ids as number[])[0]));
  await showCompany(page);
  await expect(disclosures.getByRole("combobox", { name: "Filing version", exact: true })).toHaveValue(quarter.filing.accession);
  await disclosures.getByRole("combobox", { name: "Filing version", exact: true }).selectOption(annual.filing.accession);
  await expect(reported).toContainText("214,400,000,000 USD · reported rounded amount");
  await expect(reported).toContainText("+41% year over year");
  await expect(reported).toContainText("678,000,000,000 USD · reported rounded amount");

  await disclosures.getByRole("button", { name: "Compare filing versions", exact: true }).click();
  const history = disclosures.getByRole("region", { name: "Operating metric history", exact: true });
  await expect(history.getByRole("article")).toHaveCount(6);
  const quarterHistory = history.getByRole("region", { name: "Quarterly revenue history", exact: true });
  const annualHistory = history.getByRole("region", { name: "Annual revenue history", exact: true });
  await expect(quarterHistory).toContainText("$59.3 billion");
  await expect(quarterHistory).not.toContainText("$214.4 billion");
  await expect(annualHistory).toContainText("$214.4 billion");
  await expect(annualHistory).not.toContainText("$59.3 billion");
  await expect(history.getByRole("region", { name: "Balance at the reported date history", exact: true }).getByRole("article")).toHaveCount(1);
  const unverified = history.getByRole("region", { name: "Unverified or unaligned metric observations", exact: true });
  await expect(unverified).toContainText("Observation date not established");
  await expect(unverified.getByRole("button", { name: /filing source$/ })).toBeEnabled();
  const csvDownload = page.waitForEvent("download");
  await history.getByRole("button", { name: "Export full metric history CSV", exact: true }).click();
  const csv = await readFile((await (await csvDownload).path())!, "utf8");
  expect(csv.match(/^"observation"/gm)).toHaveLength(6);
  expect(csv.match(/^"source"/gm)).toHaveLength(metrics.reduce((total, metric) => total + metric.bundle.citations.length, 0));
  for (const metric of metrics) {
    expect(csv).toContain(`"${metric.period_basis}"`);
    for (const source of metric.bundle.citations) expect(csv).toContain(JSON.stringify(source).replace(/"/g, '""'));
  }
  await page.screenshot({ path: "/tmp/microsoft-disclosures-wide-20260907.png" });

  // Save the annual value so reload must recover the complete indexed/raw
  // supporting graph independently of the disclosure response and conversation.
  await annualHistory.getByRole("button", { name: `Open ${annual.label} ${annual.period_label} ${annual.filing.accession} filing source`, exact: true }).click();
  await evidencePane(page).getByRole("button", { name: "Save source", exact: true }).click();
  await expect(evidencePane(page).getByRole("status")).toContainText("Source saved in this browser under MSFT Notes & pins.");
  await evidencePane(page).getByRole("button", { name: "Notes & pins", exact: true }).click();
  const research = page.getByRole("tabpanel", { name: "Notes & pins", exact: true });
  const note = "Personal question: compare annual Cloud growth with the quarter; keep this judgment separate from filing facts.";
  await research.getByRole("textbox", { name: "Notes for MSFT", exact: true }).fill(note);
  await expect(research).toContainText("Saved in this browser");
  await page.reload();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Evidence", exact: true }).click();
  await page.getByRole("tablist", { name: "Evidence pane", exact: true }).getByRole("tab", { name: "Notes & pins", exact: true }).click();
  await expect(research.getByRole("textbox", { name: "Notes for MSFT", exact: true })).toHaveValue(note);
  const saved = research.getByRole("article").filter({ hasText: annual.source_quote });
  await expect(saved).toHaveCount(1);
  await expect(saved).toContainText("Synthetic demo snapshot");
  const memoDownload = page.waitForEvent("download");
  await research.getByRole("button", { name: "Export memo", exact: true }).click();
  const memo = await readFile((await (await memoDownload).path())!, "utf8");
  expect(memo).toContain(note);
  expect(memo).toContain("Last successful note save:");
  expect(memo).toContain("Period label: fiscal year 2026");
  expect(memo).toContain("Period basis: annual_revenue");
  expect(memo).toContain(`Filed date: ${annual.filing.filing_date}`);
  expect(memo).toContain(`Source SHA-256: ${raw.evidence_span!.source_sha256}`);
  expect(memo).toContain("Offset basis: cached_document");
  expect(memo).toContain("Raw filing source support");
  for (const source of annual.bundle.citations) expect(memo).toContain(`[${source.n}]`);
  await saved.getByRole("button", { name: "Open saved source", exact: true }).click();
  await expect(evidencePane(page)).toContainText(annual.source_quote);
  await evidencePane(page).getByRole("region", { name: "Supporting source context", exact: true })
    .getByRole("button", { name: `Go to source ${raw.n}`, exact: true }).click();
  await expect(evidencePane(page)).toContainText("Original filing metadata");
  await expect(evidencePane(page).getByRole("button", { name: "Read document", exact: true })).toHaveCount(0);
  await evidencePane(page).getByText("Inspect the original source extract", { exact: true }).click();
  await expect(evidencePane(page).locator("pre")).toContainText(String(raw.evidence_span!.text));
  await page.screenshot({ path: "/tmp/microsoft-disclosures-raw-phone-20260907.png" });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

  await showCompany(page);
  await page.getByRole("tablist", { name: "Company sections", exact: true }).getByRole("tab", { name: "Segments & KPIs", exact: true }).click();
  await disclosures.getByRole("button", { name: "Compare filing versions", exact: true }).click();
  await expect(history.getByRole("article")).toHaveCount(6);
  await page.screenshot({ path: "/tmp/microsoft-disclosures-history-phone-20260907.png" });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await expect(counter(page)).toHaveText("Questions 0 / 40");
  expect(answerRequests).toBe(0);
});
