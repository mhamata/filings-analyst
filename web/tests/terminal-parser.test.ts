// The command line's strict grammar (D3): refusals that change nothing, the
// positional ticker rule, function-code and ticker collisions, options, the
// palette's suggestions and the Enter rule.
import { describe, expect, it } from "vitest";

import {
  NO_MATCH_HINT, completeWith, levenshtein, makeDirectory, nearest, parseCommand, resolveEnter, suggest,
  type ParsedCommand, type SymbolDirectory,
} from "../src/terminal/parser";

// Real listed symbols that collide with the grammar: CF Industries, First
// Advantage (FA), Genpact (G), Grocery Outlet (GO), Agilent (A), Live Ventures.
const ROWS: [string, string][] = [
  ["AAPL", "Apple Inc."], ["MSFT", "Microsoft Corporation"], ["NVDA", "NVIDIA Corporation"], ["AMZN", "Amazon.com, Inc."],
  ["GOOG", "Alphabet Inc. Class C"], ["GOOGL", "Alphabet Inc. Class A"], ["GO", "Grocery Outlet Holding Corp."],
  ["CF", "CF Industries Holdings, Inc."], ["FA", "First Advantage Corp"], ["G", "Genpact Ltd"], ["A", "Agilent Technologies, Inc."],
  ["LIVE", "Live Ventures Inc"], ["F", "Ford Motor Company"],
];
const directory = makeDirectory(ROWS, ["AAPL", "MSFT", "NVDA", "AMZN"]);
const loading: SymbolDirectory = makeDirectory(undefined);

function parsed(input: string, dir: SymbolDirectory = directory): ParsedCommand {
  const result = parseCommand(input, dir);
  if (!result.ok) throw new Error(`expected ${input} to parse: ${result.message}`);
  return result.command;
}
function refusal(input: string, dir: SymbolDirectory = directory) {
  const result = parseCommand(input, dir);
  if (result.ok) throw new Error(`expected ${input} to be refused`);
  return result;
}

describe("refusals change nothing", () => {
  it("refuses an unknown symbol before a function and says nothing changed", () => {
    const result = refusal("ZZZZ DES");
    expect(result.token).toBe("ZZZZ");
    expect(result.message).toBe(`ZZZZ is not an issuer or function. Nothing changed. ${NO_MATCH_HINT}`);
  });

  it("suggests the nearest ticker by edit distance", () => {
    const result = refusal("AAPPL DES");
    expect(result.suggestion).toBe("AAPL");
    expect(result.message).toContain("Nothing changed. Did you mean AAPL?");
  });

  it("suggests the nearest function code", () => {
    expect(refusal("AAPL DEZ").message).toContain("Did you mean DES?");
  });

  it("only lets the first word name an issuer", () => {
    expect(refusal("AAPL MSFT").message).toBe("MSFT is an issuer; only the first word can name an issuer. Nothing changed.");
  });

  it("refuses an option that belongs to another function", () => {
    expect(refusal("DES ADJ").message).toBe("ADJ is an option for FA, not DES. Nothing changed.");
  });

  it("refuses options of two functions and conflicting options", () => {
    expect(refusal("Q 1Y").message).toContain("1Y is an option for G");
    expect(refusal("FA Q A").message).toBe("A conflicts with Q. Nothing changed.");
  });

  it("refuses two functions in one command", () => {
    expect(refusal("DES G").message).toBe("G: one function per command. Nothing changed.");
  });

  it("refuses $ with an unlisted ticker or with nothing after it", () => {
    expect(refusal("$ZZZZ").message).toContain("ZZZZ is not in the symbol directory. Nothing changed.");
    expect(refusal("$ DES").message).toBe("$ must be followed by a ticker. Nothing changed.");
  });

  it("refuses words it cannot check while the symbol directory loads, but runs reserved words", () => {
    expect(refusal("AAPL DES", loading).message).toBe("The symbol directory is still loading, so AAPL cannot be checked yet. Nothing changed.");
    expect(parsed("DES", loading).fn).toBe("DES");
  });
});

describe("ticker and function", () => {
  it("opens DES for AAPL", () => {
    expect(parsed("AAPL DES")).toMatchObject({ ticker: "AAPL", fn: "DES", forced: false, st: {} });
  });

  it("reads TICKER FA Q ADJ as quarterly FA with the adjusted basis requested", () => {
    expect(parsed("aapl fa q adj")).toMatchObject({ raw: "AAPL FA Q ADJ", ticker: "AAPL", fn: "FA", st: { per: "Q", basis: "ADJ" }, options: ["Q", "ADJ"] });
  });

  it("lets options imply their function", () => {
    expect(parsed("MSFT CASH")).toMatchObject({ ticker: "MSFT", fn: "FA", st: { stmt: "CF" } });
    expect(parsed("1Y")).toMatchObject({ ticker: null, fn: "G", st: { range: "1Y" } });
  });

  it("resolves aliases", () => {
    expect(parsed("AAPL EARN").fn).toBe("ERN");
  });

  it("reads a ticker alone as a ticker", () => {
    expect(parsed("NVDA")).toMatchObject({ ticker: "NVDA", fn: null });
  });
});

describe("function codes that are also tickers (D3)", () => {
  it("reads a single CF as the function", () => {
    expect(parsed("CF")).toMatchObject({ ticker: null, fn: "CF" });
  });

  it("reads $CF as the ticker", () => {
    expect(parsed("$CF")).toMatchObject({ ticker: "CF", forced: true, fn: null });
  });

  it("reads CF followed by a function as the ticker", () => {
    expect(parsed("CF FA")).toMatchObject({ ticker: "CF", fn: "FA" });
  });

  it("reads CF followed by another function's option as the ticker", () => {
    expect(parsed("CF Q")).toMatchObject({ ticker: "CF", fn: "FA", st: { per: "Q" } });
  });

  it("reads a listed function code followed by another function or option as the ticker", () => {
    expect(parsed("FA G")).toMatchObject({ ticker: "FA", fn: "G" });
    expect(parsed("G ADJ")).toMatchObject({ ticker: "G", fn: "FA", st: { basis: "ADJ" } });
  });

  it("reads a function code followed only by its own options as the function", () => {
    expect(parsed("FA Q ADJ")).toMatchObject({ ticker: null, fn: "FA", st: { per: "Q", basis: "ADJ" } });
    expect(parsed("G 1Y")).toMatchObject({ ticker: null, fn: "G", st: { range: "1Y" } });
    expect(parsed("$FA Q")).toMatchObject({ ticker: "FA", fn: "FA", st: { per: "Q" } });
  });

  it("reads reserved single words before tickers: options, pages and commands", () => {
    expect(parsed("A")).toMatchObject({ ticker: null, fn: "FA", st: { per: "A" } });
    expect(parsed("$A")).toMatchObject({ ticker: "A", fn: null });
    expect(parsed("LIVE")).toMatchObject({ ticker: null, page: "live" });
    expect(parsed("$LIVE")).toMatchObject({ ticker: "LIVE", page: null });
  });
});

describe("pages and commands", () => {
  it("switches pages by name or short name", () => {
    expect(parsed("MKT").page).toBe("market");
    expect(parsed("co").page).toBe("company");
  });

  it("recognizes TILE, UNDO, HELP, ? and AI", () => {
    expect(["TILE", "UNDO", "HELP", "?", "AI"].map((word) => parsed(word).action)).toEqual(["TILE", "UNDO", "HELP", "HELP", "AI"]);
  });
});

describe("edit distance", () => {
  it("counts insertions, deletions and substitutions", () => {
    expect(levenshtein("KITTEN", "SITTING")).toBe(3);
    expect(levenshtein("FA", "FAA")).toBe(1);
    expect(levenshtein("", "ABC")).toBe(3);
  });

  it("suggests only close words: distance 1, or 2 with the same first letter and 4+ letters", () => {
    expect(nearest("NVDAA", directory, true)).toBe("NVDA");
    expect(nearest("XQZW", directory, true)).toBeNull();
    expect(nearest("DSE", directory, true)).toBeNull();
  });
});

describe("palette suggestions", () => {
  it("lists issuers for the first word, best match first", () => {
    const rows = suggest("AA", directory);
    expect(rows[0]).toMatchObject({ kind: "issuer", key: "AAPL", insert: "AAPL", detail: "in corpus" });
  });

  it("puts the reading Enter will run first and offers the colliding issuer with $", () => {
    const rows = suggest("CF", directory);
    expect(rows[0]).toMatchObject({ kind: "function", key: "CF" });
    expect(rows.find((row) => row.kind === "issuer" && row.key === "CF")).toMatchObject({ insert: "$CF", detail: "not indexed" });
  });

  it("offers functions and options after the first word, never issuers", () => {
    expect(suggest("AAPL F", directory).every((row) => row.kind !== "issuer")).toBe(true);
    expect(suggest("AAPL FA Q", directory)[0]).toMatchObject({ kind: "option", key: "Q" });
  });

  it("offers nothing after a trailing space and at most ten rows", () => {
    expect(suggest("AAPL ", directory)).toEqual([]);
    expect(suggest("E", directory).length).toBeLessThanOrEqual(10);
  });

  it("completes a colliding issuer with $ so it loads the issuer", () => {
    const issuer = suggest("CF", directory).find((row) => row.kind === "issuer")!;
    expect(completeWith("cf", issuer, true)).toBe("$CF ");
    expect(parsed(completeWith("cf", issuer, false))).toMatchObject({ ticker: "CF", forced: true });
  });
});

describe("Enter rule", () => {
  it("runs a valid typed ticker as typed instead of completing a longer one", () => {
    const rows = suggest("GO", directory);
    expect(rows.map((row) => row.key)).toContain("GOOG");
    expect(resolveEnter("GO", rows, 0, false, directory)).toBe("GO");
  });

  it("completes the top suggestion when the typed word is not valid", () => {
    const rows = suggest("GOO", directory);
    expect(resolveEnter("GOO", rows, 0, false, directory)).toBe("GOOG");
    expect(resolveEnter("AAPL DE", suggest("AAPL DE", directory), 0, false, directory)).toBe("AAPL DES");
  });

  it("takes the row the user moved to", () => {
    const rows = suggest("GO", directory);
    const index = rows.findIndex((row) => row.key === "GOOGL");
    expect(resolveEnter("GO", rows, index, true, directory)).toBe("GOOGL");
  });
});
