import { describe, expect, it } from "vitest";
// @ts-expect-error The browser TypeScript project excludes Node typings; only this test uses its independent fixture hasher.
import { createHash } from "node:crypto";
import { EconomicSourceAssetError, importEconomicSourceAssets, parseEconomicSourceApiJson } from "../src/features/research/economicSourceAssets";
import golden from "../src/features/research/__fixtures__/economic-sources/cross-language-golden.json";
import { canonicalEconomicSourceJson, type EconomicSourceAsset } from "../src/features/research/economicSourceModels";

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

describe("offline import input boundaries", () => {
  const original = () => {
    const source = golden.assets[0];
    return { capture: structuredClone(source.capture), view: structuredClone(source.view),
      body: Uint8Array.from(atob(source.body_base64), (character) => character.charCodeAt(0)) } as EconomicSourceAsset;
  };
  it.each(["capture", "view", "body"])("rejects a %s accessor without evaluating it", async (field) => {
    const asset = original(); let reads = 0;
    Object.defineProperty(asset, field, { enumerable: true, get() { reads++; throw new Error("Must not execute"); } });
    await expect(importEconomicSourceAssets([asset])).rejects.toMatchObject({ code: "integrity" });
    expect(reads).toBe(0);
  });
  it("rejects array-entry accessors without evaluating them", async () => {
    const assets = [original()]; let reads = 0;
    Object.defineProperty(assets, "0", { enumerable: true, get() { reads++; throw new Error("Must not execute"); } });
    await expect(importEconomicSourceAssets(assets)).rejects.toMatchObject({ code: "integrity" });
    expect(reads).toBe(0);
  });
  it.each(["extra", "hidden", "symbol"])("rejects %s asset-envelope data without dropping it", async (kind) => {
    const asset = original();
    if (kind === "extra") Object.assign(asset, { unknownSourceMeaning: "retain" });
    if (kind === "hidden") Object.defineProperty(asset, "unknownSourceMeaning", { value: "retain" });
    if (kind === "symbol") Object.assign(asset, { [Symbol("unknownSourceMeaning")]: "retain" });
    await expect(importEconomicSourceAssets([asset])).rejects.toMatchObject({ code: "integrity" });
  });
  it("rejects more than ten thousand input entries before copying their bodies", async () => {
    await expect(importEconomicSourceAssets(Array.from({ length: 10_001 }, original))).rejects.toMatchObject({ code: "storage" });
  });
  it("rejects wrong byte lengths before opening storage or awaiting a digest", async () => {
    const asset = original(); asset.body = asset.body.slice(1);
    await expect(importEconomicSourceAssets([asset])).rejects.toMatchObject({ code: "integrity" });
  });
  it("rejects a valid set over 25 MB without truncating it or opening storage", async () => {
    // Independently hash generated fixture bytes, so this exercises the complete
    // set's size boundary rather than rejecting a malformed individual source.
    const assets = Array.from({ length: 13 }, (_, index) => {
      const asset = original();
      asset.body = new Uint8Array(2_000_000).fill(65 + index);
      asset.capture.byte_length = asset.body.byteLength;
      asset.capture.body_sha256 = createHash("sha256").update(asset.body).digest("hex");
      asset.capture.release_id = `generated-import-budget-${index}`;
      const { capture_id: ignored, ...unsigned } = asset.capture;
      void ignored;
      asset.capture.capture_id = createHash("sha256").update(canonicalEconomicSourceJson(unsigned)).digest("hex");
      return asset;
    });
    await expect(importEconomicSourceAssets(assets)).rejects.toMatchObject({ code: "storage", message: expect.stringContaining("25 MB") });
  });
});
