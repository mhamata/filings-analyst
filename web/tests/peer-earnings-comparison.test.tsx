import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { batchObservations, mergeMetricPeers, validateMetricBatch } from "../src/features/company-metrics/comparison";
import { comparableEarningsContext } from "../src/features/company-metrics/earningsComparison";
import { earningsCitationResolver, earningsMeaning } from "../src/features/financials/earningsMeaning";
import { earningsBatch, peerContext } from "./peer-earnings.fixture";
import { peerRowComparisonText, peerValueEarningsText } from "../src/features/report/peerEarnings";
import { PeerTable } from "../src/features/report/PeerTable";
import { savedReportSections, savedReportText } from "../src/features/research/reportSnapshot";
import type { PeerRow, Report } from "../src/api/answers";
import { useEvidenceStore } from "../src/state/evidence";
import { useChatStore } from "../src/state/chat";
import { useAppStore } from "../src/state/store";
import { CompanyMetrics } from "../src/features/company-metrics/CompanyMetrics";
import { useCompanyMetricsState } from "../src/features/company-metrics/state";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { EvidencePane } from "../src/features/evidence/EvidencePane";
import { copyText, derivedFigure } from "../src/features/evidence/copy";
import { fallbackPresentation } from "../src/features/chat/fallbacks";
import type { CompanyMetricsOut } from "../src/features/company-metrics/models";
import retainedMetrics from "./fixtures/peer-metrics-retained.json";

const query = vi.hoisted(() => ({ data: null as unknown }));
vi.mock("../src/features/company-metrics/useMetricComparison", () => ({ useMetricComparison: () => ({ data: query.data, peers: ["GOLD"], assessed: 1, unassessed: 0, isLoading: false, isFetching: false, isError: false }) }));
vi.mock("../src/features/company-metrics/queries", () => ({ useValuationPerformance: () => ({ data: null }) }));
afterEach(cleanup);

const peer = (ticker: string, value: number, scope: "parent" | "consolidated" = "parent", cik = 3) => ({ ticker, value, scope, cik });
const merge = (data: ReturnType<typeof earningsBatch>) => mergeMetricPeers(data, data.peer_tickers, batchObservations(data));

describe("earnings-based peer medians", () => {
  it.each(["net_margin", "cash_conv"])("keeps unlike %s observations inspectable while withholding their aggregate", (key) => {
    const data = earningsBatch("consolidated", [peer("GOLD", .00395)], key), before = JSON.stringify(data);
    validateMetricBatch(data, "AAPL", "quarterly", ["GOLD"], true, null);
    const result = merge(data).rows[0].median!;
    expect(result).toMatchObject({ value: null, count: 0, members: [], excluded: [{ ticker: "GOLD", observation: data.rows[0].median!.members[0] }] });
    expect(result.excluded![0].reason).toContain("Different earnings bases are not pooled");
    expect(JSON.stringify(data)).toBe(before);
  });
  it("uses only matching source-supported members across separate batches", () => {
    const first = earningsBatch("parent", [peer("ONE", .1), peer("OTHER", .9, "consolidated", 4)]);
    const second = earningsBatch("parent", [peer("TWO", .3, "parent", 5)]);
    const result = mergeMetricPeers(first, ["ONE", "OTHER", "TWO"], { ...batchObservations(first), ...batchObservations(second) });
    expect(result.rows[0].median).toMatchObject({ value: .2, count: 2, members: [{ ticker: "ONE" }, { ticker: "TWO" }], excluded: [{ ticker: "OTHER" }] });
  });
  it("never re-admits a retained backend exclusion when later batches arrive", () => {
    const data = earningsBatch("parent", [peer("GOLD", .2)]), observation = data.rows[0].median!.members[0];
    data.rows[0].median!.members = [];
    data.rows[0].median!.excluded = [{ ticker: "GOLD", reason: "Outside the declared comparison period.", observation }];
    const retained = batchObservations(data);
    expect(mergeMetricPeers(data, ["GOLD"], retained).rows[0].median).toMatchObject({ value: null, count: 0, excluded: [{ observation, reason: "Outside the declared comparison period." }] });
  });
  it("does not obtain a selected earnings basis from the available peer pool", () => {
    const data = earningsBatch("parent", [peer("GOLD", .2)]);
    data.rows[0].latest = { value: null, unit: "ratio", kind: "missing", reason: "TTM earnings unavailable." };
    expect(merge(data).rows[0].median).toMatchObject({ value: null, count: 0, earnings_context: null, reason: expect.stringContaining("selected company"), excluded: [{ observation: data.rows[0].median!.members[0] }] });
  });
  it.each(["scope", "role", "missing source", "duplicate source", "wrong denominator", "unknown label"])("retains but cannot aggregate an observation with %s corruption", (defect) => {
    const data = earningsBatch("parent", [peer("GOLD", .2)]), member = data.rows[0].median!.members[0];
    if (defect === "scope") member.earnings_context = peerContext("consolidated");
    if (defect === "role") member.earnings_context = { ...peerContext("parent"), role: "denominator" };
    if (defect === "missing source") member.bundle.citations.pop();
    if (defect === "duplicate source") member.bundle.citations.push(structuredClone(member.bundle.citations[1]));
    if (defect === "wrong denominator") member.bundle.citations[2].evidence_span!.concept = "Assets";
    if (defect === "unknown label") member.earnings_context = { ...peerContext("parent"), label: "Common earnings" };
    expect(merge(data).rows[0].median).toMatchObject({ value: null, count: 0, excluded: [{ observation: member }] });
  });
  it("validates the company identity of excluded source actions", () => {
    const data = earningsBatch("parent", [peer("GOLD", .2)]), member = data.rows[0].median!.members.pop()!;
    data.rows[0].median!.excluded = [{ ticker: "GOLD", reason: "Different basis", observation: { ...member, ticker: "OTHER" } }];
    expect(() => validateMetricBatch(data, "AAPL", "quarterly", ["GOLD"], true, null)).toThrow();
  });
  it("withholds a coherently edited peer and source value when its unchanged inputs calculate another amount", () => {
    const data = earningsBatch("parent", [peer("GOLD", .2)]), member = data.rows[0].median!.members[0];
    member.value = .9; member.bundle.citations[0].value = .9;
    expect(merge(data).rows[0].median).toMatchObject({ value: null, count: 0, excluded: [{ observation: member }] });
  });
  it.each(["taxonomy", "namespace", "qualified concept"])("does not infer US-GAAP attribution from an explicit non-US-GAAP %s", (field) => {
    const data = earningsBatch("parent", [peer("GOLD", .2)]), source = data.rows[0].median!.members[0].bundle.citations[1];
    if (field === "qualified concept") source.evidence_span!.concept = "ifrs-full:NetIncomeLoss";
    else source.evidence_span![field] = "ifrs-full";
    expect(merge(data).rows[0].median!.count).toBe(0);
  });
  it.each(["sum", "subtract"])("recomputes every %s input before admitting the earnings denominator", (operation) => {
    const data = earningsBatch("parent", [peer("GOLD", .2)], "cash_conv"), member = data.rows[0].median!.members[0];
    const cash = member.bundle.citations[1];
    cash.derived = true; cash.inputs = ["F-flow-a", "F-flow-b"]; cash.formula = "Synthetic flow calculation";
    cash.evidence_span = { ...cash.evidence_span, kind: "derived_fact", op: operation };
    const first = { ...structuredClone(cash), n: "F-flow-a", derived: false, inputs: [], value: operation === "sum" ? 10 : 30,
      start_date: operation === "sum" ? "2026-04-01" : "2026-01-01", period_end: operation === "sum" ? "2026-05-15" : "2026-06-30", evidence_span: { kind: "structured_fact", concept: "NetCashProvidedByUsedInOperatingActivities" } };
    const second = { ...structuredClone(first), n: "F-flow-b", value: 10, start_date: operation === "sum" ? "2026-05-16" : "2026-01-01", period_end: operation === "sum" ? "2026-06-30" : "2026-03-31" };
    member.bundle.citations.push(first, second);
    expect(merge(data).rows[0].median!.count).toBe(1);
    first.value = 11;
    expect(merge(data).rows[0].median!.count).toBe(0);
  });
  it("opens the exact excluded source bundle without spending a question", () => {
    const original = earningsBatch("consolidated", [peer("GOLD", .00395)], "cash_conv");
    query.data = merge(original); useAppStore.setState({ ticker: "AAPL", watchlist: ["AAPL", "GOLD"] });
    useCompanyMetricsState.setState({ view: "metrics", mode: "quarterly" });
    useChatStore.getState().reset(); useEvidenceStore.setState({ bundle: null });
    render(<CompanyMetrics ticker="AAPL" />);
    fireEvent.click(screen.getByText("No eligible peers"));
    fireEvent.click(screen.getByRole("button", { name: "Open GOLD Cash conversion excluded observation source" }));
    expect(useEvidenceStore.getState().bundle?.citations).toMatchObject(original.rows[0].median!.members[0].bundle.citations);
    expect(derivedFigure(useEvidenceStore.getState().bundle!.citations[0]).display).toBe("multiple");
    expect(original.rows[0].median!.members[0].bundle.citations[0].display).toBeUndefined();
    expect(useChatStore.getState().questionsAsked).toBe(0);
  });
  it.each(["F", "GOLD"])("opens the actual %s cash source as a precise multiple with its unchanged native calculation graph", (symbol) => {
    const data = structuredClone(retainedMetrics.data) as unknown as CompanyMetricsOut, before = JSON.stringify(data);
    query.data = data; useAppStore.setState({ ticker: "F", watchlist: ["F", "GOLD"] });
    useCompanyMetricsState.setState({ view: "metrics", mode: "quarterly" });
    useChatStore.getState().reset(); useEvidenceStore.setState({ bundle: null });
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><CompanyMetrics ticker="F" /><EvidencePane /></QueryClientProvider>);
    const row = data.rows[0], peer = row.median!.excluded![0].observation!;
    if (symbol === "GOLD") fireEvent.click(screen.getByText("No eligible peers"));
    // The retained latest period also appears in history; choose the main
    // latest cell, which is the first source control in this row.
    fireEvent.click(screen.getAllByRole("button", { name: symbol === "GOLD" ? "Open GOLD Cash conversion excluded observation source" : "Open F Cash conversion Q1 2026 source" })[0]);
    const original = symbol === "GOLD" ? peer.bundle : data.bundle, id = symbol === "GOLD" ? peer.evidence_id : row.latest.evidence_id!;
    const opened = useEvidenceStore.getState().bundle!, root = opened.citations.find((source) => source.n === id)!;
    expect(opened.citations).toMatchObject(original.citations);
    expect(JSON.stringify(data)).toBe(before);
    expect(derivedFigure(root)).toMatchObject({ display: "multiple", value: symbol === "GOLD" ? .003950442953922706 : .5158761270090161 });
    const shown = symbol === "GOLD" ? "0.00395044×" : "0.515876×";
    expect(document.querySelector(".evidence-body")?.textContent ?? screen.getByTestId("evidence").textContent).toContain(shown);
    expect(screen.getByTestId("evidence").textContent).not.toContain("= 0.4%");
    const card = fallbackPresentation({ citations: [root], tier: null, is_synthetic: false, route: "numeric", tickers: [symbol], next_actions: [] }).citations[0];
    expect(copyText(root, card, id, [], earningsCitationResolver(opened.citations))).toContain(`Calculated value: ${shown} (exact value ${root.value} ratio).`);
    expect(useChatStore.getState().questionsAsked).toBe(0);
  });
});

describe("return on equity source basis", () => {
  function roe() {
    const data = earningsBatch("parent"), root = data.bundle.citations[0], income = data.bundle.citations[1], current = data.bundle.citations[2];
    income.value = 30; income.start_date = "2025-07-01"; income.evidence_span = { ...income.evidence_span, value: 30, start_date: income.start_date };
    current.value = 200; current.start_date = null; current.evidence_span = { ...current.evidence_span, value: 200, start_date: undefined, concept: "StockholdersEquity" };
    const prior = { ...structuredClone(current), n: "F-prior", value: 100, period_end: "2025-06-30", evidence_span: { ...current.evidence_span, value: 100, period_end: "2025-06-30" } };
    root.value = .2; root.start_date = "2025-07-01"; root.inputs = [String(income.n), String(current.n), "F-prior"];
    root.evidence_span = { ...root.evidence_span, op: "ratio_to_avg", start_date: root.start_date };
    data.bundle.citations.push(prior);
    return { root, current, prior, all: data.bundle.citations };
  }
  it("establishes ROE only from matching earnings and dated equity ownership", () => {
    const data = roe(), resolve = earningsCitationResolver(data.all);
    expect(comparableEarningsContext("roe", data.root, resolve)).toEqual(peerContext("parent"));
    expect(earningsMeaning(data.root, resolve).warnings).toEqual([]);
  });
  it.each(["ownership", "date", "nonpositive"])("does not establish ROE with a different equity %s", (defect) => {
    const data = roe();
    if (defect === "ownership") (data.prior.evidence_span as Record<string, unknown>).concept = "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest";
    if (defect === "date") { data.prior.period_end = "2025-03-31"; data.prior.evidence_span.period_end = "2025-03-31"; }
    if (defect === "nonpositive") { data.prior.value = -500; data.prior.evidence_span.value = -500; }
    expect(comparableEarningsContext("roe", data.root, earningsCitationResolver(data.all))).toBeNull();
  });
  it("withholds a changed ROE root while retaining its exact equity inputs", () => {
    const data = roe(); data.root.value = .9;
    expect(comparableEarningsContext("roe", data.root, earningsCitationResolver(data.all))).toBeNull();
  });
});

describe("retained research peer tables", () => {
  function table() {
    const data = earningsBatch("consolidated", [peer("GOLD", .00395)], "cash_conv"), member = data.rows[0].median!.members[0];
    const row: PeerRow = { metric: "cash_conversion", label: "Cash conversion", comparison_status: "not_comparable", comparison_note: "Parent earnings and consolidated earnings are retained separately.",
      values: [data.rows[0].latest, member].map((value, index) => ({ ticker: index ? "GOLD" : "AAPL", company: "Generated comparison fixture", period_label: "Q2 2026", value: value.value!, unit: "ratio", display: "multiple", evidence_id: value.evidence_id!, earnings_context: value.earnings_context })) };
    return { row, resolve: earningsCitationResolver([...data.bundle.citations, ...member.bundle.citations]) };
  }
  it("renders the comparison limitation beside original figures and source controls", () => {
    const { row, resolve } = table();
    render(<PeerTable rows={[row]} companies={row.values.map((value) => ({ ...value, latest_label: value.period_label }))} title="Peer comparison" answerId="fixture" canOpen={() => false} resolve={resolve} />);
    expect(screen.getByText(/Not comparable: original observations/)).toBeVisible();
    expect(screen.getByText("0.00395×")).toBeVisible();
  });
  it("carries exact original contexts and the comparison limitation into saved report text", () => {
    const { row, resolve } = table();
    const report = { ticker: "AAPL", company: "Generated fixture", latest_label: "Q2 2026", frame: { key: "peers", title: "Peer comparison", question: "Compare?" }, statements: [], periods: [], horizon: { quarters: 1, years: 0 }, headline: [], series: {}, peer_table: [row] } as Report;
    const text = savedReportText(report, null, resolve);
    expect(text).toContain("Recorded earnings_context:");
    expect(text).toContain("consolidated operating cash flow ÷ net income attributable to parent");
    expect(text).toContain("Not comparable: original observations");
    expect(savedReportSections(report, null, { resolve })[0].rows[1][2].source).toBe("D-GOLD");
  });
  it("does not promote a saved comparable claim after its graph is unavailable", () => {
    const { row } = table(); row.comparison_status = "comparable";
    expect(peerRowComparisonText(row)).toContain("Recorded comparable status is not established");
  });
  it("preserves malformed optional metadata without giving it a trusted basis", () => {
    const { row, resolve } = table(), value = row.values[1];
    value.earnings_context = { bad: "malformed but retained" } as never;
    expect(peerValueEarningsText(value, resolve, true)).toContain('"bad":"malformed but retained"');
    expect(peerValueEarningsText(value, resolve)).toContain("unverified");
  });
});
