import { describe, expect, it } from "vitest";
import { EconomicSourceAssetError, parseEconomicSourceApiJson } from "../src/features/research/economicSourceAssets";

describe("bounded original-source JSON", () => {
  it("keeps literal Unicode and separate object scopes without changing source values", () => {
    const value = { capture: { name: "原本 🦉", nullValue: null }, view: [{ page: "a" }, { page: "b" }] };
    expect(parseEconomicSourceApiJson(JSON.stringify(value))).toEqual(value);
  });
  it.each([
    '{"capture":1,"capture":1}', '{"capture":1,"\\u0063apture":2}',
    '{"view":{"pages":[],"p\\u0061ges":[]}}', '{"x":[{"a":1,"a":2}]}',
    '{"\\\"":1,"\\u0022":2}',
  ])("rejects duplicate decoded keys in %s", (text) => {
    expect(() => parseEconomicSourceApiJson(text)).toThrow(EconomicSourceAssetError);
  });
  it.each(['{"x":}', '[1,]', '{"x":NaN}', '{"x":"\\uZZZZ"}', '{"x":1} trailing']) (
    "rejects malformed source JSON %s", (text) => expect(() => parseEconomicSourceApiJson(text)).toThrow(EconomicSourceAssetError));
  it("counts UTF-8 bytes rather than just JavaScript string length", () => {
    expect(() => parseEconomicSourceApiJson('"🦉"', 5)).toThrow(/size/);
  });
  it("accepts a response exactly at its UTF-8 byte bound", () => {
    expect(parseEconomicSourceApiJson('"🦉"', 6)).toBe("🦉");
  });
  it("rejects deep containers before parsing the complete value", () => {
    expect(() => parseEconomicSourceApiJson("[".repeat(33) + "0" + "]".repeat(33))).toThrow(/nesting/);
  });
  it("does not mistake punctuation inside a source quote for structural fields", () => {
    const value = { quote: 'The source says: {"x":1,"x":2}, [3,4]', other: "a:b,c" };
    expect(parseEconomicSourceApiJson(JSON.stringify(value))).toEqual(value);
  });
});
