// The four XBRL cards say where each figure came from and never invent a
// gross margin for a filer that does not tag gross profit.
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { OverviewOut } from "../src/api/models";
import { MetricCards, cardsFor } from "../src/features/console/MetricCards";
import { deltaText, fmtBillions, fmtPct, shortCompanyName } from "../src/lib/format";

const overview: OverviewOut = {
  ticker: "HOOD",
  name: "Robinhood Markets, Inc.",
  source: "SEC XBRL",
  is_synthetic: false,
  period: "Q2 2026",
  filed_date: "2026-08-05",
  revenue_b: 1.4,
  revenue_yoy: 0.405,
  net_income_b: 0.553,
  net_income_yoy: 0.384,
  eps: 0.58,
  eps_yoy: 0.361,
  gross_margin: null,
  gross_margin_pp: 0,
  metric_provenance: {
    revenue: { form: "10-Q", period_end: "2026-06-30", accession: "0001783879-26-000041" },
    net_income: null,
    eps: null,
    gross_margin: null,
  },
};

describe("metric cards", () => {
  it("formats values and carries metric-specific provenance", () => {
    const cards = cardsFor(overview);
    expect(cards[0].value).toBe("$1.4B");
    expect(cards[0].delta).toBe("▲ 40.5%");
    expect(cards[0].provenance).toBe("10-Q · period 2026-06-30 · 0001783879-26-000041");
    expect(cards[1].provenance).toBe("SEC XBRL");
  });

  it("shows missing gross margin coverage without claiming the issuer never tagged it", () => {
    render(<MetricCards overview={overview} />);
    expect(screen.getByText("Unavailable")).toBeInTheDocument();
    expect(screen.getByText("Matching gross profit and revenue are unavailable")).toBeInTheDocument();
  });

  it("distinguishes an unavailable figure and comparison from a filed zero", () => {
    const cards = cardsFor({ ...overview, revenue_b: null, revenue_yoy: null, eps: 0, eps_yoy: null });
    expect(cards[0]).toMatchObject({ value: "Unavailable", delta: "Comparison unavailable", up: null });
    expect(cards[2]).toMatchObject({ value: "$0.00", delta: "Comparison unavailable", up: null });
  });

  it("formats helpers the way the console shows figures", () => {
    expect(fmtBillions(126.6)).toBe("$126.6B");
    expect(fmtPct(0.459)).toBe("45.9%");
    expect(deltaText(-0.039)).toBe("▼ 3.9%");
    expect(shortCompanyName("Robinhood Markets, Inc.")).toBe("Robinhood Markets");
    expect(shortCompanyName("Apple Inc.")).toBe("Apple");
  });
});
