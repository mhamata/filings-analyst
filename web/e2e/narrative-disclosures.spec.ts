import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import type { CompanyDisclosuresOut, DisclosureNarrativeMetric } from "../src/features/company-disclosures/models";
import type { DocumentOut } from "../src/features/documents/models";
import { counter, evidencePane } from "./helpers";

// These are isolated interface-contract fixtures, not claimed SEC observations.
// Real-source extraction and source navigation are separately accepted against
// the local live corpus. Both browser fixture endpoints remain synthetic.
function metricsForYear(year: number): DisclosureNarrativeMetric[] {
  const annual = year === 2025;
  const month = annual ? "December" : "June";
  const filing = { ticker: "META", company: "Meta Platforms · synthetic fixture", cik: 1326801,
    accession: `demo-meta-prose-${year}`, form: annual ? "10-K" : "10-Q", filing_date: annual ? "2026-01-29" : "2026-07-30",
    report_date: annual ? "2025-12-31" : "2026-06-30", document_id: year, filename: `demo-meta-prose-${year}.htm`, doc_type: "primary", source_url: null };
  return [
    { metric_key: "meta_dap" as const, label: "Family daily active people (DAP)", printed: "3.00 billion", value: 3_000_000_000,
      unit: "people", period_label: `${month} ${year}`, period_basis: "monthly_average" as const,
      quote: `Synthetic fixture: DAP was 3.00 billion on average for ${month} ${year}.` },
    { metric_key: "meta_ad_impressions_yoy" as const, label: "Ad impressions · reported year-over-year change", printed: "11%", value: 11,
      unit: "percent", period_label: annual ? `${year}` : `Second quarter of ${year}`, period_basis: annual ? "annual_yoy" as const : "quarterly_yoy" as const,
      quote: `Synthetic fixture: ad impressions increased by 11% year-over-year in ${annual ? year : `the second quarter of ${year}`}.` },
    { metric_key: "meta_average_price_per_ad_yoy" as const, label: "Average price per ad · reported year-over-year change", printed: "2%", value: -2,
      unit: "percent", period_label: annual ? `${year}` : `Second quarter of ${year}`, period_basis: annual ? "annual_yoy" as const : "quarterly_yoy" as const,
      quote: `Synthetic fixture: average price per ad decreased by 2% year-over-year in ${annual ? year : `the second quarter of ${year}`}.` },
  ].map((input, index) => {
    const id = `fixture-${year}-${input.metric_key}`, chunk = year * 10 + index;
    return { id, metric_key: input.metric_key, label: input.label, printed: input.printed, value: input.value, unit: input.unit,
      period_label: input.period_label, period_basis: input.period_basis, filing, status: "available", reason: null,
      source_quote: input.quote, evidence_id: id, notes: ["Isolated synthetic browser fixture."],
      bundle: { id: `bundle-${id}`, ticker: "META", title: input.label, is_synthetic: true, citations: [{ n: id,
        ticker: "META", company: filing.company, cik: filing.cik, accession: filing.accession, form: filing.form,
        document_id: filing.document_id, section: annual ? "II-7" : "PI-2", chunk_ids: [chunk], snippet: input.quote,
        value: input.value, unit: input.unit, period_label: input.period_label, derived: false,
        evidence_span: { kind: "filing_text", text: input.quote, chunk_ids: [chunk], period_label: input.period_label, period_basis: input.period_basis } }] } };
  });
}

test("filing-text metrics keep explicit bases, exact sources and historical selection on wide and phone views", async ({ page }) => {
  expect(await (await page.request.get("/api/runtime")).json()).toMatchObject({ mode: "demo", is_synthetic: true });
  const latest = metricsForYear(2026), older = metricsForYear(2025);
  const metrics = [...latest, ...older];
  const data: CompanyDisclosuresOut = { ticker: "META", company: "Meta Platforms · synthetic fixture", tables: [], narrative_metrics: metrics,
    versions: [latest, older].map((entries) => ({ accession: entries[0].filing.accession, form: entries[0].filing.form,
      filing_date: entries[0].filing.filing_date, report_date: entries[0].filing.report_date, tables: 0, narrative_metrics: entries.length, message: "Synthetic text metrics." })),
    source: "DEMO DATA · ISOLATED NARRATIVE FIXTURE", coverage: "synthetic", is_synthetic: true, availability: "healthy",
    message: "Synthetic fixture observations for interface navigation acceptance.", notes: ["Fictional values; not investment or SEC data."] };
  await page.route("**/api/companies/META/disclosures", (route) => route.fulfill({ json: data }));
  const documentRequests: URL[] = [];
  await page.route("**/api/documents/META/demo-meta-prose-*", (route) => {
    const url = new URL(route.request().url());
    const selected = metrics.filter((metric) => url.pathname.endsWith(metric.filing.accession));
    if (!selected.length) return route.abort();
    documentRequests.push(url);
    const section = selected[0].filing.form === "10-K" ? "II-7" : "PI-2";
    const focused = selected.find((metric) => String(metric.bundle.citations[0].chunk_ids) === url.searchParams.get("chunk_id")) ?? selected[0];
    const document: DocumentOut = { filing: selected[0].filing,
      documents: [{ id: selected[0].filing.document_id, filename: selected[0].filing.filename, doc_type: "primary", source_url: null }],
      sections: [{ label: section, title: "Management's Discussion and Analysis", block_count: selected.length }], selected_section: section,
      blocks: selected.map((metric) => ({ id: `block-${metric.id}`, kind: "paragraph", text: metric.source_quote,
        table_rows: [], chunk_ids: metric.bundle.citations[0].chunk_ids as number[] })),
      coverage: { kind: "synthetic", detail: "Isolated synthetic narrative source fixture.", source_verified: true },
      source: "DEMO DATA", is_synthetic: true, availability: "healthy", message: "Synthetic fixture source.", offset: 0, limit: 100,
      total_blocks: selected.length, has_more: false, focus_anchor: `block-${focused.id}`, focus_text: focused.source_quote };
    return route.fulfill({ json: document });
  });
  let answerRequests = 0;
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/answers" && request.method() === "POST") answerRequests += 1;
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/?ticker=META");
  await page.getByRole("tablist", { name: "Company sections", exact: true }).getByRole("tab", { name: "Segments & KPIs", exact: true }).click();
  await page.getByRole("button", { name: "Expand company and research pane", exact: true }).click();
  const disclosures = page.getByRole("region", { name: "META historical segments and operating metrics", exact: true });
  await disclosures.getByRole("combobox", { name: "Disclosure type", exact: true }).selectOption("operating_metrics");
  const narrative = disclosures.getByRole("region", { name: "Operating metrics reported in filing text", exact: true });
  await expect(narrative.getByRole("article")).toHaveCount(3);
  await expect(narrative).toContainText("3,000,000,000 people");
  await expect(narrative).toContainText("Monthly average · issuer estimate");
  await expect(narrative).toContainText("+11% year over year");
  await expect(narrative).toContainText("-2% year over year");
  await expect(narrative.getByRole("button", { name: "Year over year", exact: true })).toHaveCount(0);
  await disclosures.getByRole("combobox", { name: "Filing version", exact: true }).selectOption(older[0].filing.accession);
  await expect(narrative).toContainText("Annual year-over-year change");
  const downloadEvent = page.waitForEvent("download");
  await narrative.getByRole("button", { name: "Export metrics CSV", exact: true }).click();
  const download = await downloadEvent;
  const csv = await readFile((await download.path())!, "utf8");
  expect(csv).toContain('"annual_yoy"');
  expect(csv).toContain(older[0].filing.accession);
  expect(csv).not.toContain(latest[0].filing.accession);
  await narrative.getByRole("button", { name: `Open ${older[1].label} ${older[1].period_label} filing source`, exact: true }).click();
  await expect(evidencePane(page)).toContainText(older[1].source_quote);
  await evidencePane(page).getByRole("button", { name: "Read document", exact: true }).click();
  await expect(page.getByLabel("Filing content", { exact: true })).toContainText(older[1].source_quote);
  expect(documentRequests.at(-1)?.pathname).toBe(`/api/documents/META/${older[1].filing.accession}`);
  expect(documentRequests.at(-1)?.searchParams.get("document_id")).toBe(String(older[1].filing.document_id));
  expect(documentRequests.at(-1)?.searchParams.get("chunk_id")).toBe(String(older[1].bundle.citations[0].chunk_ids));
  await page.getByRole("tablist", { name: "Evidence pane", exact: true }).getByRole("tab", { name: "Company", exact: true }).click();
  await expect(disclosures.getByRole("combobox", { name: "Filing version", exact: true })).toHaveValue(older[0].filing.accession);
  await expect(disclosures.getByRole("combobox", { name: "Disclosure type", exact: true })).toHaveValue("operating_metrics");
  await narrative.getByText("Read the filing wording", { exact: true }).first().click();
  await page.screenshot({ path: "/tmp/narrative-metrics-wide-20260907.png" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("navigation", { name: "Panes" }).getByRole("button", { name: "Evidence", exact: true }).click();
  await expect(narrative.getByRole("article").first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: "/tmp/narrative-metrics-phone-20260907.png" });

  // History keeps each observed basis and source version inspectable after the
  // original filing view has been narrowed and reopened from its evidence.
  await page.setViewportSize({ width: 1440, height: 1000 });
  await disclosures.getByRole("button", { name: "Compare filing versions", exact: true }).click();
  const history = disclosures.getByRole("region", { name: "Operating metric history", exact: true });
  await expect(history).toContainText("June 2026");
  await expect(history).toContainText("December 2025");
  const quarterly = history.getByRole("region", { name: "Quarterly year-over-year change history", exact: true });
  const annual = history.getByRole("region", { name: "Annual year-over-year change history", exact: true });
  await expect(quarterly).toContainText("Second quarter of 2026");
  await expect(quarterly).not.toContainText(older[0].filing.accession);
  await expect(annual).toContainText(older[0].filing.accession);
  await expect(annual).not.toContainText(latest[0].filing.accession);
  const historyDownloadEvent = page.waitForEvent("download");
  await history.getByRole("button", { name: "Export full metric history CSV", exact: true }).click();
  const historyCsv = await readFile((await (await historyDownloadEvent).path())!, "utf8");
  for (const metric of metrics) {
    expect(historyCsv).toContain(metric.filing.accession);
    expect(historyCsv).toContain(metric.source_quote);
    expect(historyCsv).toContain(`"${metric.period_basis}"`);
  }
  await annual.getByRole("button", { name: `Open ${older[1].label} ${older[1].period_label} ${older[1].filing.accession} filing source`, exact: true }).click();
  await expect(evidencePane(page)).toContainText(older[1].source_quote);
  await evidencePane(page).getByRole("button", { name: "Read document", exact: true }).click();
  await expect(page.getByLabel("Filing content", { exact: true })).toContainText(older[1].source_quote);
  expect(documentRequests.at(-1)?.searchParams.get("chunk_id")).toBe(String(older[1].bundle.citations[0].chunk_ids));
  await page.getByRole("tablist", { name: "Evidence pane", exact: true }).getByRole("tab", { name: "Company", exact: true }).click();
  await expect(disclosures.getByRole("button", { name: "Compare filing versions", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(history).toBeVisible();
  await page.screenshot({ path: "/tmp/narrative-history-wide-20260907.png" });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("navigation", { name: "Panes" }).getByRole("button", { name: "Evidence", exact: true }).click();
  await expect(history).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.screenshot({ path: "/tmp/narrative-history-phone-20260907.png" });
  await expect(counter(page)).toHaveText("Questions 0 / 40");
  expect(answerRequests).toBe(0);
});
