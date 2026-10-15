import { useEffect, useRef, useState } from "react";
import { useAppStore } from "../../state/store";
import { useChatStore } from "../../state/chat";
import { openDocument } from "../documents/state";
import { useDialogFocus } from "../settings/useDialogFocus";
import { CHART_RANGES, INDICATOR_LABELS, defaultInterval, intervalsFor, isIntraday, safeSource, validTicker, type ChartAdjustment, type ChartInterval, type ChartRange, type ChartStyle, type Indicator } from "./models";
import { PriceChart } from "./PriceChart";
import { useChartSettings } from "./state";
import { useCharts } from "./useCharts";
import { InsiderChart } from "./InsiderChart";
import { eventDate, type ChartEvent } from "./insiderMarkers";
import { Transaction } from "../activity/CompanyActivity";
import "./charts.css";

const intervalLabels: Record<ChartInterval, string> = { "5m": "5 minutes", "30m": "30 minutes", "1d": "Daily", "1wk": "Weekly", "1mo": "Monthly" };
const stamp = (value: string) => new Date(value).toLocaleString("en-US", { timeZone: "UTC", month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" }) + " UTC";

export function ChartWorkspace({ ticker, compact = false }: { ticker: string; compact?: boolean }) {
  const settings = useChartSettings();
  const [peerText, setPeerText] = useState(settings.peer);
  const [peerError, setPeerError] = useState("");
  const [fullscreen, setFullscreen] = useState(false);
  const [selectedMarker, setSelectedMarker] = useState<ChartEvent | null>(null);
  const root = useRef<HTMLElement>(null);
  useDialogFocus(fullscreen, root, () => setFullscreen(false));
  const query = useCharts(ticker, settings.range, settings.interval, settings.adjustment);
  const peer = settings.peer && settings.peer !== ticker ? settings.peer : "";
  const peerQuery = useCharts(peer || ticker, settings.range, settings.interval, settings.adjustment, Boolean(peer));
  useEffect(() => { setPeerText(settings.peer); setPeerError(""); }, [settings.peer]);
  useEffect(() => { setSelectedMarker(null); }, [ticker, settings.range, settings.interval, settings.adjustment, settings.insiderTransactions]);
  // Fullscreen Escape and Tab behavior belongs to the shared dialog hook, so
  // hidden chart controls never create a second, competing focus trap.
  const selectRange = (range: ChartRange) => {
    const interval = defaultInterval(range);
    useChartSettings.setState({ range, interval, ...(isIntraday(interval) ? { adjustment: "splits" } : {}) });
  };
  const toggleIndicator = (key: Indicator) => useChartSettings.setState({ indicators: settings.indicators.includes(key) ? settings.indicators.filter((item) => item !== key) : [...settings.indicators, key] });
  const data = !query.isError && !query.isLoading && query.data?.availability !== "unavailable" ? query.data : undefined;
  const peerData = peer && !peerQuery.isError && !peerQuery.isLoading && peerQuery.data?.availability !== "unavailable" ? peerQuery.data : undefined;
  const Chart = settings.insiderTransactions ? InsiderChart : PriceChart;
  const source = safeSource(data?.source_url ?? null);
  const markerSource = safeSource(selectedMarker?.source_url ?? null);
  const advancedControls = (<details className={`chart-control-details${compact ? " compact-options" : ""}`} open={compact ? undefined : true}><summary hidden={!compact}>Chart controls · {settings.style} · {intervalLabels[settings.interval]}</summary><div className="chart-advanced-options">
      <label>Display<select value={settings.style} onChange={(event) => useChartSettings.setState({ style: event.target.value as ChartStyle })}><option value="candles">Candles</option><option value="ohlc">OHLC bars</option><option value="line">Line</option><option value="area">Area</option><option value="baseline">Baseline</option></select></label>
      <label>Interval<select value={settings.interval} onChange={(event) => useChartSettings.setState({ interval: event.target.value as ChartInterval })}>{intervalsFor(settings.range).map((interval) => <option key={interval} value={interval}>{intervalLabels[interval]}</option>)}</select></label>
      <label>Price adjustment<select disabled={isIntraday(settings.interval)} value={settings.adjustment} onChange={(event) => useChartSettings.setState({ adjustment: event.target.value as ChartAdjustment })}><option value="splits">Splits</option><option value="splits_and_dividends">Splits + dividends</option></select></label>
      <details className="chart-indicators"><summary>Indicators ({settings.indicators.length})</summary><div>{(Object.keys(INDICATOR_LABELS) as Indicator[]).map((key) => <label key={key}><input type="checkbox" checked={settings.indicators.includes(key)} disabled={key === "vwap" && !isIntraday(settings.interval)} onChange={() => toggleIndicator(key)} />{INDICATOR_LABELS[key]}{key === "vwap" && !isIntraday(settings.interval) ? " · intraday only" : ""}</label>)}</div></details>
      <label className="chart-check"><input type="checkbox" checked={settings.crosshair} onChange={(event) => useChartSettings.setState({ crosshair: event.target.checked })} />Crosshair</label>
      <label className="chart-check"><input type="checkbox" checked={settings.logarithmic} onChange={(event) => useChartSettings.setState({ logarithmic: event.target.checked })} />Log scale</label>
      </div></details>);
  const contextControls = (<details className="chart-context-options"><summary>Compare & filed events{peer ? ` · comparing ${peer}` : ""}</summary><div className="chart-context-controls"><form onSubmit={(event) => {
      event.preventDefault(); const candidate = peerText.trim().toUpperCase();
      if (candidate && (!validTicker(candidate) || candidate === ticker)) { setPeerError("Choose a valid, different ticker to compare."); return; }
      setPeerError(""); setPeerText(candidate); useChartSettings.setState({ peer: candidate });
    }}><label>Compare<input value={peerText} onChange={(event) => setPeerText(event.target.value)} placeholder="Ticker" maxLength={12} aria-label="Comparison ticker" autoCapitalize="characters" /></label><button type="submit">Apply comparison</button>{settings.peer && <button type="button" onClick={() => { setPeerText(""); setPeerError(""); useChartSettings.setState({ peer: "" }); }}>Clear comparison</button>}</form>
      <fieldset><legend>Filed event markers</legend>{(["K", "Q", "E", "4"] as const).map((label) => <label key={label}><input type="checkbox" checked={settings.markerTypes.includes(label)} onChange={() => useChartSettings.setState({ markerTypes: settings.markerTypes.includes(label) ? settings.markerTypes.filter((item) => item !== label) : [...settings.markerTypes, label] })} />{({ K: "10-K", Q: "10-Q", E: "Earnings 8-K", "4": "Form 4" })[label]}</label>)}</fieldset><label><input type="checkbox" checked={settings.insiderTransactions} onChange={(event) => useChartSettings.setState({ insiderTransactions: event.target.checked })} />Insider purchases / sales</label>
    </div></details>);
  const sourceDetails = data ? (<div className="chart-source"><div className="chart-source-line"><strong className={data.is_synthetic ? "chart-synthetic" : undefined}>{data.is_synthetic ? "DEMO · SYNTHETIC OHLCV" : data.source}</strong><span>{data.currency} · {data.bars.length.toLocaleString()} bars</span>{source && <a href={source} target="_blank" rel="noopener noreferrer">Price source ↗</a>}</div><div className="chart-source-line"><strong>{settings.adjustment === "splits" ? "Split-adjusted prices" : "Split- and dividend-adjusted prices"}</strong><span>{data.exchange_timezone}</span></div><details><summary>Source timing & adjustment details</summary><p>{data.adjustment_note}</p><p>{data.message}</p><p>{data.as_of ? `Last bar starts ${stamp(data.as_of)} · ` : ""}Source checked {stamp(data.retrieved_at)}</p></details>{data.availability === "degraded" && <p className="chart-notice">{data.message}</p>}</div>) : null;
  const comparisonDetails = peerData && <p className="chart-comparison-source"><span className="chart-primary-key">{ticker}</span> vs <span className="chart-peer-key">{peerData.ticker}</span> · {peerData.source} · checked {stamp(peerData.retrieved_at)} · {peerData.adjustment_note}{safeSource(peerData.source_url) && <> <a href={safeSource(peerData.source_url)} target="_blank" rel="noopener noreferrer">Comparison source ↗</a></>}</p>;
  return <section ref={root} className={`charts-workspace${compact ? " charts-compact" : ""}${fullscreen ? " charts-fullscreen" : ""}`} aria-label={compact ? `${ticker} compact chart` : "Chart workspace"} role={fullscreen ? "dialog" : undefined} aria-modal={fullscreen ? true : undefined}>
    <header className="charts-header"><h2>{ticker} <span>Chart</span></h2>{compact ? <button type="button" onClick={() => { useAppStore.getState().setTicker(ticker); useAppStore.getState().setWorkTab("chart"); useChatStore.getState().setMobile("work"); }}>Open full chart</button>
      : <button type="button" onClick={() => setFullscreen(!fullscreen)}>{fullscreen ? "Exit fullscreen" : "Fullscreen"}</button>}</header>
    <div className="chart-controls">
      <div className="chart-ranges" role="group" aria-label="Chart range">{CHART_RANGES.map((range) => <button key={range} type="button" aria-pressed={settings.range === range} onClick={() => selectRange(range)}>{range}</button>)}</div>
      {!compact && advancedControls}
    </div>
    {!compact && contextControls}
    {peerError && <p role="alert" className="chart-notice">{peerError}</p>}
    {query.isError ? <div role="alert" className="chart-empty"><h3>Price history could not load</h3><p>{query.error?.message}</p><button type="button" onClick={() => void query.refetch()}>Retry chart</button></div> : query.isLoading ? <p role="status" className="chart-empty">Loading price bars and source details.</p> : query.data?.availability === "unavailable" ? <div className="chart-empty"><h3>Price history is unavailable</h3><p>{query.data.message}</p><button type="button" onClick={() => void query.refetch()}>Retry chart</button></div> : !data ? <p role="status" className="chart-empty">Waiting for the workspace data mode.</p> : <>
      {compact ? <div className="chart-compact-source"><strong>{data.is_synthetic ? "DEMO · SYNTHETIC" : data.currency}</strong><span>{settings.adjustment === "splits" ? "Split-adjusted prices" : "Split- and dividend-adjusted prices"} · last bar {data.bars.at(-1)?.session_date ?? "unavailable"}</span>{source && <a href={source} target="_blank" rel="noopener noreferrer">Source ↗</a>}</div> : sourceDetails}
      {peer && !peerData && <p className="chart-notice" role="status">{peerQuery.isLoading ? `Loading ${peer} comparison.` : `${peer} comparison unavailable: ${peerQuery.error?.message ?? peerQuery.data?.message ?? "No source data."}`} <button type="button" onClick={() => void peerQuery.refetch()}>Retry comparison</button></p>}
      {!compact && comparisonDetails}
      <Chart data={data} peer={peerData} compact={compact} style={settings.style} indicators={settings.indicators.filter((key) => key !== "vwap" || isIntraday(settings.interval))} crosshair={settings.crosshair} logarithmic={settings.logarithmic} markers={data.markers.filter((marker) => settings.markerTypes.includes(marker.label))} onMarker={setSelectedMarker} />
      {compact && <><div className="chart-controls chart-controls-below">{advancedControls}</div>{contextControls}<details className="chart-compact-provenance"><summary>Price sources, timing & adjustment</summary>{sourceDetails}{comparisonDetails}</details></>}
      {selectedMarker && <aside className="chart-event-detail" aria-label="Selected filing event"><h3>{selectedMarker.title} · {eventDate(selectedMarker)}</h3><p>{selectedMarker.accession} · Filed {selectedMarker.filing_date}</p>{selectedMarker.transaction && <Transaction item={selectedMarker.transaction} />}<div>{selectedMarker.can_read && <button type="button" onClick={() => { setFullscreen(false); openDocument({ ticker, accession: selectedMarker.accession, form: selectedMarker.form, ...(selectedMarker.label === "E" ? { item: "2.02" } : {}) }); }}>Read filing in workspace</button>}{markerSource && <a href={markerSource} target="_blank" rel="noopener noreferrer">Original SEC filing ↗</a>}{!selectedMarker.can_read && !selectedMarker.transaction && <span>This filing has not been indexed for the workspace reader.</span>}<button type="button" onClick={() => setSelectedMarker(null)}>Close filing details</button></div></aside>}
      <footer className="chart-method"><p>{data.marker_message}</p><details><summary>How these chart indicators are calculated</summary><p>Indicators use the selected interval and price adjustment. SMA uses a full rolling window. EMA starts at the first close and hides the first N−1 bars. Bollinger bands use a 20-bar mean and two population standard deviations. RSI uses 14 changes, then Wilder smoothing. MACD uses EMA 12 minus EMA 26; its 9-bar signal starts only after MACD is available. Volume shows the provider's bar volume only; the prior-20-session average volume is the server's market statistic, shown with its session window in the company console's market context. Intraday VWAP uses typical price × volume and resets each exchange session date. Missing volume invalidates that session's remaining VWAP.</p><p>Warm-up values remain unavailable until enough observed bars exist. Missing sessions are not invented. Weekly and monthly bars aggregate daily OHLCV into calendar weeks and months after applying the selected price adjustment. Baseline uses the first visible close. Indicators describe price history and are not filing evidence.</p></details></footer>
    </>}
  </section>;
}

export function ChartsTab() {
  const ticker = useAppStore((state) => state.ticker);
  return <ChartWorkspace ticker={ticker} />;
}
