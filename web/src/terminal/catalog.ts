// The terminal's vocabulary: function codes, pages, command options and link
// groups (prototype p3-data.js FN, ALIAS, PAGECMD, ARGS, PAGE_DEFS). Pure data,
// shared by the parser, the layout logic and the window registry.

export const FUNCTION_CODES = [
  "DES", "PROF", "VAL", "KPI", "OWN", "G", "FA", "ERN", "EE",
  "GUID", "EVT", "TR", "CF", "N", "QM", "CAL", "ECO", "NOTE", "ALRT", "TEAM",
  "GC", "ECST", "FXC", "NRG", "COT", "WMAC",
] as const;
export type FnCode = (typeof FUNCTION_CODES)[number];

export interface FunctionDef {
  code: FnCode;
  title: string;
  description: string;
  /** Default size in grid cells. */
  w: number;
  h: number;
  aliases: readonly string[];
  /** Global windows list every issuer; their link only routes clicked rows. */
  global: boolean;
  /** One window of this function per page, whatever its link (D8). */
  single: boolean;
  /** The build slice that replaces the placeholder with real content. */
  slice: "S3.2" | "S3.3" | "S8.5" | "S9.10" | "M1" | "M2" | "M3";
}

const fn = (code: FnCode, title: string, description: string, w: number, h: number,
  extra: { aliases?: readonly string[]; global?: boolean; single?: boolean; slice: FunctionDef["slice"] }): FunctionDef =>
  ({ code, title, description, w, h, aliases: extra.aliases ?? [], global: extra.global ?? false, single: extra.single ?? false, slice: extra.slice });

export const FUNCTIONS: Readonly<Record<FnCode, FunctionDef>> = {
  DES: fn("DES", "Company snapshot", "Identity, price, next event, key stats", 7, 6, { slice: "S3.2" }),
  PROF: fn("PROF", "Business profile", "Segments, geography, competitors, 10-K risks", 9, 6, { slice: "S3.3" }),
  VAL: fn("VAL", "Valuation", "Multiples vs history and peers; dated EV bridge", 8, 6, { aliases: ["RV"], slice: "S3.3" }),
  KPI: fn("KPI", "Operating metrics", "Retention, RPO, customers, margins by quarter", 9, 6, { slice: "S3.3" }),
  OWN: fn("OWN", "Holders & insiders", "13F holders, Form 4 activity, share count", 6, 6, { aliases: ["HDS"], slice: "S3.3" }),
  G: fn("G", "Price chart", "Price, volume, earnings markers", 8, 6, { aliases: ["GP", "GIP"], slice: "S3.2" }),
  FA: fn("FA", "Financial statements", "Income, balance, cash flow · GAAP/adjusted · Q/A/TTM", 9, 6, { slice: "S3.2" }),
  ERN: fn("ERN", "Earnings history", "Reported results by quarter", 10, 6, { aliases: ["EARN"], slice: "S3.3" }),
  EE: fn("EE", "Estimates & revisions", "Consensus, dispersion, revision trend", 8, 6, { aliases: ["EM"], slice: "S3.3" }),
  GUID: fn("GUID", "Guidance tracker", "Ranges issued, raised and delivered", 8, 6, { aliases: ["GUIDE"], slice: "S3.3" }),
  EVT: fn("EVT", "Earnings event", "Next print, release and filing states", 8, 7, { aliases: ["EVTS", "ERNL"], slice: "S3.3" }),
  TR: fn("TR", "Call transcript", "Earnings call transcript", 9, 12, { aliases: ["TRAN"], slice: "S3.3" }),
  CF: fn("CF", "Filings & sources", "8-K, 10-Q, 10-K reader with highlights", 8, 12, { single: true, slice: "S3.2" }),
  N: fn("N", "News & filings feed", "Filings, company and macro items", 6, 7, { aliases: ["CN"], slice: "S3.2" }),
  QM: fn("QM", "Watchlist monitor", "Prices, print dates, alerts", 10, 6, { aliases: ["W", "WATCH"], global: true, slice: "S3.3" }),
  CAL: fn("CAL", "Earnings calendar", "Week view of company prints", 14, 6, { global: true, slice: "S3.2" }),
  ECO: fn("ECO", "Economic calendar", "Macro releases: prior, consensus, actual", 7, 6, { global: true, slice: "S3.2" }),
  NOTE: fn("NOTE", "Thesis checklist", "Pre-committed checks for the print", 8, 6, { aliases: ["NOTES", "THESIS"], slice: "S3.3" }),
  ALRT: fn("ALRT", "Alerts", "Server inbox, rules and watchlists", 8, 8, { aliases: ["ALERT", "ALERTS"], global: true, single: true, slice: "S8.5" }),
  TEAM: fn("TEAM", "Team spaces", "Shared versions, review trail, members and roles", 9, 10, { aliases: ["SPACE", "SPACES"], global: true, single: true, slice: "S9.10" }),
  // Markets windows read free public publishers (docs/MARKETS-BUILD-PLAN.md).
  GC: fn("GC", "Treasury curve", "Par yield curve, tenor changes in bp, spreads, auctions", 7, 7, { aliases: ["YC", "UST"], global: true, single: true, slice: "M1" }),
  ECST: fn("ECST", "Rates & macro", "Policy rates, money, inflation and jobs tiles", 8, 7, { aliases: ["RATES"], global: true, single: true, slice: "M1" }),
  FXC: fn("FXC", "FX cross rates", "ECB reference rates: 8-currency grid and history", 9, 7, { aliases: ["FX"], global: true, single: true, slice: "M1" }),
  NRG: fn("NRG", "Energy", "Inventories vs 5-year range, production, spot prices", 8, 6, { aliases: ["EIA", "OIL"], global: true, single: true, slice: "M2" }),
  COT: fn("COT", "Futures positioning", "CFTC net positions, weekly change, 3-year percentile", 8, 6, { aliases: ["CFTC"], global: true, single: true, slice: "M2" }),
  WMAC: fn("WMAC", "World macro", "Country growth, inflation, jobs, policy rate, 10Y", 8, 6, { aliases: ["INTL"], global: true, single: true, slice: "M3" }),
};

const ALIASES: ReadonlyMap<string, FnCode> = new Map(
  FUNCTION_CODES.flatMap((code) => FUNCTIONS[code].aliases.map((alias) => [alias, code] as const)),
);

export function isFnCode(value: string): value is FnCode {
  return (FUNCTION_CODES as readonly string[]).includes(value);
}

/** A function code or one of its aliases, resolved to the code. */
export function resolveFunction(token: string): FnCode | null {
  if (isFnCode(token)) return token;
  return ALIASES.get(token) ?? null;
}

export const GROUPS = ["red", "amber", "green", "blue"] as const;
export type GroupId = (typeof GROUPS)[number];
export const GROUP_NAME: Readonly<Record<GroupId, string>> = { red: "Red", amber: "Amber", green: "Green", blue: "Blue" };

/** Real issuers present both in the demo fixtures and in the local corpus. */
export const DEFAULT_GROUPS: Readonly<Record<GroupId, string>> = { red: "AAPL", amber: "MSFT", green: "NVDA", blue: "AMZN" };

export const PAGE_IDS = ["prep", "live", "post", "company", "market", "macro"] as const;
export type PageId = (typeof PAGE_IDS)[number];

type DefaultWindow = readonly [FnCode, number, number, number, number, Record<string, string>?, GroupId?];
export interface PageDef {
  id: PageId;
  name: string;
  hint: string;
  windows: readonly DefaultWindow[];
}

// Default layouts from prototype inventory §5.1 (grid x, y, w, h).
export const PAGE_DEFS: readonly PageDef[] = [
  { id: "prep", name: "Prep", hint: "before the print", windows: [
    ["EVT", 0, 0, 7, 6], ["ERN", 7, 0, 10, 6], ["EE", 17, 0, 7, 6], ["GUID", 0, 6, 8, 6], ["NOTE", 8, 6, 8, 6], ["G", 16, 6, 8, 6]] },
  { id: "live", name: "Live print", hint: "release + call", windows: [
    ["EVT", 0, 0, 9, 7], ["TR", 9, 0, 9, 12], ["N", 18, 0, 6, 7], ["G", 0, 7, 9, 5, { range: "1D" }], ["QM", 18, 7, 6, 5]] },
  { id: "post", name: "Post-mortem", hint: "after the print", windows: [
    ["EVT", 0, 0, 8, 6], ["EE", 8, 0, 8, 6], ["CF", 16, 0, 8, 12], ["FA", 0, 6, 9, 6], ["NOTE", 9, 6, 7, 6]] },
  { id: "company", name: "Company", hint: "DES, split", windows: [
    ["DES", 0, 0, 7, 6], ["PROF", 7, 0, 9, 6], ["VAL", 16, 0, 8, 6], ["KPI", 0, 6, 9, 6], ["FA", 9, 6, 9, 6], ["OWN", 18, 6, 6, 6]] },
  { id: "market", name: "Market", hint: "watchlist + calendars", windows: [
    ["QM", 0, 0, 10, 6], ["CAL", 10, 0, 14, 6], ["N", 0, 6, 9, 6], ["G", 9, 6, 8, 6, {}, "amber"], ["ECO", 17, 6, 7, 6]] },
  { id: "macro", name: "Macro", hint: "rates, curve, FX, energy", windows: [
    ["GC", 0, 0, 7, 7], ["ECST", 7, 0, 8, 7], ["FXC", 15, 0, 9, 7], ["NRG", 0, 7, 8, 5], ["COT", 8, 7, 8, 5], ["WMAC", 16, 7, 8, 5]] },
];

/** Pages added after layouts were first saved; an older saved record lacks them. */
export const LATER_PAGES: readonly PageId[] = ["macro"];

export const PAGE_WORDS: Readonly<Record<string, PageId>> = {
  PREP: "prep", LIVE: "live", POST: "post", COMPANY: "company", CO: "company", MARKET: "market", MKT: "market",
  MACRO: "macro", MAC: "macro",
};

export interface ArgDef {
  fn: FnCode;
  key: string;
  value: string;
  label: string;
}

/** Command options; each belongs to one function and implies it. */
export const ARGS: Readonly<Record<string, ArgDef>> = {
  Q: { fn: "FA", key: "per", value: "Q", label: "quarterly" },
  A: { fn: "FA", key: "per", value: "A", label: "annual" },
  TTM: { fn: "FA", key: "per", value: "TTM", label: "trailing twelve months" },
  GAAP: { fn: "FA", key: "basis", value: "GAAP", label: "GAAP as reported" },
  ADJ: { fn: "FA", key: "basis", value: "ADJ", label: "adjusted basis requested" },
  IS: { fn: "FA", key: "stmt", value: "IS", label: "income statement" },
  BS: { fn: "FA", key: "stmt", value: "BS", label: "balance sheet" },
  CASH: { fn: "FA", key: "stmt", value: "CF", label: "cash flow statement" },
  "1D": { fn: "G", key: "range", value: "1D", label: "one day" },
  "5D": { fn: "G", key: "range", value: "5D", label: "five days" },
  "1M": { fn: "G", key: "range", value: "1M", label: "one month" },
  "6M": { fn: "G", key: "range", value: "6M", label: "six months" },
  "1Y": { fn: "G", key: "range", value: "1Y", label: "one year" },
};

export const COMMAND_WORDS = ["TILE", "UNDO", "HELP", "AI"] as const;
export type CommandWord = (typeof COMMAND_WORDS)[number];
export const COMMAND_DESCRIPTIONS: Readonly<Record<CommandWord, string>> = {
  TILE: "Tile the open windows",
  UNDO: "Undo the last layout change",
  HELP: "Keyboard and command syntax",
  AI: "Show the AI dock and focus the question box",
};

/** A word the grammar reserves; a single reserved word never means a ticker. */
export function isReservedWord(token: string): boolean {
  return resolveFunction(token) !== null || token in PAGE_WORDS || token in ARGS ||
    (COMMAND_WORDS as readonly string[]).includes(token) || token === "?";
}
