import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createAlertStore } from "../src/features/alerts/store";
import { createAlertRunner } from "../src/features/alerts/monitor";
import { observeAlert } from "../src/features/alerts/sources";
import type { AlertObservation, AlertRule } from "../src/features/alerts/models";

function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return { get length() { return values.size; }, key: (index) => [...values.keys()][index] ?? null,
    getItem: (key) => values.get(key) ?? null, setItem: (key, value) => { values.set(key, value); }, removeItem: (key) => { values.delete(key); }, clear: () => values.clear() };
}
const observedAt = "2026-09-07T15:00:00Z";
const observation = (keys: string[], synthetic = false): AlertObservation => ({ synthetic, note: "Limited source window.", matches: keys.map((key) => ({ key, title: `Filing ${key}`, detail: "Filed evidence", sourceUrl: "https://www.sec.gov/Archives/example.htm", target: { ticker: "AAPL", accession: key } })) });
const setup = () => { const storage = memoryStorage(); const store = createAlertStore(() => storage); store.getState().add(["AAPL"], "filing", "", false); return { storage, store, rule: store.getState().rules[0] }; };

beforeEach(() => { vi.restoreAllMocks(); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("saved alert behavior", () => {
  it("establishes a first baseline without flooding the notice list", () => {
    const { store, rule } = setup(); store.getState().apply(rule, observation(["old"]), observedAt);
    expect([store.getState().rules[0].baseline, store.getState().rules[0].seen, store.getState().rules[0].notices]).toEqual([true, ["old"], []]);
  });
  it("notifies only once when a new exact source appears in repeated or reordered scans", () => {
    const { store, rule } = setup(); store.getState().apply(rule, observation(["old"]), observedAt);
    store.getState().apply(rule, observation(["new", "old", "new"]), observedAt);
    store.getState().apply(rule, observation(["old", "new"]), observedAt);
    expect(store.getState().rules[0].notices.map((notice) => notice.key)).toEqual(["new"]);
  });
  it("retains previously seen identities when a bounded source window omits them", () => {
    const { store, rule } = setup(); store.getState().apply(rule, observation(["old"]), observedAt);
    store.getState().apply(rule, observation([]), observedAt); store.getState().apply(rule, observation(["old"]), observedAt);
    expect(store.getState().rules[0].notices).toHaveLength(0);
  });
  it("keeps the successful baseline and check time after a source failure", () => {
    const { store, rule } = setup(); store.getState().apply(rule, observation(["old"]), observedAt); store.getState().fail(rule, "Source unavailable");
    const current = store.getState().rules[0]; expect([current.seen, current.checkedAt, current.error]).toEqual([["old"], observedAt, "Source unavailable"]);
  });
  it("does not establish a baseline from a failed first check", () => {
    const { store, rule } = setup(); store.getState().fail(rule, "Unavailable");
    expect(store.getState().rules[0].baseline).toBe(false);
  });
  it("keeps synthetic observations out of live baselines", () => {
    const { store, rule } = setup(); store.getState().apply(rule, observation(["fake"], true), observedAt);
    expect(store.getState().rules[0].seen).toEqual([]);
  });
  it("does not resurrect a rule removed while its source read was in flight", () => {
    const { store, rule } = setup(); store.getState().remove(rule.id); store.getState().apply(rule, observation(["old"]), observedAt);
    expect(store.getState().rules).toHaveLength(0);
  });
  it("ignores the old read after a removed rule is recreated with the same settings", () => {
    const { store, rule } = setup(); store.getState().remove(rule.id); store.getState().add(["AAPL"], "filing", "", false); store.getState().apply(rule, observation(["old"]), observedAt);
    expect(store.getState().rules[0].baseline).toBe(false);
  });
  it("ignores results for a paused rule", () => {
    const { store, rule } = setup(); store.getState().toggle(rule.id); store.getState().apply(rule, observation(["old"]), observedAt);
    expect(store.getState().rules[0].seen).toHaveLength(0);
  });
  it("restores notices and read state after reload", () => {
    const { storage, store, rule } = setup(); store.getState().apply(rule, observation([]), observedAt); store.getState().apply(rule, observation(["new"]), observedAt); store.getState().markRead(rule.id, "new");
    expect(createAlertStore(() => storage).getState().rules[0].notices[0].read).toBe(true);
  });
  it("preserves another company's rule when a stale tab saves its own company", () => {
    const storage = memoryStorage(), first = createAlertStore(() => storage), second = createAlertStore(() => storage);
    first.getState().add(["AAPL"], "filing", "", false); second.getState().add(["MSFT"], "filing", "", false);
    expect(createAlertStore(() => storage).getState().rules.map((rule) => rule.ticker)).toEqual(["AAPL", "MSFT"]);
  });
  it("merges an earlier tab's observed identities before applying another scan", () => {
    const { storage, store, rule } = setup(); store.getState().apply(rule, observation([]), observedAt);
    const second = createAlertStore(() => storage); store.getState().apply(rule, observation(["one"]), observedAt); second.getState().apply(rule, observation(["two"]), observedAt);
    expect(createAlertStore(() => storage).getState().rules[0].seen).toEqual(["one", "two"]);
  });
  it("retains unsaved changes after a storage quota failure and saves them on retry", () => {
    const { storage, store, rule } = setup(); const write = vi.spyOn(storage, "setItem").mockImplementation(() => { throw new Error("Quota"); });
    store.getState().toggle(rule.id); store.getState().hydrate(); write.mockRestore(); store.getState().retry();
    expect(createAlertStore(() => storage).getState().rules[0].enabled).toBe(false);
  });
  it("leaves a damaged saved record untouched when retrying a pending change", () => {
    const { storage, store, rule } = setup(); const key = storage.key(0)!; storage.setItem(key, "{broken");
    store.getState().remove(rule.id); store.getState().retry();
    expect([storage.getItem(key), Boolean(store.getState().storageError)]).toEqual(["{broken", true]);
  });
  it("rejects a watchlist batch that would exceed capacity without partially adding it", () => {
    const { store } = setup(); const symbols = ["MSFT", "NVDA", "TSLA", "HOOD", "META", "AMZN", "GOOG", "MU", "HPE", "LULU", "JPM", "V"];
    expect([Boolean(store.getState().add(symbols, "filing", "", false)), store.getState().rules.length]).toEqual([true, 1]);
  });
  it("deduplicates normalized keyword rules while preserving demo and live isolation", () => {
    const { store } = setup(); store.getState().add(["AAPL"], "keyword", " Export   controls ", false); store.getState().add(["AAPL"], "keyword", "export controls", false); store.getState().add(["AAPL"], "keyword", "export controls", true);
    expect(store.getState().rules.filter((rule) => rule.kind === "keyword")).toHaveLength(2);
  });
  it("pauses at the identity limit instead of forgetting sources and duplicating notices", () => {
    const { store, rule } = setup(); store.getState().apply(rule, observation(Array.from({ length: 4000 }, (_, index) => String(index))), observedAt); store.getState().apply(rule, observation(["overflow"]), observedAt);
    expect([store.getState().rules[0].enabled, store.getState().rules[0].seen.length]).toEqual([false, 4000]);
  });
});

describe("alert source checks", () => {
  const respond = (payload: unknown) => vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200 })));
  it("does not treat awards, exercises, or withholding as insider purchases", async () => {
    const { rule } = setup(); const base = { id: "row", accession: "0000320193-26-000001", owners: [{ name: "Example owner" }], shares: 10, footnotes: ["Footnote context"], source_url: "https://www.sec.gov/example.xml" };
    respond({ ticker: "AAPL", kind: "insiders", availability: "healthy", is_synthetic: false, transactions: ["A", "M", "F", "P", "S"].map((code) => ({ ...base, code })), message: "Partial", coverage_note: "Five filings." });
    const result = await observeAlert({ ...rule, kind: "insider_purchase" });
    expect(result.matches.map((match) => match.title)).toEqual(["AAPL insider purchase reported"]);
  });
  it("uses exact keyword passage destinations and discloses a truncated ranked window", async () => {
    const { rule } = setup(); respond({ availability: "healthy", is_synthetic: false, results: [{ filing: { ticker: "AAPL", accession: "exact", document_id: 12, form: "10-K", filing_date: "2026-01-01", source_url: "javascript:bad" }, chunk_id: 25, section_label: "1A", snippet: "Export controls" }], has_more: true, message: "Indexed text." });
    const result = await observeAlert({ ...rule, kind: "keyword", keyword: "export controls" });
    expect([result.matches[0].target, result.matches[0].sourceUrl, result.note.includes("More matches exist")]).toEqual([{ ticker: "AAPL", accession: "exact", documentId: 12, chunkId: 25, item: "1A" }, null, true]);
  });
  it("rejects a keyword source returned for a different company", async () => {
    const { rule } = setup(); respond({ availability: "healthy", is_synthetic: false, results: [{ filing: { ticker: "MSFT" } }] });
    await expect(observeAlert({ ...rule, kind: "keyword", keyword: "export controls" })).rejects.toThrow("another company's source");
  });
  it("rejects an unavailable feed instead of treating it as an empty successful scan", async () => {
    const { rule } = setup(); respond({ availability: "unavailable", is_synthetic: false, filings: [], message: "SEC unavailable" });
    await expect(observeAlert(rule)).rejects.toThrow("SEC unavailable");
  });
  it("rejects synthetic feed data for a live rule", async () => {
    const { rule } = setup(); respond({ availability: "healthy", is_synthetic: true, filings: [], message: "Demo" });
    await expect(observeAlert(rule)).rejects.toThrow("source mode changed");
  });
  it("keeps Form 4 amendment and transaction-direction qualifications in the saved notice", async () => {
    const { rule } = setup(); respond({ ticker: "AAPL", kind: "insiders", availability: "healthy", is_synthetic: false, coverage_note: "Partial", message: "Filed data", transactions: [{ id: "amended", accession: "exact", form: "4/A", code: "S", security_type: "derivative", owners: [{ name: "Officer" }], shares: 100, data_note: "Amendment; code and acquired/disposed indicators disagree.", footnotes: ["See original filing"], source_url: "https://www.sec.gov/amendment.xml" }] });
    const result = await observeAlert({ ...rule, kind: "insider_sale" });
    expect(result.matches[0].detail).toContain("Form 4/A; derivative security.");
    expect(result.matches[0].detail).toContain("code and acquired/disposed indicators disagree");
  });
  it("states the filing feed's actual window and refresh delay", async () => {
    const { rule } = setup(); respond({ availability: "healthy", is_synthetic: false, filings: [], source: "SEC EDGAR", message: "" });
    const result = await observeAlert(rule);
    expect(result.note).toContain("six recent 10-K, 10-Q, 8-K, 10-K/A, 10-Q/A, DEF 14A, 20-F or 6-K filings");
    expect(result.note).toContain("cached for 30 minutes");
  });
});

describe("bounded alert runner", () => {
  it("continues checking other rules when one source fails", async () => {
    const { store } = setup(); store.getState().add(["MSFT"], "filing", "", false);
    const read = vi.fn(async (rule: AlertRule) => { if (rule.ticker === "AAPL") throw new Error("Offline"); return observation([]); });
    await createAlertRunner(store, read)(false);
    expect(store.getState().rules.map((rule) => [rule.ticker, rule.baseline])).toEqual([["AAPL", false], ["MSFT", true]]);
  });
  it("discards a completed source read after the app mode has changed", async () => {
    const { store } = setup(); let current = true;
    await createAlertRunner(store, async () => { current = false; return observation(["old"]); })(false, () => current);
    expect(store.getState().rules[0].baseline).toBe(false);
  });
  it("checks no more than three sources concurrently", async () => {
    const { store } = setup(); store.getState().add(["MSFT", "NVDA", "TSLA", "META", "AMZN"], "filing", "", false); let active = 0, maximum = 0;
    await createAlertRunner(store, async () => { active++; maximum = Math.max(maximum, active); await Promise.resolve(); active--; return observation([]); })(false);
    expect(maximum).toBe(3);
  });
});
