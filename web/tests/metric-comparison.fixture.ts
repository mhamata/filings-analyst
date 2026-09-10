import type { CompanyMetricsOut } from "../src/features/company-metrics/models";

export interface PeerFixture {
  ticker: string; cik: number; value?: number | null;
  status?: "available" | "unavailable" | "duplicate" | "unassessed";
  reason?: string; period?: string;
}
export const SNAPSHOT = "2026-09-07T12:00:00Z";
export function metricBatch(peers: PeerFixture[], ticker = "AAPL", mode: "quarterly" | "ttm" = "quarterly"): CompanyMetricsOut {
  const end = "2026-06-30";
  const bundle = (symbol: string, cik: number, value: number, period = end) => {
    const common = { ticker: symbol, company: `${symbol} synthetic comparison fixture`, cik, accession: `demo-metric-${symbol}`,
      form: "10-Q", period_end: period, unit: "USD" };
    return { id: `fixture-${symbol}-${mode}`, title: `${symbol} synthetic margin`, ticker: symbol, is_synthetic: true,
      citations: [{ ...common, n: `D-${symbol}`, value, unit: "ratio", derived: true, formula: "Gross profit ÷ revenue",
        inputs: [`F-profit-${symbol}`, `F-revenue-${symbol}`], snippet: "Synthetic margin calculation." },
      { ...common, n: `F-profit-${symbol}`, value: value * 100, snippet: "Synthetic gross profit.", evidence_span: { kind: "structured_fact", concept: "GrossProfit", value: value * 100, unit: "USD", period_end: period } },
      { ...common, n: `F-revenue-${symbol}`, value: 100, snippet: "Synthetic revenue.", evidence_span: { kind: "structured_fact", concept: "Revenues", value: 100, unit: "USD", period_end: period } }] };
  };
  const members = peers.filter((peer) => (!peer.status || peer.status === "available") && peer.value != null).map((peer) => ({
    ticker: peer.ticker, cik: peer.cik, snapshot_at: SNAPSHOT, value: peer.value!, period_end: peer.period ?? end,
    evidence_id: `D-${peer.ticker}`, bundle: bundle(peer.ticker, peer.cik, peer.value!, peer.period),
  }));
  return { ticker, company: `${ticker} synthetic comparison fixture`, cik: ticker === "AAPL" ? 1 : 2,
    mode, snapshot_at: SNAPSHOT, peer_reference_period_end: end, peer_tickers: peers.map((peer) => peer.ticker),
    peer_statuses: peers.map((peer) => ({ ticker: peer.ticker, cik: peer.cik, status: peer.status ?? "available",
      reason: peer.reason ?? null, snapshot_at: SNAPSHOT })),
    source: "DEMO · SYNTHETIC COMPARISON FIXTURE", is_synthetic: true, availability: "healthy", message: "Synthetic contract values; no actual financial claims.", notes: [], bundle: bundle(ticker, ticker === "AAPL" ? 1 : 2, .5),
    rows: [{ key: "gross_margin", label: "Gross margin", group: "Profitability", definition: "Gross profit divided by compatible revenue.", display: "percent",
      latest: { value: .5, unit: "ratio", evidence_id: `D-${ticker}`, period_end: end, period_label: "Q2 2026", kind: "derived" },
      yoy: { value: null, unit: "pp", reason: "No comparison in this fixture." }, history: [],
      median: { value: 999, count: members.length, convention: "Synthetic comparison fixture, identical definitions and reference periods.", members,
        excluded: peers.filter((peer) => !members.some((member) => member.ticker === peer.ticker)).map((peer) => ({ ticker: peer.ticker, reason: peer.reason ?? "This metric is unavailable." })) } }],
  };
}
