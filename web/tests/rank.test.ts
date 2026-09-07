// Parity with fa/symbols.py through the shared fixture generated in Python.
import { describe, expect, it } from "vitest";

import fixture from "../../tests/fixtures/symbol_ranking.json";
import { rankSymbols, topIsConfident } from "../src/features/symbols/rank";

interface Case { query: string; tickers: string[]; scores: number[]; confident: boolean }

describe("symbol ranking matches the Python reference", () => {
  const rows = fixture.directory as [string, string][];
  const ingested = new Set(fixture.ingested as string[]);
  for (const testCase of fixture.cases as Case[]) {
    it(`ranks "${testCase.query}" like fa/symbols.py`, () => {
      const matches = rankSymbols(testCase.query, rows, ingested);
      expect(matches.map((match) => match.ticker)).toEqual(testCase.tickers);
      expect(matches.map((match) => match.score)).toEqual(testCase.scores);
      expect(topIsConfident(matches)).toBe(testCase.confident);
    });
  }
});
