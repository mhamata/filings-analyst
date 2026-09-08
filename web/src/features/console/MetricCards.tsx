// The four headline XBRL cards, each with its year-over-year change and the
// filing that supplied it. Pure props so the formatting is unit-tested.
import type { OverviewOut } from "../../api/models";
import { deltaText, fmtBillions, fmtEps, fmtPct, fmtPoints } from "../../lib/format";
import { headlineChangeText, normalizeHeadlineComparison, type HeadlineComparison, type HeadlineMetric } from "./headlineComparison";
import { HeadlineComparisonDetails } from "./HeadlineComparisonDetails";
import "./headlineComparison.css";

interface Card {
  key: string;
  label: string;
  value: string;
  delta: string;
  up: boolean | null;
  provenance: string;
  comparison?: HeadlineComparison | null;
}

export function cardsFor(overview: OverviewOut): Card[] {
  const prov = overview.metric_provenance ?? {};
  const source = (key: string) => {
    const entry = prov[key];
    if (!entry) return overview.is_synthetic ? "synthetic example" : overview.source;
    const parts = [entry.form, entry.period_end ? `period ${entry.period_end}` : null, entry.accession].filter(Boolean);
    return parts.join(" · ") || overview.source;
  };
  const margin = overview.gross_margin;
  const direction = (value: number | null) => value === null ? null : value >= 0;
  const growth = (value: number | null) => value === null ? "Comparison unavailable" : deltaText(value);
  const cards: Card[] = [
    { key: "revenue", label: "Revenue", value: overview.revenue_b === null ? "Unavailable" : fmtBillions(overview.revenue_b), delta: growth(overview.revenue_yoy), up: direction(overview.revenue_yoy), provenance: source("revenue") },
    { key: "net_income", label: "Net income", value: overview.net_income_b === null ? "Unavailable" : fmtBillions(overview.net_income_b), delta: growth(overview.net_income_yoy), up: direction(overview.net_income_yoy), provenance: source("net_income") },
    { key: "eps", label: "Diluted EPS", value: overview.eps === null ? "Unavailable" : fmtEps(overview.eps), delta: growth(overview.eps_yoy), up: direction(overview.eps_yoy), provenance: source("eps") },
    {
      key: "gross_margin",
      label: "Gross margin",
      value: margin == null ? "Unavailable" : fmtPct(margin),
      delta: margin == null || overview.gross_margin_pp == null ? "Comparison unavailable" : fmtPoints(overview.gross_margin_pp),
      up: margin == null ? null : direction(overview.gross_margin_pp),
      // Explain a supplied source limitation only while the value is withheld.
      // Missing coverage alone does not establish that the issuer never tagged it.
      provenance: margin == null
        ? overview.metric_unavailable_reasons?.gross_margin?.trim() || "Matching gross profit and revenue are unavailable"
        : source("gross_margin"),
    },
  ];
  return cards.map((card) => {
    if (card.key === "gross_margin") return card;
    const metric = card.key as HeadlineMetric, raw = overview.metric_comparisons?.[metric];
    if (raw == null) return card;
    const comparison = normalizeHeadlineComparison(raw, metric, overview);
    if (!comparison) return { ...card, delta: "Comparison could not be verified", up: null };
    const scope = comparison.current?.source ? comparison.current.earnings_scope : null;
    const label = metric !== "net_income" ? card.label : scope === "parent" ? "Net income attributable to parent"
      : scope === "consolidated" ? "Consolidated net income" : scope === "common_stockholders" ? "Net income available to common stockholders" : card.label;
    return { ...card, label, comparison, delta: headlineChangeText(comparison),
      up: comparison.change_kind === "unavailable" || comparison.change_kind === "zero_base" ? null : direction(comparison.change_ratio) };
  });
}

export function MetricCards({ overview }: { overview: OverviewOut }) {
  return (
    <div className="cards" data-testid="metric-cards">
      {cardsFor(overview).map((card) => (
        <div className="stat" key={card.key}>
          <div className="l">{card.label}</div>
          <div className="v">{card.value}</div>
          <div className="d">
            <span className={card.up == null ? "faint" : card.up ? "up" : "down"}>{card.delta}</span>{" "}
            {card.up != null && <span className="faint">vs year ago</span>}
          </div>
          <div className="src">{card.provenance}</div>
          {card.comparison && <HeadlineComparisonDetails comparison={card.comparison} ticker={overview.ticker} />}
        </div>
      ))}
    </div>
  );
}
