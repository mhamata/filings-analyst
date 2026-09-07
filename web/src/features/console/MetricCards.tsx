// The four headline XBRL cards, each with its year-over-year change and the
// filing that supplied it. Pure props so the formatting is unit-tested.
import type { OverviewOut } from "../../api/models";
import { deltaText, fmtBillions, fmtEps, fmtPct, fmtPoints } from "../../lib/format";

interface Card {
  key: string;
  label: string;
  value: string;
  delta: string;
  up: boolean | null;
  provenance: string;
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
  return [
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
        </div>
      ))}
    </div>
  );
}
