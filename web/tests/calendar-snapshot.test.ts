import { describe, expect, it } from "vitest";
import type { CalendarOut, EconomicEvent, EarningsEvent } from "../src/features/calendar/models";
import type { ReportedEarningsEvent, ReportedEarningsOut } from "../src/features/reported-earnings/models";
import { calendarReleaseFamily, normalizeCalendarEventSnapshot, normalizeReportedPublicationSnapshot, snapshotCalendarEvent, snapshotReportedPublication } from "../src/features/research/calendarSnapshot";

// Source-shaped fixtures exercise ownership/precision; they are not fresh
// company announcements or newly observed live publications.
const checked = "2026-09-07T12:00:00Z";
const source = { ticker: "TSLA", company: "Tesla, Inc.", cik: 1318605, accession: "0001628280-26-046717", form: "8-K", filing_date: "2026-07-02", report_date: "2026-06-30",
  document_id: 26, filename: "exhibit99111111.htm", doc_type: "ex99", source_url: "https://www.sec.gov/Archives/edgar/data/1318605/000162828026046717/exhibit99111111.htm" };
const expected = (): EarningsEvent => ({ id: "provider-TSLA", ticker: "TSLA", company: "Tesla, Inc.", date: "2026-07-20", date_end: "2026-07-21", time: "Time unannounced", fiscal_period: "Period unannounced", status: "expected",
  context_period: "Quarter ended 2026-03-31", revenue_b: 25, revenue_yoy: 0.1, eps: 1.25, growth_streak: 0, new_risks: null, expected_filings: null,
  source_url: "https://finance.yahoo.com/quote/TSLA/", source_name: "Yahoo Finance via yfinance", retrieved_at: checked, data_note: "Provider estimate. Financial context is not a forecast.",
  context_evidence: [{ metric: "revenue", period: "Quarter ended 2026-03-31", period_end: "2026-03-31", unit: "USD", formula: null, derived: false,
    sources: [{ id: "F1", concept: "Revenue", value: 25_000_000_000, unit: "USD", period_start: "2026-01-01", period_end: "2026-03-31", filed_date: "2026-05-01", form: "10-Q", accession: "0001628280-26-000001", source_url: "https://www.sec.gov/Archives/edgar/data/1318605/000162828026000001/report.htm" }] }] });
const confirmed = (): EarningsEvent => ({ ...expected(), id: "confirmed-TSLA", date: "2026-07-22", date_end: null, time: "After close", fiscal_period: "Q2 2026", status: "confirmed", source_url: source.source_url,
  announcement: { source_kind: "indexed_sec", source: structuredClone(source), chunk_id: 109970, source_excerpt: "Tesla will post its financial results for the second quarter of 2026 after market close on Wednesday, July 22, 2026.", source_sha256: "a".repeat(64), release_date: "2026-07-22", release_session: "After close", fiscal_period: "Q2 2026", checked_at: checked, date_note: "Hash covers the full indexed passage, including omitted conference-call text." },
  provider_estimate: { date: "2026-07-20", date_end: "2026-07-21", source_url: "https://finance.yahoo.com/quote/TSLA/", source_name: "Yahoo estimate", retrieved_at: checked } });
const official = (): EarningsEvent => ({ ...expected(), id: "company-MU", ticker: "MU", company: "Micron Technology, Inc.", date: "2026-09-30", date_end: null, fiscal_period: "Q4 (year unannounced)", status: "confirmed", source_url: "https://investors.micron.com/news/results/default.aspx",
  announcement: { source_kind: "company_ir", release_date: "2026-09-30", release_session: "Time unannounced", fiscal_period: "Q4 (year unannounced)", checked_at: checked, date_note: "Conference-call time is separate.",
    source: { ticker: "MU", company: "Micron Technology, Inc.", article_url: "https://investors.micron.com/news/results/default.aspx", index_url: "https://investors.micron.com/news/default.aspx", press_release_id: "4945", headline: "Micron Technology to Report Fiscal Fourth Quarter Results on September 30, 2026", published_date: "2026-08-26", raw_publication_time: "08/26/2026 16:01:00", publication_timezone_note: "Publisher timezone unstated", source_sha256: "a".repeat(64), index_sha256: "b".repeat(64), source_excerpt: "The conference call begins at 2:30 p.m. Mountain time." } } });
const economic = (): EconomicEvent => ({ id: "economic-pmi", date: "2026-10-01", time: null, title: "ISM Manufacturing PMI", agency: "ISM", importance: "high", previous: null, description: "Scheduled publisher release", topic: "manufacturing", exposed_tickers: [], source_url: "https://www.ismworld.org/", retrieved_at: checked, importance_basis: "editorial", previous_reason: "Prior value unavailable", actual: null, actual_reason: "Publication not observed" });
const calendar = (event: EarningsEvent | EconomicEvent, synthetic = false): CalendarOut => ({ earnings: "ticker" in event ? [event] : [], economic: "ticker" in event ? [] : [event], source: "Retained source-shaped calendar fixture", availability: "healthy", is_synthetic: synthetic, message: "Coverage is bounded", as_of: "2026-07-03", timezone: "America/New_York",
  feeds: [{ id: "fixture", name: "Publisher", source_url: "https://example.com/schedule", availability: "degraded", event_count: 1, checked_at: checked, message: "One source is unavailable", ...{ confirmation_conflicts: ["AAPL"], additional_source_metadata: { note: "Original" } } }] });
const reported = (): ReportedEarningsEvent => ({ id: "reported-TSLA", ticker: "TSLA", company: "Tesla, Inc.", title: "Quarterly financial results", date: "2026-07-02", date_basis: "filing_date", release_date: null, filing_date: "2026-07-02", fiscal_period: "Q2 2026", release_time: null, source: structuredClone(source), chunk_id: 109970, source_excerpt: "Release date was not established in this retained passage.", date_note: "Filed date locates this row. Release time is not verified.", can_read: true });
const publications = (event = reported(), synthetic = false): ReportedEarningsOut => ({ tickers: [event.ticker], events: [event], source: "Retained exhibit fixture", is_synthetic: synthetic, availability: "degraded", checked_at: checked, coverage_note: "Four filings per company; not complete history.", message: "Some source dates are unknown", missing_tickers: [], more_available: true });

describe("calendar source snapshots", () => {
  it.each(["provider estimate", "indexed announcement", "company IR", "unknown economic time"])("preserves complete %s and its response provenance", (kind) => {
    const event = kind === "provider estimate" ? expected() : kind === "indexed announcement" ? confirmed() : kind === "company IR" ? official() : economic();
    const data = calendar(event), { earnings: _earnings, economic: _economic, ...provenance } = data;
    const captured = snapshotCalendarEvent("ticker" in event ? "earnings" : "economic", event, data);
    expect(captured && { event: captured.event, provenance: captured.provenance }).toEqual({ event, provenance });
  });
  it("keeps caller mutations separate from captured prior financial context and feed conflict metadata", () => {
    const event = confirmed(), data = calendar(event), snapshot = snapshotCalendarEvent("earnings", event, data)!;
    const original = JSON.stringify(snapshot); event.context_evidence![0].sources[0].value = 0; data.feeds![0].message = "Changed";
    expect(JSON.stringify(snapshot)).toBe(original);
  });
  it("gives separate explicit captures independent identities", () => {
    const event = expected(), data = calendar(event);
    expect(snapshotCalendarEvent("earnings", event, data)!.id).not.toBe(snapshotCalendarEvent("earnings", event, data)!.id);
  });
  it("rejects response accessors without reading their computed value", () => {
    const event = expected(), data = calendar(event); let reads = 0;
    Object.defineProperty(data, "message", { enumerable: true, get: () => { reads += 1; return "Computed metadata"; } });
    expect({ result: snapshotCalendarEvent("earnings", event, data), reads }).toEqual({ result: null, reads: 0 });
  });
  it.each(["removed", "replaced", "duplicate", "wrong-kind"])("rejects a %s source selection without borrowing newer data", (kind) => {
    const event = expected(), data = calendar(structuredClone(event));
    if (kind === "removed") data.earnings = [];
    if (kind === "replaced") data.earnings[0].date = "2026-07-19";
    if (kind === "duplicate") data.earnings.push(structuredClone(event));
    expect(snapshotCalendarEvent(kind === "wrong-kind" ? "economic" : "earnings", event, data)).toBeNull();
  });
  it.each(["issuer", "company", "date", "period", "clock", "url", "hash", "index-owner", "invented-filing"])("rejects conflicting %s announcement metadata", (kind) => {
    const event = ["index-owner", "invented-filing"].includes(kind) ? official() : confirmed();
    if (kind === "issuer") event.announcement!.source.ticker = "AAPL";
    if (kind === "company") event.announcement!.source.company = "Apple Inc.";
    if (kind === "date") event.date = "2026-07-21";
    if (kind === "period") event.fiscal_period = "Q1 2026";
    if (kind === "clock") event.time = "Before open";
    if (kind === "url") event.source_url = "https://example.com/other.htm";
    if (event.announcement?.source_kind === "indexed_sec" && kind === "hash") event.announcement.source_sha256 = "not-a-hash";
    if (event.announcement?.source_kind === "company_ir" && kind === "index-owner") event.announcement.source.index_url = "https://example.com/index";
    if (kind === "invented-filing") Object.assign(event.announcement!.source, { accession: source.accession });
    expect(snapshotCalendarEvent("earnings", event, calendar(event))).toBeNull();
  });
  it.each(["invalid-date", "date-range", "unknown-time", "nonfinite", "nonJSON", "future-schema", "extra-envelope", "lost-mode", "wrong-zone", "array-extra"])("rejects %s without silently normalizing source content", (kind) => {
    const event = economic(), snapshot = snapshotCalendarEvent("economic", event, calendar(event))!;
    if (kind === "invalid-date") snapshot.event.date = "2026-02-30";
    if (kind === "date-range") Object.assign(snapshot.provenance, { coverage_start: "2026-10-02", coverage_end: "2026-10-01" });
    if (kind === "unknown-time" && snapshot.kind === "economic") snapshot.event.time = "midnight";
    if (kind === "nonfinite") Object.assign(snapshot.event, { added_value: Infinity });
    if (kind === "nonJSON") Object.assign(snapshot.event, { added_value: new Date() });
    if (kind === "future-schema") (snapshot as { schemaVersion: number }).schemaVersion = 2;
    if (kind === "extra-envelope") Object.assign(snapshot, { new_meaning: "Unknown envelope" });
    if (kind === "lost-mode") delete (snapshot.provenance as Partial<CalendarOut>).is_synthetic;
    if (kind === "wrong-zone") snapshot.provenance.timezone = "UTC";
    if (kind === "array-extra") Object.assign(snapshot.provenance.feeds!, { private_note: "Must not disappear" });
    expect(normalizeCalendarEventSnapshot(snapshot)).toBeNull();
  });
  it("allows a synthetic confirmed date without fabricating a company announcement", () => {
    const event = { ...expected(), status: "confirmed" as const, date_end: null };
    expect([snapshotCalendarEvent("earnings", event, calendar(event, true))?.provenance.is_synthetic,
      snapshotCalendarEvent("earnings", event, calendar(event, false))]).toEqual([true, null]);
  });
  it("retains a confirmed indexed excerpt when its original source link is unavailable", () => {
    const event = confirmed(); event.source_url = null;
    if (event.announcement?.source_kind === "indexed_sec") event.announcement.source.source_url = null;
    expect(snapshotCalendarEvent("earnings", event, calendar(event))?.event).toEqual(event);
  });
  it("rejects oversized snapshots without shortening source text", () => {
    const event = economic(); event.description = "x".repeat(4_000_000);
    expect(snapshotCalendarEvent("economic", event, calendar(event))).toBeNull();
  });
});

describe("reported publication snapshots", () => {
  it("rejects response accessors without reading their computed value", () => {
    const event = reported(), data = publications(event); let reads = 0;
    Object.defineProperty(data, "message", { enumerable: true, get: () => { reads += 1; return "Computed metadata"; } });
    expect({ result: snapshotReportedPublication(event, data), reads }).toEqual({ result: null, reads: 0 });
  });
  it.each(["filing_date", "release_date"] as const)("preserves %s placement and full source owner without adding a release clock", (basis) => {
    const event = reported(); if (basis === "release_date") { event.date_basis = basis; event.release_date = "2026-07-01"; event.date = "2026-07-01"; }
    const data = publications(event), { events: _events, ...provenance } = data;
    const snapshot = snapshotReportedPublication(event, data)!;
    expect({ event: snapshot.event, provenance: snapshot.provenance }).toEqual({ event, provenance });
  });
  it.each(["issuer", "document", "url", "date-basis", "invented-date", "future-release", "response-owner", "duplicate", "changed", "unsupported-schema"])("rejects a conflicting %s publication capture", (kind) => {
    const event = reported(), data = publications(event);
    if (kind === "issuer") event.source.ticker = "AAPL";
    if (kind === "document") event.source.document_id = -1;
    if (kind === "url") event.source.source_url = source.source_url.replace("1318605", "320193");
    if (kind === "date-basis") event.date_basis = "release_date";
    if (kind === "invented-date") event.release_date = event.filing_date;
    if (kind === "future-release") { event.date_basis = "release_date"; event.date = "2026-07-03"; event.release_date = event.date; }
    if (kind === "response-owner") data.tickers = ["MSFT"];
    if (kind === "duplicate") data.events.push(structuredClone(event));
    if (kind === "changed") data.events = [{ ...event, source_excerpt: "Changed source" }];
    const captured = snapshotReportedPublication(event, data);
    if (kind === "unsupported-schema") { (captured as unknown as { schemaVersion: number }).schemaVersion = 2; expect(normalizeReportedPublicationSnapshot(captured)).toBeNull(); }
    else expect(captured).toBeNull();
  });
  it.each([false, true])("retains a source whose original SEC URL is absent with synthetic flag %s", (synthetic) => {
    const event = reported(); event.source.source_url = null;
    expect(snapshotReportedPublication(event, publications(event, synthetic))?.event).toEqual(event);
  });
  it("retains source-provided release time text without inventing additional verification metadata", () => {
    const event = reported(); event.release_time = "Original unverified time text";
    expect(snapshotReportedPublication(event, publications(event))?.event).toEqual(event);
  });
});

describe("calendar publication-family hints", () => {
  // Original title/agency/topic triplets in the 25-row demo-selected capture
  // retained at /tmp/earnings-pages-stage24-20260907; no live aliases inferred.
  const retainedDemo = [
    ["BLS", "Consumer Price Index · August", "inflation", "cpi"],
    ["DOL", "Initial jobless claims · weekly", "employment", "jobless_claims"],
    ["BLS", "Producer Price Index · August", "inflation", "ppi"],
    ["U. Michigan", "Consumer sentiment · September preliminary", "consumer", "michigan_sentiment"],
    ["Census", "Retail sales · August", "consumer", "retail_sales"],
    ["Federal Reserve", "FOMC decision, projections and press conference", "rates", "fomc"],
    ["Census", "Housing starts · August", "none", "housing_starts"],
    ["BEA", "GDP · Q2 third estimate", "gdp", "gdp"],
    ["Census", "Durable goods orders · August", "manufacturing", "durable_goods"],
    ["BEA", "PCE price index, income and spending · August", "inflation", "personal_income"],
    ["ISM", "ISM Manufacturing PMI · September", "manufacturing", null],
    ["BLS", "Employment situation · September", "employment", "employment"],
    ["ISM", "ISM Services PMI · September", "consumer", null],
    ["Federal Reserve", "FOMC minutes · September meeting", "rates", null],
    ["BLS", "Consumer Price Index · September", "inflation", "cpi"],
    ["Census", "Retail sales · September", "consumer", "retail_sales"],
    ["Federal Reserve", "FOMC decision and press conference", "rates", "fomc"],
    ["BEA", "GDP · Q3 advance estimate", "gdp", "gdp"],
    ["BEA", "PCE price index, income and spending · September", "inflation", "personal_income"],
    ["Treasury", "Treasury quarterly refunding announcement", "rates", null],
    ["BLS", "Employment situation · October", "employment", "employment"],
  ] as const;
  it("maps all eleven supported families in the retained demo without treating its four earnings or four unsupported economic rows as publications", () => {
    const outcomes = retainedDemo.map(([agency, title, topic]) => {
      const event = { ...economic(), agency, title, topic };
      return calendarReleaseFamily(snapshotCalendarEvent("economic", event, calendar(event, true))!);
    });
    const earningsOutcomes = ["MU", "F", "MU", "F"].map((ticker) => {
      const event = { ...expected(), ticker };
      return calendarReleaseFamily(snapshotCalendarEvent("earnings", event, calendar(event, true))!);
    });
    expect([outcomes, earningsOutcomes, new Set(outcomes.filter(Boolean)).size]).toEqual([retainedDemo.map((row) => row[3]), [null, null, null, null], 11]);
  });
  it.each(retainedDemo.filter(([agency, title]) => agency === "U. Michigan" || /^(?:Retail sales|Housing starts|Durable goods orders|PCE price index, income)/.test(title)))
    ("does not apply the demo-only %s / %s alias to official source context", (agency, title, topic) => {
      const event = { ...economic(), agency, title, topic };
      expect(calendarReleaseFamily(snapshotCalendarEvent("economic", event, calendar(event, false))!)).toBeNull();
    });
  it.each([
    ["DOL", "Initial jobless claims", "employment", "jobless_claims"], ["University of Michigan", "Consumer sentiment", "consumer", "michigan_sentiment"],
    ["BLS", "Consumer Price Index", "inflation", "cpi"], ["BLS", "Producer Price Index", "inflation", "ppi"], ["BLS", "Employment Situation", "employment", "employment"],
    ["Census", "Advance Monthly Sales for Retail and Food Services", "consumer", "retail_sales"], ["Census", "New Residential Construction", "housing", "housing_starts"],
    ["Census", "Advance Report on Durable Goods", "manufacturing", "durable_goods"], ["Federal Reserve", "FOMC decision", "rates", "fomc"],
    ["BEA", "Gross Domestic Product", "gdp", "gdp"], ["BEA", "Personal Income and Outlays", "consumer", "personal_income"],
    ["Federal Reserve", "FOMC Meeting Minutes", "rates", null], ["ISM", "ISM Manufacturing PMI", "manufacturing", null],
  ])("retains the explicit %s / %s family rule in real and synthetic snapshots", (agency, title, topic, family) => {
    const event = { ...economic(), agency: agency!, title: title!, topic: topic! };
    expect([false, true].map((synthetic) => calendarReleaseFamily(snapshotCalendarEvent("economic", event, calendar(event, synthetic))!))).toEqual([family, family]);
  });
});
