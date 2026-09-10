import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { expect, test, type Page, type Locator } from "@playwright/test";
import type { CalendarOut, EarningsEvent, EconomicEvent } from "../src/features/calendar/models";
import type { EconomicReleasesOut, ReleaseFamily } from "../src/features/economic-releases/models";
import type { ReportedEarningsEvent, ReportedEarningsOut } from "../src/features/reported-earnings/models";
import type { CalendarEventSnapshot, ReportedPublicationSnapshot } from "../src/features/research/calendarSnapshot";
import type { InvestigationVersion } from "../src/features/research/investigationModels";
import type { InvestigationBackup } from "../src/features/research/investigationTransfer";
import type { ResearchPin } from "../src/features/research/store";
import { counter, evidencePane } from "./helpers";

// Explicitly synthetic responses test personal research preservation. They
// establish neither new coverage nor knowledge saved before actual publication.
const NOW = "2026-09-08T04:00:00.000Z";
const source = { ticker: "TSLA", company: "Tesla, Inc.", cik: 1318605, accession: "0001628280-26-046717", form: "8-K", filing_date: "2026-07-02",
  report_date: "2026-06-30", document_id: 10, filename: "ex99.htm", doc_type: "ex99", source_url: "https://www.sec.gov/Archives/edgar/data/1318605/000162828026046717/ex99.htm" };

function earnings(patch: Partial<EarningsEvent> = {}): EarningsEvent {
  return { id: "announced-tsla", ticker: "TSLA", company: "Tesla, Inc.", date: "2026-07-22", time: "Time unannounced", fiscal_period: "Q2", status: "confirmed",
    context_period: null, revenue_b: null, revenue_yoy: null, eps: null, growth_streak: null, new_risks: null, expected_filings: null,
    source_url: source.source_url, source_name: "SEC company announcement", retrieved_at: NOW, data_note: "Original date context.",
    announcement: { source_kind: "indexed_sec", source, chunk_id: 102, source_excerpt: "Tesla will report second quarter results on July 22, 2026. Its conference call begins at 5:30 p.m. Eastern.",
      source_sha256: "a".repeat(64), release_date: "2026-07-22", release_session: "Time unannounced", fiscal_period: "Q2", checked_at: NOW, date_note: "Call time does not establish release time." },
    provider_estimate: { date: "2026-07-20", date_end: "2026-07-21", source_url: "https://finance.yahoo.com/quote/TSLA/", source_name: "Provider estimate", retrieved_at: NOW }, ...patch };
}
function economic(family: "ppi" | "employment" | "michigan_sentiment" | "fomc" = "ppi", patch: Partial<EconomicEvent> = {}): EconomicEvent {
  const identity = { ppi: ["Producer Price Index", "BLS", "inflation"], employment: ["Employment Situation", "BLS", "employment"],
    michigan_sentiment: ["Consumer sentiment", "University of Michigan", "consumer_sentiment"], fomc: ["FOMC Meeting", "Federal Reserve", "interest_rates"] }[family];
  return { id: `scheduled-${family}`, date: "2026-09-17", time: family === "michigan_sentiment" ? null : "08:30", title: identity[0], agency: identity[1],
    importance: "high", importance_basis: "editorial", previous: null, previous_reason: "No verified previous schedule reading.", actual: null,
    actual_reason: "Schedule is not a publication.", description: "Prepare separate questions using the original source context.", topic: identity[2], exposed_tickers: [],
    source_url: family === "michigan_sentiment" ? "https://www.sca.isr.umich.edu/" : family === "fomc" ? "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm" : "https://www.bls.gov/schedule/2026/home.htm",
    source_name: identity[1], retrieved_at: NOW, ...patch };
}
function scheduleSnapshot(event: EarningsEvent | EconomicEvent = earnings(), kind: "earnings" | "economic" = "earnings"): CalendarEventSnapshot {
  const provenance: Omit<CalendarOut, "earnings" | "economic"> = { source: "Synthetic retained schedule acceptance", availability: "healthy", is_synthetic: true,
    message: "Synthetic context, not a newly verified schedule.", as_of: "2026-09-07", timezone: "America/New_York", coverage_start: "2026-07-01", coverage_end: "2026-12-31",
    feeds: [{ id: "original-feed", name: "Retained provider", source_url: "https://www.sec.gov/", availability: "healthy", event_count: 1, checked_at: NOW, message: "Original capture scope." }] };
  return { schemaVersion: 1, id: `snapshot-${event.id}`, savedAt: NOW, kind, event, provenance } as CalendarEventSnapshot;
}
function reported(patch: Partial<ReportedEarningsEvent> = {}): ReportedPublicationSnapshot {
  const event: ReportedEarningsEvent = { id: "reported-tsla", ticker: "TSLA", company: "Tesla, Inc.", title: "Tesla second quarter results", date: "2026-07-22", date_basis: "release_date",
    release_date: "2026-07-22", filing_date: "2026-07-23", fiscal_period: "Second quarter 2026", release_time: null,
    source: { ...source, accession: "0001628280-26-047000", filing_date: "2026-07-23", document_id: 20,
      source_url: "https://www.sec.gov/Archives/edgar/data/1318605/000162828026047000/ex99.htm" },
    chunk_id: 202, source_excerpt: "July 22, 2026 — Tesla reports financial results for the second quarter ended June 30, 2026.",
    date_note: "The printed release date is separate from its SEC filing date; release time unverified.", can_read: true, ...patch };
  const provenance: Omit<ReportedEarningsOut, "events"> = { tickers: [event.ticker], source: "SEC indexed earnings exhibits", is_synthetic: true, availability: "healthy",
    checked_at: NOW, coverage_note: "Bounded retained fixture, not full exhibit text.", message: "Dates retain their original source meaning.", missing_tickers: [], more_available: true };
  return { schemaVersion: 1, id: `publication-${event.id}`, savedAt: NOW, event, provenance };
}
const fixtures = JSON.parse(readFileSync(new URL("../tests/fixtures/economic-investigation-responses.json", import.meta.url), "utf8")) as { responses: Record<ReleaseFamily, EconomicReleasesOut> };
const VERSION = "fa-investigation-update-v1:";
type Journey = "confirmed earnings" | "estimated earnings" | "producer prices" | "Michigan sentiment";
async function versions(page: Page): Promise<InvestigationVersion[]> {
  return page.evaluate((prefix) => Object.keys(localStorage).filter((key) => key.startsWith(prefix)).map((key) => JSON.parse(localStorage.getItem(key)!))
    .sort((a: InvestigationVersion, b: InvestigationVersion) => a.generation - b.generation), VERSION);
}
async function downloaded(page: Page, label: string) {
  const waiting = page.waitForEvent("download");
  await page.getByRole("button", { name: label, exact: true }).click();
  const download = await waiting;
  return { text: await readFile((await download.path())!, "utf8"), name: download.suggestedFilename() };
}
function exportedRecord(markdown: string): InvestigationVersion {
  // Full field equality is independent of JSON object insertion order.
  const blocks = [...markdown.matchAll(/^## Exact investigation record\n\n(`{3,})text\n([\s\S]*?)\n\1(?=\n|$)/gm)];
  expect(blocks).toHaveLength(1);
  return JSON.parse(blocks[0][2]) as InvestigationVersion;
}
async function openDetails(container: Locator, text: string) {
  const summary = container.getByText(text, { exact: true }), details = summary.locator("..");
  if (await details.getAttribute("open") === null) await summary.click();
  return details;
}
async function calendar(page: Page, isEconomic: boolean, published = false, family = "") {
  await page.getByRole("tab", { name: "Calendar", exact: true }).click();
  const view = page.getByRole("region", { name: "Calendar workspace", exact: true });
  await view.getByRole("button", { name: isEconomic ? "Economic" : "Earnings", exact: true }).click();
  if (isEconomic) {
    await view.getByRole("button", { name: published ? "Published readings" : "Schedule", exact: true }).click();
    if (published) await view.getByRole("button", { name: family, exact: true }).click();
  } else await view.getByRole("combobox", { name: "Earnings period", exact: true }).selectOption(published ? "reported" : "upcoming");
  return view;
}
async function selectPreparation(picker: Locator, record: InvestigationVersion, isEconomic: boolean) {
  if (isEconomic) await picker.getByRole("combobox", { name: "Preparation company", exact: true }).selectOption(record.ticker);
  await picker.getByRole("combobox", { name: "Preparation investigation", exact: true }).selectOption(record.investigationId);
  await expect(picker.getByRole("combobox", { name: "Preparation working draft", exact: true })).toHaveValue("");
  await picker.getByRole("combobox", { name: "Preparation working draft", exact: true }).selectOption(`version:${record.id}`);
  await picker.getByRole("combobox", { name: "Calendar preparation", exact: true }).selectOption(record.content.calendarPreparations![0].id);
}
async function openIndex(page: Page) {
  if ((page.viewportSize()?.width ?? 1440) < 960) await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Navigator", exact: true }).click();
  return page.getByRole("region", { name: "Investigations across companies", exact: true });
}

for (const journey of ["confirmed earnings", "estimated earnings", "producer prices", "Michigan sentiment"] as Journey[]) {
  test(`${journey} preparation keeps two questions, explicit follow-through and original sources through browser loss`, async ({ page }) => {
    test.setTimeout(120_000);
    const isEconomic = journey === "producer prices" || journey === "Michigan sentiment", estimated = journey === "estimated earnings";
    const family: ReleaseFamily = journey === "Michigan sentiment" ? "michigan_sentiment" : "ppi";
    const familyLabel = family === "ppi" ? "PPI" : "Michigan sentiment", ticker = isEconomic ? "AAPL" : "TSLA";
    const title = `Calendar ${journey}`, question = `Private-calendar-${journey}: what does the original source leave uncertain?`;
    const originalEvent = isEconomic ? economic(family as "ppi" | "michigan_sentiment", { date: family === "ppi" ? "2026-08-13" : "2026-08-28" })
      : estimated ? earnings({ id: "estimated-tsla", date: "2026-07-20", date_end: "2026-07-21", status: "expected", announcement: null,
        source_url: "https://finance.yahoo.com/quote/TSLA/", source_name: "Provider estimate" }) : earnings();
    const originalSnapshot = scheduleSnapshot(originalEvent, isEconomic ? "economic" : "earnings");
    originalSnapshot.provenance.as_of = isEconomic ? "2026-08-01" : "2026-07-03";
    const published = reported(estimated ? { date: "2026-07-23", date_basis: "filing_date", release_date: null, fiscal_period: null,
      source_excerpt: "Tesla reports its financial results. The available excerpt does not state a publication date or fiscal period.",
      date_note: "Release date unverified; shown on the SEC filing date." } : {});
    const macro = structuredClone(fixtures.responses[family]);
    const laterEvent = estimated ? earnings({ id: "changed-provider-row", date: "2026-07-24", status: "expected", announcement: null,
      source_url: "https://finance.yahoo.com/quote/TSLA/", source_name: "Provider estimate", provider_estimate: { date: "2026-07-24", date_end: null,
        source_url: "https://finance.yahoo.com/quote/TSLA/", source_name: "Provider estimate", retrieved_at: NOW } }) : originalEvent;
    let phase: "original" | "changed" | "published" | "cleared" = "original";
    const requests: Array<{ path: string; method: string; content: string }> = [];
    const sourceRequests: URL[] = [];
    page.on("request", (request) => requests.push({ path: new URL(request.url()).pathname, method: request.method(), content: `${request.url()} ${request.postData() ?? ""}` }));
    await page.route((url) => url.pathname === "/api/calendar", (route) => {
      // The existing reported-history fallback remains reachable during a
      // schedule outage. Runtime and every retained response remain synthetic.
      if (!isEconomic && (phase === "published" || phase === "cleared")) return route.fulfill({ status: 503, json: { detail: "Acceptance schedule is no longer available." } });
      const symbols = new URL(route.request().url()).searchParams.get("tickers")?.split(",") ?? [];
      const event = phase === "changed" ? laterEvent : originalEvent;
      return route.fulfill({ json: { ...originalSnapshot.provenance,
        earnings: !isEconomic && phase !== "cleared" && symbols.includes(ticker) ? [event] : [], economic: isEconomic && phase !== "cleared" ? [event] : [] } });
    });
    await page.route((url) => url.pathname === "/api/calendar/earnings/reported", (route) => {
      const symbols = (new URL(route.request().url()).searchParams.get("tickers")?.split(",") ?? []).sort();
      return route.fulfill({ json: { ...published.provenance, tickers: symbols, events: phase !== "cleared" && symbols.includes(ticker) ? [published.event] : [] } });
    });
    await page.route("**/api/calendar/economic/releases?*", (route) => {
      const selected = new URL(route.request().url()).searchParams.get("family") as ReleaseFamily, response = fixtures.responses[selected];
      return route.fulfill({ json: phase === "cleared" ? { ...response, releases: [], availability: "unavailable", message: "Original query data cleared." } : response });
    });
    await page.route(`**/api/documents/TSLA/${published.event.source.accession}?*`, (route) => {
      sourceRequests.push(new URL(route.request().url()));
      return route.fulfill({ json: { filing: published.event.source, documents: [{ id: published.event.source.document_id, filename: "ex99.htm", doc_type: "ex99", source_url: published.event.source.source_url }],
        sections: [{ label: "EX-99.1", title: "Synthetic retained exhibit", block_count: 1 }], selected_section: "EX-99.1",
        blocks: [{ id: "retained-block", kind: "paragraph", text: published.event.source_excerpt, table_rows: [], chunk_ids: [published.event.chunk_id] }],
        coverage: { kind: "indexed_passages", source_verified: false, detail: "Synthetic retained excerpt for exact navigation acceptance." },
        source: "Synthetic original exhibit", is_synthetic: true, availability: "healthy", message: "No external source request.", offset: 0, limit: 100,
        total_blocks: 1, has_more: false, focus_anchor: "retained-block", focus_text: published.event.source_excerpt } });
    });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.goto(`/?ticker=${ticker}`);
    const pin: ResearchPin = { id: "calendar-prior-pin", ticker, savedAt: NOW, rootId: "F1", bundle: { id: "calendar-prior-pin", ticker,
      title: "Synthetic prior revenue", is_synthetic: true, citations: [{ n: "F1", ticker, header: "Original prior revenue", snippet: "The original source reports zero revenue.",
        value: 0, unit: "USD", evidence_span: { kind: "structured_fact", value: 0, unit: "USD" } }] } };
    await page.evaluate((pin) => localStorage.setItem(`fa-research-pin-v2:${pin.id}`, JSON.stringify({ version: 2, id: pin.id, pin })), pin);
    await page.reload();
    let view = await calendar(page, isEconomic), picker = await openDetails(view, "Prepare an investigation for this event");
    if (isEconomic) await picker.getByRole("combobox", { name: "Preparation company", exact: true }).selectOption(ticker);
    await picker.getByRole("combobox", { name: "Preparation investigation", exact: true }).selectOption("new");
    await picker.getByRole("textbox", { name: "New preparation investigation title", exact: true }).fill(title);
    await picker.getByRole("textbox", { name: "First preparation question", exact: true }).fill(question);
    await picker.getByRole("button", { name: "Create preparation and open draft", exact: true }).click();
    const draft = page.getByRole("region", { name: "Investigation working draft", exact: true }), saved = page.getByRole("region", { name: "Saved investigation update", exact: true });
    await expect(draft.getByRole("textbox", { name: "Research question", exact: true })).toHaveValue(question);
    const library = await openDetails(draft, "Add saved evidence or answers");
    await library.getByRole("button", { name: `Attach ${ticker} Original prior revenue`, exact: true }).click();
    const firstQuestion = draft.getByRole("article", { name: "Preparation question 1", exact: true });
    await firstQuestion.getByRole("textbox", { name: "My expectation before the event", exact: true }).fill("Private-calendar-expectation: tentative explanation, not a verified forecast.");
    await firstQuestion.getByRole("group", { name: "Prior evidence for this question", exact: true }).getByRole("checkbox").check();
    await draft.getByRole("button", { name: "Add preparation question", exact: true }).click();
    await draft.getByRole("article", { name: "Preparation question 2", exact: true }).getByRole("textbox", { name: "Question to investigate", exact: true }).fill("Which evidence will still be missing?");
    await draft.getByRole("button", { name: "Save update", exact: true }).click();
    await expect(saved).toContainText("Update 1 · Read-only snapshot");
    const first = (await versions(page))[0], firstBytes = await page.evaluate((key) => localStorage.getItem(key), VERSION + first.id), initial = first.content.calendarPreparations![0];
    expect([first.schemaVersion, initial.event.event, initial.event.provenance, initial.questions.map((item) => item.reviewStatus)])
      .toStrictEqual([3, originalEvent, originalSnapshot.provenance, ["open", "open"]]);
    let latest = first;
    if (estimated) {
      phase = "changed"; await page.reload();
      view = await calendar(page, false); picker = await openDetails(view, "Prepare an investigation for this event");
      await selectPreparation(picker, latest, false);
      await picker.getByRole("textbox", { name: "My schedule observation explanation", exact: true }).fill("The provider now shows another date; cancellation is unverified.");
      await picker.getByRole("button", { name: "Record schedule observation and open draft", exact: true }).click();
      const observation = await openDetails(draft, "Schedule observation 1 · 2026-07-24");
      await observation.getByRole("textbox", { name: "My schedule observation explanation", exact: true }).fill("Private-calendar-observation: changed provider date is separate, not confirmed rescheduling.");
      await draft.getByRole("button", { name: "Save update", exact: true }).click();
      await expect(saved).toContainText("Update 2 · Read-only snapshot");
      latest = (await versions(page)).at(-1)!;
      expect(latest.content.calendarPreparations![0].scheduleObservations[0].snapshot.event).toStrictEqual(laterEvent);
    }
    phase = "published"; await page.reload();
    view = await calendar(page, isEconomic, true, familyLabel); picker = await openDetails(view, "Associate this publication with a preparation");
    await selectPreparation(picker, latest, isEconomic);
    await picker.getByRole("textbox", { name: "My publication association explanation", exact: true }).fill("My relationship needs independent period and timing review.");
    await picker.getByRole("button", { name: "Associate publication and open draft", exact: true }).click();
    const publicationDetails = draft.locator("details.calendar-publication"); await publicationDetails.locator(":scope > summary").click();
    await publicationDetails.getByRole("textbox", { name: "My association explanation", exact: true }).fill("Private-calendar-association: original ownership retained; correspondence remains my judgment.");
    await firstQuestion.getByRole("textbox", { name: "My review after the event", exact: true }).fill("Private-calendar-review: this source addresses one part of the question.");
    await firstQuestion.getByRole("textbox", { name: "What remains to investigate", exact: true }).fill("The period comparison and missing evidence remain unresolved.");
    await firstQuestion.getByRole("group", { name: "Publications used in my review", exact: true }).getByRole("checkbox").check();
    await firstQuestion.getByRole("combobox", { name: "My review status", exact: true }).selectOption("partly_addressed");
    await draft.getByRole("textbox", { name: "My conclusion", exact: true }).fill("Private-calendar-followthrough: partial evidence leaves another question open.");
    await draft.getByRole("button", { name: "Save update", exact: true }).click();
    await expect(saved).toContainText(`Update ${latest.generation + 1} · Read-only snapshot`);
    const final = (await versions(page)).at(-1)!, followThrough = final.content.calendarPreparations![0], selectedPublication = followThrough.publications[0];
    expect([followThrough.event, followThrough.questions.map((item) => item.id), followThrough.questions.map((item) => item.reviewStatus), followThrough.questions[0].priorAttachmentIds,
      selectedPublication.association, final.content.attachments]).toStrictEqual([initial.event, initial.questions.map((item) => item.id), ["partly_addressed", "open"], initial.questions[0].priorAttachmentIds,
      "client_association", first.content.attachments]);
    if (selectedPublication.snapshot.kind === "economic") {
      const { releases, ...provenance } = macro;
      expect([selectedPublication.snapshot.economic.release, selectedPublication.snapshot.economic.provenance]).toStrictEqual([releases[0], provenance]);
    } else expect(selectedPublication.snapshot.reported.event).toStrictEqual(published.event);
    expect(await page.evaluate((key) => localStorage.getItem(key), VERSION + first.id)).toBe(firstBytes);
    // Current rows and the source library disappear. Complete backup and exact
    // old-version exports must use retained records and their own source graph.
    phase = "cleared";
    await page.evaluate(() => localStorage.removeItem("fa-research-pin-v2:calendar-prior-pin"));
    await page.reload();
    let index = await openIndex(page);
    await index.getByRole("searchbox", { name: "Search investigations", exact: true }).fill(question);
    await index.getByRole("article").filter({ hasText: "Saved update 1" }).getByRole("button", { name: "Open this saved update", exact: true }).click();
    expect(exportedRecord((await downloaded(page, "Export this update")).text)).toStrictEqual(first);
    const transfer = await openDetails(index, "Back up or restore investigations"), backupPanel = transfer.getByRole("region", { name: "Back up selected investigations", exact: true });
    await backupPanel.getByRole("checkbox", { name: new RegExp(`${ticker} · ${title}`) }).check();
    // These older economic fixtures have saved readings without original-file
    // references. Exercise their explicit research-only recovery path.
    await backupPanel.getByRole("button", { name: isEconomic ? "Prepare research-only backup" : "Prepare selected backup", exact: true }).click();
    if (isEconomic) await expect(backupPanel).toContainText("Separate original source files are not included");
    const backup = await downloaded(page, "Download prepared backup"), parsed = JSON.parse(backup.text) as InvestigationBackup;
    expect(parsed.records.filter((entry) => entry.kind === "version").map((entry) => entry.record).sort((a, b) => a.id.localeCompare(b.id)))
      .toStrictEqual((await versions(page)).sort((a, b) => a.id.localeCompare(b.id)));
    await page.evaluate(() => localStorage.clear()); await page.reload();
    index = await openIndex(page);
    const restore = (await openDetails(index, "Back up or restore investigations")).getByRole("region", { name: "Restore investigations from a file", exact: true });
    await restore.getByLabel("Investigation recovery file", { exact: true }).setInputFiles({ name: backup.name, mimeType: "application/json", buffer: Buffer.from(backup.text) });
    await restore.getByRole("button", { name: "Preview selected restore", exact: true }).click();
    await restore.getByRole("button", { name: "Restore reviewed investigations", exact: true }).click();
    await expect(restore.getByRole("status")).toContainText("complete selected records were restored");
    await index.getByRole("searchbox", { name: "Search investigations", exact: true }).fill(question);
    await index.getByRole("article").filter({ hasText: "Saved update 1" }).getByRole("button", { name: "Open this saved update", exact: true }).click();
    expect(exportedRecord((await downloaded(page, "Export this update")).text)).toStrictEqual(first);
    await index.getByRole("searchbox", { name: "Search investigations", exact: true }).fill("Private-calendar-followthrough");
    await index.getByRole("article").filter({ hasText: `Saved update ${final.generation}` }).getByRole("button", { name: "Open this saved update", exact: true }).click();
    expect(exportedRecord((await downloaded(page, "Export this update")).text)).toStrictEqual(final);
    const original = await openDetails(saved, `Original schedule · ${originalEvent.date}`);
    await expect(original).toContainText(originalEvent.source_name!);
    await expect(original).toContainText(originalSnapshot.provenance.source);
    const retainedPublication = saved.locator("details.calendar-publication"); await retainedPublication.locator(":scope > summary").click();
    await expect(retainedPublication).toContainText("Event-publication correspondence is not verified.");
    await expect(retainedPublication).toContainText(selectedPublication.note);
    if (isEconomic) {
      // Calendar publications embed the economic vintage directly; the generic
      // attachment wrapper's separate snapshot summary is not part of this view.
      const release = retainedPublication.getByRole("article", { name: "Saved published economic release", exact: true });
      await expect(release).toContainText(macro.releases[0].reference_period_label);
      if (family === "michigan_sentiment") await expect(release).toContainText("Publication date/time not stated");
      else await expect(release).toContainText("July 2026");
    } else {
      await expect(retainedPublication).toContainText(published.event.source_excerpt);
      await expect(retainedPublication).toContainText(published.event.source.accession);
      if (estimated) await expect(retainedPublication).toContainText("Release date unverified");
      else {
        await retainedPublication.getByRole("heading", { name: published.event.title, exact: true }).scrollIntoViewIfNeeded();
        await page.screenshot({ path: "/tmp/calendar-preparation-stage31-recovered-desktop-20260908.png" });
        expect(sourceRequests).toHaveLength(0);
        await retainedPublication.getByRole("button", { name: "Read exact retained exhibit", exact: true }).click();
        await expect(page.getByRole("tabpanel", { name: "Document", exact: true })).toContainText(published.event.source_excerpt);
        expect([sourceRequests.at(-1)?.pathname, sourceRequests.at(-1)?.searchParams.get("document_id"), sourceRequests.at(-1)?.searchParams.get("chunk_id")])
          .toEqual([`/api/documents/TSLA/${published.event.source.accession}`, String(published.event.source.document_id), String(published.event.chunk_id)]);
        await page.getByRole("tablist", { name: "Evidence pane", exact: true }).getByRole("tab", { name: "Notes & pins", exact: true }).click();
      }
    }
    await saved.getByRole("button", { name: "Open attached source", exact: true }).click();
    // Structured facts render their native value and currency, rather than
    // the optional prose snippet. Full stored source equality is checked above.
    const originalFact = evidencePane(page);
    await expect(originalFact).toContainText("Synthetic prior revenue");
    await expect(originalFact).toContainText(`(${ticker})`);
    await expect(originalFact).toContainText("Value: $0");
    await expect(originalFact.getByRole("cell", { name: "$0", exact: true })).toHaveCount(1);
    await expect(originalFact).toContainText("Binding · [F1]");
    await expect(originalFact).toContainText("USD");
    await page.getByRole("tablist", { name: "Evidence pane", exact: true }).getByRole("tab", { name: "Notes & pins", exact: true }).click();
    await saved.getByRole("button", { name: "Start a new draft from this update", exact: true }).click();
    await draft.getByRole("textbox", { name: "My conclusion", exact: true }).fill("Private-calendar-recovered: continued without replacing the original sources.");
    await draft.getByRole("button", { name: "Save update", exact: true }).click();
    await expect(saved).toContainText(`Update ${final.generation + 1} · Read-only snapshot`);
    const continued = (await versions(page))[0];
    expect([continued.parentVersionIds, continued.content.calendarPreparations, continued.content.attachments])
      .toStrictEqual([[final.id], final.content.calendarPreparations, final.content.attachments]);
    if (family === "michigan_sentiment") {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.getByRole("navigation", { name: "Panes", exact: true }).getByRole("button", { name: "Evidence", exact: true }).click();
      const phonePublication = saved.locator("details.calendar-publication");
      if (await phonePublication.getAttribute("open") === null) await phonePublication.locator(":scope > summary").click();
      // The expanded publication already displays its complete economic vintage.
      const release = phonePublication.getByRole("article", { name: "Saved published economic release", exact: true });
      await release.scrollIntoViewIfNeeded();
      await page.screenshot({ path: "/tmp/calendar-preparation-stage31-recovered-phone-20260908.png" });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    }
    await expect(counter(page)).toHaveText("Questions 0 / 40");
    expect(requests.some((request) => request.path === "/api/answers" && request.method === "POST")).toBe(false);
    expect(requests.some((request) => /Private-calendar/.test(decodeURIComponent(request.content)))).toBe(false);
    expect(requests.some((request) => /^https:\/\/(?:www\.)?(?:sec\.gov|bls\.gov|sca\.isr\.umich\.edu)/.test(request.content))).toBe(false);
  });
}
