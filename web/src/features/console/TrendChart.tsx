// Eight quarters of one XBRL metric, with the honest span in the caption.
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { METRIC_LABELS, type MetricKey, type MetricSeriesOut } from "../../api/models";
import { fmtPct } from "../../lib/format";

const KEYS: MetricKey[] = ["revenue", "net_income", "eps", "gross_margin"];

function formatValue(metric: MetricKey, value: number): string {
  if (metric === "gross_margin") return fmtPct(value);
  if (metric === "eps") return `$${value.toFixed(2)}`;
  return `$${value.toFixed(1)}B`;
}

export function TrendChart({ metric, onMetric, series, coverageYears, synthetic }: {
  metric: MetricKey;
  onMetric: (metric: MetricKey) => void;
  series: MetricSeriesOut | undefined;
  coverageYears: number | null;
  synthetic: boolean;
}) {
  const points = series?.points ?? [];
  const caption = synthetic
    ? `${points.length} quarters · synthetic example`
    : `${points.length} quarters · SEC XBRL facts${coverageYears ? ` · ${coverageYears} years of ingested history` : ""}`;
  return (
    <div>
      <div className="mtabs" role="tablist" aria-label="Metric">
        {KEYS.map((key) => (
          <button key={key} type="button" role="tab" aria-selected={key === metric} className={key === metric ? "active" : ""} onClick={() => onMetric(key)}>
            {METRIC_LABELS[key]}
          </button>
        ))}
      </div>
      <div className="chartbox">
        <div className="t"><span>{METRIC_LABELS[metric]} · 8 quarters</span><span className="faint">{caption}</span></div>
        {points.length ? (
          <ResponsiveContainer width="100%" height={180}>
            <LineChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid stroke="var(--grid)" vertical={false} />
              <XAxis dataKey="period" tick={{ fill: "var(--faint)", fontSize: 10 }} tickLine={false} axisLine={false} interval={1} />
              <YAxis tick={{ fill: "var(--faint)", fontSize: 10 }} tickLine={false} axisLine={false} width={44} tickFormatter={(value: number) => formatValue(metric, value)} domain={["auto", "auto"]} />
              <Tooltip
                contentStyle={{ background: "var(--raised)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 }}
                labelStyle={{ color: "var(--muted)" }}
                formatter={(value) => [formatValue(metric, Number(value)), METRIC_LABELS[metric]]}
              />
              <Line type="monotone" dataKey="value" stroke="var(--accent)" strokeWidth={2} dot={{ r: 2.5, fill: "var(--accent)" }} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        ) : (
          <div className="empty">No tagged facts for this metric yet.</div>
        )}
      </div>
    </div>
  );
}
