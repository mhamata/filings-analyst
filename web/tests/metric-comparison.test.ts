import { describe, expect, it } from "vitest";
import { batchObservations, mergeMetricPeers, peerBatches, validateMetricBatch, watchedPeers } from "../src/features/company-metrics/comparison";
import { metricBatch } from "./metric-comparison.fixture";

describe("whole-watchlist metric comparison", () => {
  it("covers every watched peer in bounded batches without a total population cap", () => {
    const symbols = Array.from({ length: 47 }, (_, index) => `P${index}`);
    const batches = peerBatches(watchedPeers("AAPL", ["AAPL", ...symbols, "p0"]));
    expect([batches.map((batch) => batch.length), batches.flat()]).toEqual([[20, 20, 7], symbols]);
  });
  it("computes the median from all raw member values rather than the batch medians", () => {
    const first = metricBatch([1, 2, 3, 4].map((value) => ({ ticker: `P${value}`, cik: 100 + value, value })));
    const second = metricBatch([{ ticker: "LAST", cik: 200, value: 100 }]);
    const result = mergeMetricPeers(first, [...first.peer_tickers, "LAST"], { ...batchObservations(first), ...batchObservations(second) });
    expect(result.rows[0].median).toMatchObject({ value: 3, count: 5 });
    expect(result.rows[0].median!.members.at(-1)!.bundle).toBe(second.rows[0].median!.members[0].bundle);
  });
  it("deduplicates verified issuers across batches in watchlist order while preserving genuine zero", () => {
    const first = metricBatch([{ ticker: "LATER", cik: 3, value: 100 }, { ticker: "SELF", cik: 1, value: 9 }]);
    const second = metricBatch([{ ticker: "FIRST", cik: 3, value: 0 }, { ticker: "OTHER", cik: 4, value: 2 }]);
    const result = mergeMetricPeers(first, ["FIRST", "LATER", "SELF", "OTHER"], { ...batchObservations(first), ...batchObservations(second) });
    expect(result.rows[0].median).toMatchObject({ value: 1, count: 2 });
    expect(result.peer_statuses.map((status) => status.status)).toEqual(["available", "duplicate", "duplicate", "available"]);
  });
  it("retains pending and unavailable coverage without manufacturing zero observations", () => {
    const first = metricBatch([{ ticker: "MISSING", cik: 3, status: "unavailable", reason: "No source." }]);
    const result = mergeMetricPeers(first, ["MISSING", "WAITING"], batchObservations(first));
    expect(result.rows[0].median).toMatchObject({ value: null, count: 0, excluded: [{ ticker: "MISSING", reason: "No source." }, { ticker: "WAITING", reason: "Waiting for this comparison batch." }] });
    expect(result.availability).toBe("degraded");
  });
  it.each(["ticker", "mode", "cik", "period", "synthetic", "definition", "status", "source", "coverage"])("rejects incompatible batch %s instead of combining its values", (defect) => {
    const baseline = metricBatch([]), data = metricBatch([{ ticker: "MSFT", cik: 3, value: .4 }]);
    if (defect === "ticker") data.ticker = "MSFT";
    if (defect === "mode") data.mode = "ttm";
    if (defect === "cik") data.cik = 10;
    if (defect === "period") data.peer_reference_period_end = "2026-09-30";
    if (defect === "synthetic") data.is_synthetic = false;
    if (defect === "definition") data.rows[0].definition = "A different calculation.";
    if (defect === "status") data.peer_statuses = [];
    if (defect === "source") data.rows[0].median!.members[0].bundle.citations[0].value = .9;
    if (defect === "coverage") data.rows[0].median!.excluded = [{ ticker: "MSFT", reason: "Duplicate contradictory coverage." }];
    expect(() => validateMetricBatch(data, "AAPL", "quarterly", ["MSFT"], true, baseline)).toThrow();
  });
  it("accepts an exact batch while keeping the first company snapshot unchanged", () => {
    const first = metricBatch([]), later = metricBatch([{ ticker: "MSFT", cik: 3, value: .4 }]);
    later.snapshot_at = "2026-09-07T13:00:00Z"; later.rows[0].latest.value = .8;
    validateMetricBatch(later, "AAPL", "quarterly", ["MSFT"], true, first);
    expect(mergeMetricPeers(first, ["MSFT"], batchObservations(later))).toMatchObject({ snapshot_at: first.snapshot_at, rows: [{ latest: { value: .5 } }] });
  });
  it.each(["root issuer", "leaf issuer", "leaf company", "missing input", "cycle", "duplicate ID", "span value", "span unit", "span period", "span issuer", "missing formula", "nonfinite leaf", "missing filing"])("withholds a peer with %s source corruption", (defect) => {
    const data = metricBatch([{ ticker: "MSFT", cik: 3, value: .4 }]);
    const sources = data.rows[0].median!.members[0].bundle.citations;
    if (defect === "root issuer") sources[0].cik = 999;
    if (defect === "leaf issuer") sources[1].cik = 999;
    if (defect === "leaf company") sources[1].ticker = "AAPL";
    if (defect === "missing input") sources.pop();
    if (defect === "cycle") { sources[1].derived = true; sources[1].formula = "Circular input"; sources[1].inputs = [String(sources[0].n)]; }
    if (defect === "duplicate ID") sources.push(structuredClone(sources[1]));
    if (defect === "span value") sources[0].evidence_span = { value: .9 };
    if (defect === "span unit") sources[0].evidence_span = { unit: "USD" };
    if (defect === "span period") sources[0].evidence_span = { period_end: "2026-03-31" };
    if (defect === "span issuer") sources[0].evidence_span = { cik: 999 };
    if (defect === "missing formula") sources[0].formula = null;
    if (defect === "nonfinite leaf") sources[1].value = Infinity;
    if (defect === "missing filing") sources[1].accession = null;
    expect(() => validateMetricBatch(data, "AAPL", "quarterly", ["MSFT"], true, null)).toThrow(/complete source graph/);
  });

  it("preserves zero and a complete nested derived graph without converting intermediate rows to filed leaves", () => {
    const data = metricBatch([{ ticker: "MSFT", cik: 3, value: 0 }]);
    const member = data.rows[0].median!.members[0], sources = member.bundle.citations;
    sources[1].derived = true; sources[1].formula = "Annual gross profit minus year-to-date gross profit";
    sources[1].inputs = ["F-annual", "F-ytd"];
    sources[1].evidence_span = { ...sources[1].evidence_span, kind: "derived_fact" };
    for (const id of ["F-annual", "F-ytd"]) sources.push({ ...sources[2], n: id, value: 100, evidence_span: { ...sources[2].evidence_span, value: 100 } });
    validateMetricBatch(data, "AAPL", "quarterly", ["MSFT"], true, null);
    const merged = mergeMetricPeers(data, ["MSFT"], batchObservations(data));
    expect(merged.rows[0].median).toMatchObject({ value: 0, count: 1, members: [{ bundle: { citations: expect.arrayContaining([{ ...sources[1] }]) } }] });
  });

  it.each(["SYNTHETIC", "SYNTHETIC FIXTURE"])("accepts explicit %s statement leaves without inventing SEC accessions", (form) => {
    const data = metricBatch([{ ticker: "MSFT", cik: 789019, value: .682 }]);
    const sources = data.rows[0].median!.members[0].bundle.citations;
    for (const source of sources.slice(1)) Object.assign(source, { form, accession: null, filed_date: "", url: null, source_url: null });
    validateMetricBatch(data, "AAPL", "quarterly", ["MSFT"], true, null);
    expect(sources.slice(1).map((source) => source.accession)).toEqual([null, null]);
  });

  it.each(["live mode", "unknown tag", "missing tag", "external source_url", "external url", "conflicting value"])("does not apply the synthetic accession exception to %s", (defect) => {
    const data = metricBatch([{ ticker: "MSFT", cik: 789019, value: .682 }]);
    const member = data.rows[0].median!.members[0], sources = member.bundle.citations;
    for (const source of sources.slice(1)) Object.assign(source, { form: "SYNTHETIC", accession: null, filed_date: "", url: null, source_url: null });
    if (defect === "live mode") { data.is_synthetic = false; member.bundle.is_synthetic = false; }
    if (defect === "unknown tag") sources[1].form = "DEMO 10-Q";
    if (defect === "missing tag") sources[1].form = null;
    if (defect === "external source_url") sources[1].source_url = "https://www.sec.gov/Archives/claimed-filing.htm";
    if (defect === "external url") sources[1].url = "https://www.sec.gov/Archives/claimed-filing.htm";
    if (defect === "conflicting value") sources[1].evidence_span!.value = 999;
    expect(() => validateMetricBatch(data, "AAPL", "quarterly", ["MSFT"], data.is_synthetic, null)).toThrow(/complete source graph/);
  });
});
