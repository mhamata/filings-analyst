// Delayed market context: display only, visually separate from filing
// answers, and never fed into the pipeline. Demo mode shows a labelled
// synthetic quote; live mode says "unavailable" rather than inventing one.
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { useHistory, useQuote, useStats } from "../../api/queries";
import { RANGE_KEYS, type RangeKey } from "../../api/models";
import { fmtPrice, fmtSignedPct, fmtSignedPrice } from "../../lib/format";
import { useAppStore } from "../../state/store";

export function MarketOverview({ ticker, name }: { ticker: string; name: string }) {
  const { range, setRange } = useAppStore();
  const quote = useQuote(ticker);
  const history = useHistory(ticker, range);
  const stats = useStats(ticker);

  if (quote.isError) return <div className="empty">Market overview unavailable · no synthetic quote substituted.</div>;
  if (!quote.data) return <div className="empty">Loading market context…</div>;
  const q = quote.data;
  const up = q.change_pct >= 0;
  const points = history.data?.points ?? [];
  const periodUp = points.length > 1 ? points[points.length - 1].price >= points[0].price : up;
  const stroke = periodUp ? "var(--up)" : "var(--down)";
  const rows = stats.data?.rows ?? [];
  const profile = stats.data?.profile ?? {};
  const asOf = stats.data?.as_of ?? "as-of time unavailable";
  const exchange = stats.data?.exchange ?? "Yahoo Finance";

  return (
    <section aria-label="Market context">
      <div className="qcap">
        {q.is_synthetic
          ? "Market overview · illustrative synthetic quote · not market data"
          : `Separate market context · ${exchange} · delayed quote · as of ${asOf} · not used in filing answers`}
      </div>
      <div className="qhero">
        <span className="px">${fmtPrice(q.price)}</span>
        <span className={`chg ${up ? "up" : "down"}`}>{fmtSignedPrice(q.change)} ({fmtSignedPct(q.change_pct)})</span>
        {stats.data?.after_hours && (
          <span className="faint mono" style={{ fontSize: 11 }}>
            After hours ${fmtPrice(stats.data.after_hours.price)} ({fmtSignedPct(stats.data.after_hours.change_pct)})
          </span>
        )}
      </div>
      <div className="ranges" role="tablist" aria-label="Range">
        {RANGE_KEYS.map((key: RangeKey) => (
          <button key={key} type="button" role="tab" aria-selected={key === range} className={key === range ? "active" : ""} onClick={() => setRange(key)}>
            {key}
          </button>
        ))}
      </div>
      {points.length > 1 ? (
        <ResponsiveContainer width="100%" height={110}>
          <AreaChart data={points} margin={{ top: 4, right: 0, bottom: 0, left: 0 }}>
            <defs>
              <linearGradient id={`fill-${ticker}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={stroke} stopOpacity={0.28} />
                <stop offset="100%" stopColor={stroke} stopOpacity={0.02} />
              </linearGradient>
            </defs>
            <XAxis dataKey="ts" hide />
            <YAxis domain={["auto", "auto"]} hide />
            <Tooltip
              contentStyle={{ background: "var(--raised)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 }}
              labelStyle={{ color: "var(--muted)" }}
              formatter={(value) => [`$${fmtPrice(Number(value))}`, "Price"]}
            />
            <Area type="monotone" dataKey="price" stroke={stroke} strokeWidth={1.6} fill={`url(#fill-${ticker})`} isAnimationActive={false} />
          </AreaChart>
        </ResponsiveContainer>
      ) : (
        <div className="empty">{history.isError ? "Chart unavailable for this range." : "Loading chart…"}</div>
      )}
      {rows.length > 0 && (
        <div className="stats">
          {rows.map((row) => (
            <div key={row.label}><span className="faint">{row.label}</span><span className="v">{row.value}</span></div>
          ))}
        </div>
      )}
      {profile.summary && (
        <details className="about">
          <summary>About {name}</summary>
          <div className="faint" style={{ margin: "4px 0" }}>
            {[profile.sector, profile.industry, profile.employees ? `${profile.employees} employees` : null].filter(Boolean).join(" · ")}
            {profile.website && (
              <>
                {" · "}
                <a href={profile.website} target="_blank" rel="noopener noreferrer">{profile.website.replace(/^https?:\/\//, "").replace(/\/$/, "")}</a>
              </>
            )}
          </div>
          <div>{profile.summary}</div>
        </details>
      )}
    </section>
  );
}
