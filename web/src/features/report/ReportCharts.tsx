// One line chart per statement section, up to two per row. USD blocks are
// plotted in billions and ratio blocks as percents; the block decides both
// (lib/report.chartBlocks), this file only draws.
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import type { ChartBlock, ChartKind } from "../../lib/report";

/** Series colours in line order; a fifth line wraps back to the first. */
export const SERIES_COLORS: readonly string[] = [
  "var(--accent)",
  "var(--route-narrative)",
  "var(--form-10k)",
  "var(--route-comparison)",
  "var(--route-recent)",
];

export function axisText(kind: ChartKind, value: number): string {
  if (kind === "ratio") return `${Math.round(value * 100)}%`;
  if (kind === "usd") return `$${value.toFixed(Math.abs(value) < 10 ? 1 : 0)}`;
  return value.toLocaleString("en-US", { maximumFractionDigits: 0 });
}

export function tooltipText(kind: ChartKind, value: number): string {
  if (kind === "ratio") return `${(value * 100).toFixed(1)}%`;
  if (kind === "usd") return `$${value.toFixed(1)}B`;
  return value.toLocaleString("en-US", { maximumFractionDigits: 1 });
}

function ChartBox({ block }: { block: ChartBlock }) {
  return (
    <div className="chartbox" role="figure" aria-label={block.title}>
      <div className="t">
        <span>{block.title}</span>
        <span className="faint">{block.points.length} quarters</span>
      </div>
      <ResponsiveContainer width="100%" height={200}>
        <LineChart data={block.points} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--grid)" vertical={false} />
          <XAxis dataKey="period" tick={{ fill: "var(--faint)", fontSize: 10 }} tickLine={false} axisLine={false} interval="preserveStartEnd" />
          <YAxis
            tick={{ fill: "var(--faint)", fontSize: 10 }}
            tickLine={false}
            axisLine={false}
            width={44}
            domain={["auto", "auto"]}
            tickFormatter={(value: number) => axisText(block.kind, value)}
          />
          <Tooltip
            contentStyle={{ background: "var(--raised)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 }}
            labelStyle={{ color: "var(--muted)" }}
            formatter={(value, name) => [tooltipText(block.kind, Number(value)), String(name)]}
          />
          <Legend verticalAlign="bottom" iconType="plainline" iconSize={12} wrapperStyle={{ fontSize: 11, color: "var(--muted)" }} />
          {block.lines.map((line, index) => {
            const color = SERIES_COLORS[index % SERIES_COLORS.length];
            return (
              <Line
                key={line.key}
                type="monotone"
                dataKey={line.key}
                name={line.label}
                stroke={color}
                strokeWidth={2}
                dot={{ r: 2.5, fill: color }}
                connectNulls={false}
                isAnimationActive={false}
              />
            );
          })}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function ReportCharts({ blocks }: { blocks: ChartBlock[] }) {
  if (!blocks.length) return null;
  return (
    <div className="charts">
      {blocks.map((block) => <ChartBox key={block.key} block={block} />)}
    </div>
  );
}
