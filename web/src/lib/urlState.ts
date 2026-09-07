// URL state, allowlisted both ways. On load the query string may name the
// console symbol, the price range and the trend metric, and nothing else is
// read: a ticker must match the symbol pattern (then upper-cased), a range
// must be one of RANGE_KEYS and a metric one of the metric keys; anything
// else is dropped without being echoed. On every change the three keys are
// written back with history.replaceState, and only those three, so a key or
// a question can never reach the address bar. Mirrors ui/components.py
// _query_choice and _set_query_choice.
import { METRIC_LABELS, RANGE_KEYS, type MetricKey, type RangeKey } from "../api/models";
import { useAppStore } from "../state/store";

const TICKER_PATTERN = /^[A-Za-z0-9.\-]{1,12}$/;
const METRIC_KEYS = Object.keys(METRIC_LABELS) as MetricKey[];

export interface UrlState {
  ticker?: string;
  range?: RangeKey;
  metric?: MetricKey;
}

/** The value the three keys carry; the last repeat wins, as in Streamlit. */
function lastValue(params: URLSearchParams, name: string): string | null {
  const values = params.getAll(name);
  return values.length ? values[values.length - 1] : null;
}

export function parseTicker(raw: string | null): string | undefined {
  if (raw === null || !TICKER_PATTERN.test(raw)) return undefined;
  return raw.toUpperCase();
}

export function parseRange(raw: string | null): RangeKey | undefined {
  return raw !== null && (RANGE_KEYS as readonly string[]).includes(raw) ? (raw as RangeKey) : undefined;
}

export function parseMetric(raw: string | null): MetricKey | undefined {
  return raw !== null && (METRIC_KEYS as readonly string[]).includes(raw) ? (raw as MetricKey) : undefined;
}

/** Read the allowlisted keys from a query string; absent keys stay absent. */
export function parseUrlState(search: string): UrlState {
  const params = new URLSearchParams(search);
  const state: UrlState = {};
  const ticker = parseTicker(lastValue(params, "ticker"));
  const range = parseRange(lastValue(params, "range"));
  const metric = parseMetric(lastValue(params, "metric"));
  if (ticker) state.ticker = ticker;
  if (range) state.range = range;
  if (metric) state.metric = metric;
  return state;
}

/** The query string the address bar shows: the three keys, nothing else. */
export function serializeUrlState(state: Required<UrlState>): string {
  const params = new URLSearchParams();
  params.set("ticker", state.ticker);
  params.set("range", state.range);
  params.set("metric", state.metric);
  return `?${params.toString()}`;
}

/** Replace the query string, keeping the path and the hash; no history entry. */
export function writeUrlState(state: Required<UrlState>): void {
  if (typeof window === "undefined") return;
  const { pathname, hash, search } = window.location;
  const next = serializeUrlState(state);
  if (search === next) return;
  window.history.replaceState(window.history.state, "", `${pathname}${next}${hash}`);
}

/** Apply the accepted URL values to the app store. Called before the first
 *  render, so the console opens on the symbol the link named. */
export function applyUrlState(search: string = window.location.search): UrlState {
  const state = parseUrlState(search);
  const store = useAppStore.getState();
  if (state.ticker) store.setTicker(state.ticker);
  if (state.range) store.setRange(state.range);
  if (state.metric) store.setMetric(state.metric);
  return state;
}

/** Keep the address bar in step with the store. Writes once on bind, so a
 *  link with a stray key is normalised, then on every change. Returns the
 *  unsubscribe function. */
export function bindUrlState(): () => void {
  const snapshot = () => {
    const { ticker, range, metric } = useAppStore.getState();
    return { ticker, range, metric };
  };
  writeUrlState(snapshot());
  return useAppStore.subscribe((state, previous) => {
    if (state.ticker === previous.ticker && state.range === previous.range && state.metric === previous.metric) return;
    writeUrlState({ ticker: state.ticker, range: state.range, metric: state.metric });
  });
}
