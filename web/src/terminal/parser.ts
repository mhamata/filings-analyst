// The command line's strict grammar (D3) and the palette's suggestions, as pure
// functions over the symbol directory. Order: [TICKER] [FUNCTION] [ARGS...], or
// a page, or a command. Only the first word can name an issuer. An unknown or
// misplaced word refuses the whole command; nothing changes.
import { rankSymbols } from "../features/symbols/rank";
import {
  ARGS, COMMAND_DESCRIPTIONS, COMMAND_WORDS, FUNCTIONS, FUNCTION_CODES, PAGE_DEFS, PAGE_WORDS,
  isReservedWord, resolveFunction, type CommandWord, type FnCode, type PageId,
} from "./catalog";

export interface SymbolDirectory {
  /** False until /api/symbols has answered; no word can be checked before. */
  ready: boolean;
  rows: readonly (readonly [string, string])[];
  tickers: ReadonlySet<string>;
  /** Tickers with filings in the corpus, when known. */
  ingested: ReadonlySet<string> | null;
}

export function makeDirectory(rows: readonly (readonly [string, string])[] | undefined, ingested?: readonly string[]): SymbolDirectory {
  return {
    ready: rows !== undefined,
    rows: rows ?? [],
    tickers: new Set((rows ?? []).map(([ticker]) => ticker.toUpperCase())),
    ingested: ingested ? new Set(ingested) : null,
  };
}

export interface ParsedCommand {
  /** The normalized command, as kept in history. */
  raw: string;
  ticker: string | null;
  /** The ticker was forced with `$`. */
  forced: boolean;
  /** The explicit function, or the one the options imply. */
  fn: FnCode | null;
  st: Record<string, string>;
  /** Option words in the order typed (for messages). */
  options: string[];
  page: PageId | null;
  action: CommandWord | null;
}

export type ParseResult =
  | { ok: true; command: ParsedCommand }
  | { ok: false; token: string; message: string; suggestion: string | null };

type Token =
  | { kind: "ticker"; value: string; forced: boolean }
  | { kind: "function"; value: FnCode }
  | { kind: "page"; value: PageId }
  | { kind: "arg"; value: string }
  | { kind: "command"; value: CommandWord };

type Classified = { ok: true; token: Token } | { ok: false; message: string; suggestion: string | null };

export function tokenize(input: string): string[] {
  return input.toUpperCase().trim().split(/\s+/).filter(Boolean);
}

function reserved(word: string): Token | null {
  const fn = resolveFunction(word);
  if (fn) return { kind: "function", value: fn };
  if (word in PAGE_WORDS) return { kind: "page", value: PAGE_WORDS[word] };
  if (word in ARGS) return { kind: "arg", value: word };
  if (word === "?") return { kind: "command", value: "HELP" };
  if ((COMMAND_WORDS as readonly string[]).includes(word)) return { kind: "command", value: word as CommandWord };
  return null;
}

export const NO_MATCH_HINT = "Type a listed ticker or a function code; HELP shows the syntax.";

const nothingChanged = (text: string, suggestion: string | null, hint = false): Classified => ({
  ok: false,
  message: `${text} Nothing changed.${suggestion ? ` Did you mean ${suggestion}?` : hint ? ` ${NO_MATCH_HINT}` : ""}`,
  suggestion,
});

const loading = (word: string): Classified =>
  ({ ok: false, message: `The symbol directory is still loading, so ${word} cannot be checked yet. Nothing changed.`, suggestion: null });

/**
 * Whether a first word that is both a function code and a listed ticker, and
 * is followed only by that function's own options, means the function (FA Q
 * ADJ, G 1Y). FA and G are real tickers; `$FA Q` still means the issuer.
 */
function functionWithOwnOptions(words: readonly string[]): boolean {
  const fn = resolveFunction(words[0]);
  if (!fn) return false;
  return words.slice(1).every((word) => ARGS[word]?.fn === fn);
}

/** Classify the word at `index`; only index 0 may be an issuer. */
export function classifyAt(words: readonly string[], index: number, directory: SymbolDirectory): Classified {
  const word = words[index];
  if (index > 0) {
    if (word.startsWith("$")) return nothingChanged(`${word} names an issuer; only the first word can name an issuer.`, null);
    const token = reserved(word);
    if (token) return { ok: true, token };
    if (directory.tickers.has(word)) return nothingChanged(`${word} is an issuer; only the first word can name an issuer.`, null);
    if (!directory.ready) return loading(word);
    return nothingChanged(`${word} is not a function, option, page or command.`, nearest(word, directory, false), true);
  }
  if (word.startsWith("$")) {
    const ticker = word.slice(1);
    if (!ticker) return nothingChanged("$ must be followed by a ticker.", null);
    if (!directory.ready) return loading(ticker);
    if (directory.tickers.has(ticker)) return { ok: true, token: { kind: "ticker", value: ticker, forced: true } };
    return nothingChanged(`${ticker} is not in the symbol directory.`, nearest(ticker, directory, true), true);
  }
  const token = reserved(word);
  const listed = directory.tickers.has(word);
  const next = words[1];
  if (listed && next !== undefined) {
    // D3: in two or more words, a listed first word followed by a function or
    // an option is the issuer.
    if (resolveFunction(next)) return { ok: true, token: { kind: "ticker", value: word, forced: false } };
    if (next in ARGS && !functionWithOwnOptions(words)) return { ok: true, token: { kind: "ticker", value: word, forced: false } };
  }
  // A single word that is both reserved and a ticker means the reserved word.
  if (token) return { ok: true, token };
  if (listed) return { ok: true, token: { kind: "ticker", value: word, forced: false } };
  if (!directory.ready) return loading(word);
  return nothingChanged(`${word} is not an issuer or function.`, nearest(word, directory, true), true);
}

export function parseCommand(input: string, directory: SymbolDirectory): ParseResult {
  const words = tokenize(input);
  if (!words.length) return { ok: false, token: "", message: "Type a ticker, a function or a command.", suggestion: null };
  const command: ParsedCommand = { raw: words.join(" "), ticker: null, forced: false, fn: null, st: {}, options: [], page: null, action: null };
  let explicitFn: FnCode | null = null;
  let optionFn: FnCode | null = null;
  let firstOption = "";
  const optionByKey = new Map<string, string>();
  const refuse = (token: string, message: string, suggestion: string | null = null): ParseResult => ({ ok: false, token, message, suggestion });

  for (let index = 0; index < words.length; index++) {
    const word = words[index];
    const classified = classifyAt(words, index, directory);
    if (!classified.ok) return refuse(word, classified.message, classified.suggestion);
    const token = classified.token;
    switch (token.kind) {
      case "ticker":
        command.ticker = token.value;
        command.forced = token.forced;
        break;
      case "function":
        if (explicitFn) return refuse(word, `${word}: one function per command. Nothing changed.`);
        explicitFn = token.value;
        break;
      case "page":
        if (command.page) return refuse(word, `${word}: one page per command. Nothing changed.`);
        command.page = token.value;
        break;
      case "command":
        if (command.action) return refuse(word, `${word}: one command at a time. Nothing changed.`);
        command.action = token.value;
        break;
      case "arg": {
        const arg = ARGS[token.value];
        if (optionFn && optionFn !== arg.fn) return refuse(word, `${word} is an option for ${arg.fn}, but ${firstOption} is for ${optionFn}. Nothing changed.`);
        const earlier = optionByKey.get(arg.key);
        if (earlier && earlier !== word) return refuse(word, `${word} conflicts with ${earlier}. Nothing changed.`);
        optionFn = arg.fn;
        firstOption ||= word;
        if (!earlier) {
          optionByKey.set(arg.key, word);
          command.st[arg.key] = arg.value;
          command.options.push(word);
        }
        break;
      }
    }
  }
  if (explicitFn && optionFn && explicitFn !== optionFn) {
    const word = command.options[0];
    return refuse(word, `${word} is an option for ${optionFn}, not ${explicitFn}. Nothing changed.`);
  }
  command.fn = explicitFn ?? optionFn;
  return { ok: true, command };
}

// ---------------------------------------------------------------- suggestions by edit distance

export function levenshtein(a: string, b: string): number {
  if (a === b) return 0;
  let previous = Array.from({ length: b.length + 1 }, (_, index) => index);
  for (let i = 1; i <= a.length; i++) {
    const current = [i];
    for (let j = 1; j <= b.length; j++) {
      current[j] = Math.min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
    previous = current;
  }
  return previous[b.length];
}

const RESERVED_POOL: readonly string[] = [
  ...FUNCTION_CODES, ...FUNCTION_CODES.flatMap((code) => FUNCTIONS[code].aliases),
  ...Object.keys(PAGE_WORDS), ...COMMAND_WORDS, ...Object.keys(ARGS),
];

/**
 * The closest known word (prototype rule, p5:260-261): distance 1, or 2 with
 * the same first letter when the typed word has at least 4 characters.
 * Reserved words win ties over tickers.
 */
export function nearest(word: string, directory: SymbolDirectory, withTickers: boolean): string | null {
  let best: string | null = null;
  let bestDistance = Number.POSITIVE_INFINITY;
  const pool: Iterable<string>[] = withTickers ? [RESERVED_POOL, directory.tickers] : [RESERVED_POOL];
  for (const source of pool) {
    for (const candidate of source) {
      if (Math.abs(candidate.length - word.length) > 2 || candidate === word) continue;
      const distance = levenshtein(word, candidate);
      const close = distance <= 1 || (distance === 2 && candidate[0] === word[0] && word.length >= 4);
      if (close && distance < bestDistance) {
        best = candidate;
        bestDistance = distance;
      }
    }
  }
  return best;
}

// ---------------------------------------------------------------- palette rows

export type SuggestionKind = "issuer" | "function" | "option" | "page" | "command";
export interface Suggestion {
  kind: SuggestionKind;
  /** What the row shows. */
  key: string;
  /** What completion inserts; issuers that collide with a reserved word get `$`. */
  insert: string;
  description: string;
  detail: string;
}

export const SECTION_TITLE: Readonly<Record<SuggestionKind, string>> = {
  issuer: "Issuers", function: "Functions", option: "Options", page: "Pages", command: "Commands",
};

const PAGE_NAME = new Map(PAGE_DEFS.map((page) => [page.id, page.name]));

function words(input: string): string[] {
  // Keep a trailing empty word, so "AAPL " suggests nothing until typing resumes.
  return input.toUpperCase().replace(/^\s+/, "").split(/\s+/);
}

/** The palette rows for the last word (prototype suggest, p5:246-254), max 10. */
export function suggest(input: string, directory: SymbolDirectory, limit = 10): Suggestion[] {
  const parts = words(input);
  const index = parts.length - 1;
  const typed = parts[index] ?? "";
  if (!typed) return [];
  const forced = typed.startsWith("$");
  const query = forced ? typed.slice(1) : typed;
  if (!query) return [];
  const rows: Suggestion[] = [];

  if (index === 0) {
    const ingested = directory.ingested ?? new Set<string>();
    for (const match of rankSymbols(query, directory.rows, ingested, forced ? limit : 6)) {
      rows.push({
        kind: "issuer", key: match.ticker, insert: forced || isReservedWord(match.ticker) ? `$${match.ticker}` : match.ticker,
        description: match.name, detail: directory.ingested ? (match.ingested ? "in corpus" : "not indexed") : "issuer",
      });
    }
  }
  if (!forced) {
    for (const code of FUNCTION_CODES) {
      const def = FUNCTIONS[code];
      const text = `${def.title} ${def.description}`.toUpperCase();
      if (code.startsWith(query) || def.aliases.some((alias) => alias.startsWith(query)) || (query.length > 2 && text.includes(query))) {
        rows.push({ kind: "function", key: code, insert: code, description: `${def.title} — ${def.description}`, detail: def.global ? "all issuers" : "function" });
      }
    }
    if (index > 0) {
      for (const [word, arg] of Object.entries(ARGS)) {
        if (word.startsWith(query)) rows.push({ kind: "option", key: word, insert: word, description: `${arg.fn} ${arg.key} = ${arg.label}`, detail: "option" });
      }
    }
    for (const [word, id] of Object.entries(PAGE_WORDS)) {
      if (word.startsWith(query)) rows.push({ kind: "page", key: word, insert: word, description: `Switch to the ${PAGE_NAME.get(id)} page`, detail: "page" });
    }
    for (const word of COMMAND_WORDS) {
      if (word.startsWith(query)) rows.push({ kind: "command", key: word, insert: word, description: COMMAND_DESCRIPTIONS[word], detail: "command" });
    }
  }

  // The row that matches how the typed word already reads goes first, so the
  // highlighted row is what Enter will run.
  const classified = classifyAt(parts, index, directory);
  if (classified.ok) {
    const token = classified.token;
    const key = token.kind === "ticker" ? token.value : token.kind === "function" ? token.value : typed;
    const kind: SuggestionKind = token.kind === "ticker" ? "issuer" : token.kind === "arg" ? "option" : token.kind;
    const at = rows.findIndex((row) => row.kind === kind && (row.key === key || row.key === typed));
    if (at > 0) rows.unshift(...rows.splice(at, 1));
  }
  return rows.slice(0, limit);
}

/** Replace the last word with a suggestion. */
export function completeWith(input: string, row: Suggestion, trailingSpace: boolean): string {
  const parts = input.replace(/^\s+/, "").split(/\s+/);
  parts[parts.length - 1] = row.insert;
  return parts.join(" ") + (trailingSpace ? " " : "");
}

/**
 * D3 Enter rule: a row the user moved to is taken; otherwise the top row is
 * completed only when the typed last word is not itself valid, so a real
 * ticker such as GO runs as typed instead of becoming GOOG.
 */
export function resolveEnter(input: string, rows: readonly Suggestion[], selected: number, moved: boolean, directory: SymbolDirectory): string {
  const parts = tokenize(input);
  if (!parts.length || !rows.length || /\s$/.test(input)) return input.trim();
  if (moved && rows[selected]) return completeWith(input.trim(), rows[selected], false);
  const last = classifyAt(parts, parts.length - 1, directory);
  if (last.ok) return input.trim();
  return completeWith(input.trim(), rows[0], false);
}
