import { useId, useMemo, useState } from "react";
import { bollinger, canUseLog, comparePrices, ema, macd, rsi, sessionVwap, sma, type Series } from "./indicators";
import { INDICATOR_LABELS, isIntraday, type ChartOut, type ChartStyle, type Indicator } from "./models";

import { eventDate, type ChartEvent } from "./insiderMarkers";

const LEFT = 16, RIGHT = 86, TOP = 26;
const format = (value: number | null | undefined) => value == null ? "Unavailable" : value.toLocaleString("en-US", Math.abs(value) > 0 && Math.abs(value) < 1 ? { maximumSignificantDigits: 5 } : { maximumFractionDigits: 2 });
const colors: Record<string, string> = { sma20: "#b990d9", sma50: "#deaa5c", sma200: "#e77d91", ema21: "#67b3dd", vwap: "#7abb9b", bollinger: "#899baa" };

function pathOf(values: Series, x: (index: number) => number, y: (value: number) => number): string {
  let path = "", connected = false;
  values.forEach((value, index) => {
    if (value === null || !Number.isFinite(value)) { connected = false; return; }
    path += `${connected ? "L" : "M"}${x(index).toFixed(2)},${y(value).toFixed(2)} `;
    connected = true;
  });
  return path;
}

function scale(values: Series, top: number, height: number, logarithmic = false) {
  const numbers = values.filter((value): value is number => value !== null && Number.isFinite(value));
  let low = numbers.length ? Math.min(...numbers) : 0, high = numbers.length ? Math.max(...numbers) : 1;
  if (low === high) { low -= Math.abs(low) * .01 || 1; high += Math.abs(high) * .01 || 1; }
  if (logarithmic) low = Math.max(low, Number.MIN_VALUE);
  const transform = logarithmic ? Math.log : (value: number) => value;
  const lower = transform(low), upper = transform(high), padding = (upper - lower) * .08;
  const y = (value: number) => top + height * (1 - (transform(value) - lower + padding) / (upper - lower + padding * 2));
  return { y, ticks: [0, 1, 2, 3, 4].map((index) => {
    const value = lower + (upper - lower) * index / 4;
    return logarithmic ? Math.exp(value) : value;
  }) };
}

function Grid({ ticks, y, width, percent = false }: { ticks: number[]; y: (value: number) => number; width: number; percent?: boolean }) {
  return <g className="chart-grid">{ticks.map((value, index) => <g key={index}>
    <line x1={LEFT} x2={width - RIGHT} y1={y(value)} y2={y(value)} />
    <text x={width - RIGHT + 8} y={y(value) + 4}>{format(value)}{percent ? "%" : ""}</text>
  </g>)}</g>;
}

export function PriceChart({ data, peer, style, indicators, crosshair, logarithmic, markers, onMarker, compact = false, width: measuredWidth, priceHeight }: {
  data: ChartOut; peer?: ChartOut; style: ChartStyle; indicators: Indicator[];
  crosshair: boolean; logarithmic: boolean; markers: ChartEvent[]; onMarker: (marker: ChartEvent) => void; compact?: boolean;
  /** Optional drawing size in CSS pixels (a resizable terminal window measures its own box). */
  width?: number; priceHeight?: number;
}) {
  const WIDTH = measuredWidth && measuredWidth > LEFT + RIGHT + 40 ? Math.round(measuredWidth) : compact ? 600 : 1000;
  const PRICE_HEIGHT = priceHeight && priceHeight >= 60 ? Math.round(priceHeight) : compact ? 220 : 290;
  const plotWidth = WIDTH - LEFT - RIGHT;
  const bars = data.bars;
  const [inspection, setInspection] = useState<{ identity: string; index: number } | null>(null);
  const identity = `${data.ticker}/${data.range}/${data.interval}/${data.adjustment}/${bars.at(-1)?.timestamp}`;
  const selected = inspection?.identity === identity ? Math.min(bars.length - 1, inspection.index) : bars.length - 1;
  const inspect = (index: number) => setInspection({ identity, index: Math.max(0, Math.min(bars.length - 1, index)) });
  const id = useId().replaceAll(":", "");
  const values = useMemo(() => {
    const close = bars.map((bar) => bar.close);
    // No volume average is computed here (A12): a 20-session average volume is
    // a market statistic the server supplies with its window and as-of
    // (StatsOut.volume_context); the volume panel draws the provider's bars only.
    return { close, sma20: sma(close, 20), sma50: sma(close, 50), sma200: sma(close, 200), ema21: ema(close, 21),
      bollinger: bollinger(close), vwap: sessionVwap(bars), rsi: rsi(close), macd: macd(close) };
  }, [bars]);
  const comparison = useMemo(() => peer ? comparePrices(bars, peer.bars) : null, [bars, peer]);
  if (!bars.length) return <p>No complete price bars are available.</p>;
  const overlayKeys = indicators.filter((key) => ["sma20", "sma50", "sma200", "ema21", "vwap"].includes(key)) as ("sma20" | "sma50" | "sma200" | "ema21" | "vwap")[];
  const overlayValues = overlayKeys.flatMap((key) => values[key]);
  const primary: Series = comparison ? comparison.primary : values.close;
  const priceValues: Series = comparison ? [...primary, ...comparison.comparison, 0] : [
    ...bars.flatMap((bar) => [bar.low, bar.high]), ...overlayValues,
    ...(indicators.includes("bollinger") ? [...values.bollinger.upper, ...values.bollinger.lower] : []),
  ];
  const logAllowed = !comparison && canUseLog(priceValues);
  const priceScale = scale(priceValues, TOP, PRICE_HEIGHT, logarithmic && logAllowed);
  const x = (index: number) => LEFT + (index + .5) / bars.length * plotWidth;
  const width = Math.max(.5, Math.min(10, plotWidth / bars.length * .7));
  let nextTop = TOP + PRICE_HEIGHT + 38;
  const panels = (["volume", "rsi", "macd"] as const).filter((key) => indicators.includes(key)).map((key) => {
    const top = nextTop; nextTop += 112;
    return { key, top, height: 76 };
  });
  const height = nextTop + 8;
  const bar = bars[selected];
  const prior = selected > 0 ? bars[selected - 1] : null;
  const timeLabel = (stamp: string) => new Date(stamp).toLocaleString("en-US", { timeZone: data.exchange_timezone ?? "UTC", month: "short", day: "numeric", year: "numeric", ...(isIntraday(data.interval) ? { hour: "2-digit", minute: "2-digit" } : {}) });
  const markerAt = (date: string) => {
    for (let index = bars.length - 1; index >= 0; index--) if (bars[index].session_date <= date) return index;
    return 0;
  };
  const closePath = pathOf(primary, x, priceScale.y);
  const readout = (<dl className="chart-readout" id={`${id}-readout`} aria-live="polite">
      <div><dt>{selected === bars.length - 1 ? "Latest bar" : "Inspecting bar"}</dt><dd>{timeLabel(bar.timestamp)}</dd></div>
      {(["open", "high", "low", "close", "volume"] as const).map((key) => <div key={key}><dt>{key}</dt><dd>{format(bar[key])}</dd></div>)}
      <div><dt>Change vs prior bar</dt><dd>{prior ? <>{`${bar.close - prior.close >= 0 ? "+" : ""}${format(bar.close - prior.close)}${prior.close > 0 ? ` (${format((bar.close / prior.close - 1) * 100)}%)` : ""}`}
        {/* Both bars behind the change, so the reader can check it (A12, S3.3). */}
        <small className="chart-change-basis">{` · close ${format(prior.close)} on ${timeLabel(prior.timestamp)} → close ${format(bar.close)} on ${timeLabel(bar.timestamp)}`}</small></> : "Unavailable · no prior bar in this range"}</dd></div>
      {comparison && <><div><dt>{data.ticker} change</dt><dd>{primary[selected] === null ? "Unavailable" : `${format(primary[selected])}%`}</dd></div><div><dt>{peer!.ticker} change</dt><dd>{comparison.comparison[selected] === null ? "Unavailable" : `${format(comparison.comparison[selected])}%`}</dd></div></>}
    </dl>);
  const notices = <>{logarithmic && !logAllowed && <p className="chart-notice">Log scale is unavailable for {comparison ? "percentage comparisons" : "zero or negative prices"}. Showing a linear scale.</p>}
    {comparison && <p className="chart-notice">{comparison.start ? `Price change from ${timeLabel(comparison.start)} · ${data.ticker} (${data.currency}) and ${peer!.ticker} (${peer!.currency}) in their own currencies. Shared timestamps only; no currency conversion or filled gaps.` : "These sources have no shared timestamp with a positive starting price. Comparison is unavailable."} Price overlays are hidden during comparison.</p>}</>;
  return <div className="price-chart">
    {!compact && notices}
    {!compact && readout}
    <div className="chart-canvas" tabIndex={0} role="group" aria-label={`${data.ticker} price chart. Use left and right arrows to inspect bars.`} aria-describedby={`${id}-readout`}
      onKeyDown={(event) => {
        const movement = event.key === "ArrowLeft" ? selected - 1 : event.key === "ArrowRight" ? selected + 1 : event.key === "Home" ? 0 : event.key === "End" ? bars.length - 1 : null;
        if (movement !== null) { event.preventDefault(); inspect(movement); }
      }}>
      <svg viewBox={`0 0 ${WIDTH} ${height}`} aria-hidden="true" onPointerMove={(event) => {
        if (!crosshair) return;
        const bounds = event.currentTarget.getBoundingClientRect();
        if (bounds.width) inspect(Math.floor(((event.clientX - bounds.left) / bounds.width * WIDTH - LEFT) / plotWidth * bars.length));
      }}>
        <defs><clipPath id={`${id}-price`}><rect x={LEFT} y={TOP} width={plotWidth} height={PRICE_HEIGHT} /></clipPath></defs>
        <Grid {...priceScale} width={WIDTH} percent={Boolean(comparison)} />
        <text x={LEFT} y={15} className="chart-panel-label">{comparison ? "PRICE CHANGE %" : `${data.currency ?? "CURRENCY UNKNOWN"} · ${logarithmic && logAllowed ? "LOG" : "LINEAR"}`}</text>
        <g clipPath={`url(#${id}-price)`}>
          {!comparison && (style === "candles" || style === "ohlc") ? bars.map((item, index) => <g key={item.timestamp} className={item.close >= item.open ? "chart-up" : "chart-down"}>
            <line x1={x(index)} x2={x(index)} y1={priceScale.y(item.high)} y2={priceScale.y(item.low)} />
            {style === "candles" ? <rect x={x(index) - width / 2} y={Math.min(priceScale.y(item.open), priceScale.y(item.close))} width={width} height={Math.max(.8, Math.abs(priceScale.y(item.open) - priceScale.y(item.close)))} /> : <path d={`M${x(index) - width / 2},${priceScale.y(item.open)}H${x(index)} M${x(index)},${priceScale.y(item.close)}H${x(index) + width / 2}`} fill="none" />}
          </g>) : <>
            {!comparison && style === "area" && <path d={`${closePath} L${x(bars.length - 1)},${TOP + PRICE_HEIGHT} L${x(0)},${TOP + PRICE_HEIGHT} Z`} className="chart-area" />}
            {!comparison && style === "baseline" ? <>
              <line x1={LEFT} x2={WIDTH - RIGHT} y1={priceScale.y(bars[0].close)} y2={priceScale.y(bars[0].close)} className="chart-baseline" />
              {bars.slice(1).map((item, index) => <path key={item.timestamp} d={`M${x(index)},${priceScale.y(bars[index].close)} L${x(index + 1)},${priceScale.y(item.close)}`} className={item.close >= bars[0].close ? "chart-up" : "chart-down"} fill="none" strokeWidth={2} />)}
            </> : <path d={closePath} className="chart-price-line" />}
            {comparison && <path d={pathOf(comparison.comparison, x, priceScale.y)} className="chart-peer-line" />}
          </>}
          {!comparison && overlayKeys.map((key) => <path key={key} d={pathOf(values[key], x, priceScale.y)} fill="none" stroke={colors[key]} strokeWidth={1.6} />)}
          {!comparison && indicators.includes("bollinger") && ["upper", "middle", "lower"].map((key) => <path key={key} d={pathOf(values.bollinger[key as keyof typeof values.bollinger], x, priceScale.y)} fill="none" stroke={colors.bollinger} strokeWidth={1} strokeDasharray={key === "middle" ? "4 3" : undefined} />)}
        </g>
        {markers.map((marker, index) => <g key={marker.id} onClick={() => onMarker(marker)} style={{ cursor: "pointer" }} transform={`translate(${x(markerAt(eventDate(marker)))},${TOP + PRICE_HEIGHT + 12 + index % 2 * 11})`}>
          {marker.transaction ? <path d={marker.label === "P" ? "M0,-7 L7,6 L-7,6 Z" : "M0,7 L7,-6 L-7,-6 Z"} className={marker.label === "P" ? "chart-up" : "chart-down"} /> : <circle r={6} className="chart-marker" />}<text textAnchor="middle" dy="3" className="chart-marker-text">{marker.label}</text>
        </g>)}
        {[0, Math.floor((bars.length - 1) / 2), bars.length - 1].filter((index, position, all) => all.indexOf(index) === position).map((index) => <text key={index} x={x(index)} y={height - 1} textAnchor={index === 0 ? "start" : index === bars.length - 1 ? "end" : "middle"} className="chart-date">{timeLabel(bars[index].timestamp)}</text>)}
        {panels.map(({ key, top, height: panelHeight }) => {
          const series = key === "volume" ? bars.map((item) => item.volume) : key === "rsi" ? values.rsi : values.macd.line;
          const all = key === "rsi" ? [0, 100] : key === "macd" ? [...values.macd.line, ...values.macd.signal, ...values.macd.histogram, 0] : [...series, 0];
          const panel = scale(all, top, panelHeight);
          return <g key={key}><text x={LEFT} y={top - 7} className="chart-panel-label">{INDICATOR_LABELS[key]}</text><Grid {...panel} width={WIDTH} />
            {key === "volume" ? <>
              {bars.map((item, index) => item.volume === null ? null : <rect key={item.timestamp} x={x(index) - width / 2} y={panel.y(item.volume)} width={width} height={Math.max(0, panel.y(0) - panel.y(item.volume))} className={item.close >= item.open ? "chart-up chart-volume" : "chart-down chart-volume"} />)}
            </> : key === "rsi" ? <>
              {[30, 70].map((level) => <line key={level} x1={LEFT} x2={WIDTH - RIGHT} y1={panel.y(level)} y2={panel.y(level)} className="chart-baseline" />)}
              <path d={pathOf(series, x, panel.y)} className="chart-rsi-line" />
            </> : <>
              {values.macd.histogram.map((value, index) => value === null ? null : <rect key={index} x={x(index) - width / 2} width={width} y={Math.min(panel.y(value), panel.y(0))} height={Math.max(.5, Math.abs(panel.y(value) - panel.y(0)))} className={value >= 0 ? "chart-up chart-volume" : "chart-down chart-volume"} />)}
              <path d={pathOf(values.macd.line, x, panel.y)} className="chart-price-line" /><path d={pathOf(values.macd.signal, x, panel.y)} className="chart-peer-line" />
            </>}
          </g>;
        })}
        {crosshair && <g className="chart-crosshair"><line x1={x(selected)} x2={x(selected)} y1={TOP} y2={height - 20} />{primary[selected] !== null && <line x1={LEFT} x2={WIDTH - RIGHT} y1={priceScale.y(primary[selected]!)} y2={priceScale.y(primary[selected]!)} />}</g>}
      </svg>
    </div>
    {compact && <>{readout}{notices}</>}
    <div className="chart-inspect"><button type="button" onClick={() => inspect(selected - 1)} disabled={selected === 0}>Previous bar</button><label>Inspect bar<input aria-label="Inspect price bar" type="range" min={0} max={bars.length - 1} value={selected} onChange={(event) => inspect(Number(event.target.value))} /></label><button type="button" onClick={() => inspect(selected + 1)} disabled={selected === bars.length - 1}>Next bar</button><button type="button" onClick={() => inspect(bars.length - 1)}>Latest</button></div>
    <dl className="chart-indicator-readout">{indicators.map((key) => {
      // The bar's own volume is in the readout above; no average is derived here.
      if (key === "volume") return null;
      const entries: [string, number | null][] = key === "bollinger" ? [["BB lower", values.bollinger.lower[selected]], ["BB middle", values.bollinger.middle[selected]], ["BB upper", values.bollinger.upper[selected]]] : key === "macd" ? [["MACD", values.macd.line[selected]], ["Signal", values.macd.signal[selected]], ["Histogram", values.macd.histogram[selected]]] : [[INDICATOR_LABELS[key], values[key][selected]]];
      return entries.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value === null ? "Unavailable · warm-up or missing input" : format(value)}</dd></div>);
    })}</dl>
    {markers.length > 0 && <details className="chart-marker-list"><summary>{markers.length} {markers.some((marker) => marker.transaction) ? "filing and transaction events" : "filed events"} in this price window</summary><ul>{markers.map((marker) => <li key={marker.id}><time>{eventDate(marker)}</time><span className="badge">{marker.label}</span><span>{marker.title}</span><button type="button" onClick={() => onMarker(marker)}>Open {marker.transaction ? marker.label === "P" ? "purchase" : "sale" : marker.form} · {eventDate(marker)}</button></li>)}</ul></details>}
  </div>;
}
