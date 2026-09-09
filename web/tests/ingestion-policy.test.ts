import { afterEach, describe, expect, it, vi } from "vitest";
import { ingestStream, toIngestEvent } from "../src/api/answers";
import { reviewedIngestionPolicy } from "../src/features/console/ingestionPolicy";
import { ingestReadQuery } from "../src/features/console/useIngest";

const policy = { policy_id: "a".repeat(64), lookback_years: 5, since_date: "2021-09-08",
  supported_forms: ["10-K", "10-K/A", "10-Q", "10-Q/A", "8-K"], earnings_8k_only: true, requires_user_key: true,
  embedding_model: "text-embedding-3-small", max_input_tokens: 50_000_000, max_usd: "1.00", input_usd_per_million: "0.02",
  filing_limit: null, scope: "embedding_input_only", sdk_retries: 0 };
afterEach(() => vi.unstubAllGlobals());

describe("paid ingestion policy admission", () => {
  it("copies reviewed terms before later caller edits", () => {
    const input = structuredClone(policy); const parsed = reviewedIngestionPolicy(input);
    input.supported_forms[0] = "8-K/A"; input.max_usd = "9.00";
    expect(parsed).toEqual(policy);
  });
  it.each([
    { policy_id: "a".repeat(64) + "\n" }, { max_usd: "1.01" }, { max_usd: "1\n" }, { max_usd: "NaN" },
    { max_input_tokens: true }, { max_input_tokens: 50_000_001 }, { input_usd_per_million: "0" },
    { since_date: "2021-02-30" }, { lookback_years: 6 }, { requires_user_key: false }, { earnings_8k_only: false },
    { sdk_retries: 1 }, { filing_limit: 0 }, { scope: "all_account_spend" },
    { supported_forms: ["10-K", "10-K/A", "10-Q", "10-Q/A", "8-K/A"] },
  ])("withholds an unreviewable policy %j", (change) => expect(reviewedIngestionPolicy({ ...policy, ...change })).toBeNull());
  it("sends only the reviewed policy in the body, only the visitor key in its header, and never reconnects", async () => {
    const fetch = vi.fn().mockResolvedValue(new Response('event: status\ndata: {"label":"Checking filings","detail":"First source"}\n\n',
      { status: 200, headers: { "Content-Type": "text/event-stream" } }));
    vi.stubGlobal("fetch", fetch); const events = [];
    for await (const event of ingestStream("BRK.B", { policyId: policy.policy_id, apiKey: "sk-fixture-only" })) events.push(event);
    expect(fetch).toHaveBeenCalledTimes(1); const [url, init] = fetch.mock.calls[0];
    expect(url).toBe("/api/companies/BRK.B/ingest"); expect(JSON.parse(init.body)).toEqual({ policy_id: policy.policy_id });
    expect(init.headers["X-OpenAI-Key"]).toBe("sk-fixture-only"); expect(init.headers["X-Requested-With"]).toBe("filings-analyst");
    expect(events).toHaveLength(1);
  });
  it("preserves a rejected policy's HTTP error instead of retrying it", async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { code: "ingestion_policy_changed", message: "Refresh this review." } }), { status: 409 }));
    vi.stubGlobal("fetch", fetch); const events = [];
    for await (const event of ingestStream("AAPL", { policyId: policy.policy_id, apiKey: "sk-fixture-only" })) events.push(event);
    expect(events).toEqual([{ event: "error", data: { route: "service_error", error_code: "ingestion_policy_changed", message: "Refresh this review.", status: 409 } }]);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
  it("rejects a malformed known status without accepting it as financial progress", () => {
    expect(() => toIngestEvent({ event: "status", data: { label: 3, detail: "bad" } })).toThrow();
  });
  it("refreshes the supported read paths without selecting paid answers or unrelated issuers", () => {
    expect([
      ingestReadQuery(["workspace", "/api/companies/AAPL/disclosures"], "AAPL"),
      ingestReadQuery(["workspace", "/api/documents/AAPL/latest?limit=100"], "AAPL"),
      ingestReadQuery(["workspace", "/api/search?q=margin"], "AAPL"),
      ingestReadQuery(["workspace", "/api/companies/MSFT/changes"], "AAPL"),
      ingestReadQuery(["answer", "/api/answers"], "AAPL"),
      ingestReadQuery(["workspace", "/api/answers"], "AAPL"),
    ]).toEqual([true, true, true, false, false, false]);
  });
});
