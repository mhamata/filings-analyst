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
  return [
    { key: "revenue", label: "Revenue", value: fmtBillions(overview.revenue_b), delta: deltaText(overview.revenue_yoy), up: overview.revenue_yoy >= 0, provenance: source("revenue") },
    { key: "net_income", label: "Net income", value: fmtBillions(overview.net_income_b), delta: deltaText(overview.net_income_yoy), up: overview.net_income_yoy >= 0, provenance: source("net_income") },
    { key: "eps", label: "Diluted EPS", value: fmtEps(overview.eps), delta: deltaText(overview.eps_yoy), up: overview.eps_yoy >= 0, provenance: source("eps") },
    {
      key: "gross_margin",
      label: "Gross margin",
      value: margin == null ? "Not tagged" : fmtPct(margin),
      delta: margin == null ? "no XBRL fact" : fmtPoints(overview.gross_margin_pp),
      up: margin == null ? null : overview.gross_margin_pp >= 0,
      provenance: margin == null ? "the filer does not tag gross profit" : source("gross_margin"),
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
