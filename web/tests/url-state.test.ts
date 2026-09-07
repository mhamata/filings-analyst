// URL state is allowlisted both ways: only a well-formed ticker, a known
// range and a known metric are read from the link, everything else is
// dropped without an echo, and only those three keys are ever written back.
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { applyUrlState, bindUrlState, parseUrlState, serializeUrlState, writeUrlState } from "../src/lib/urlState";
import { useAppStore } from "../src/state/store";

const setSearch = (search: string) => window.history.replaceState(null, "", `/${search}`);

beforeEach(() => {
  useAppStore.setState({ ticker: "AAPL", range: "1M", metric: "revenue" });
  setSearch("");
});

afterEach(() => setSearch(""));

describe("parseUrlState", () => {
  it("accepts an allowlisted ticker, range and metric, upper-casing the ticker", () => {
    expect(parseUrlState("?ticker=aapl&range=1Y&metric=eps")).toEqual({ ticker: "AAPL", range: "1Y", metric: "eps" });
  });

  it("accepts dotted and hyphenated share classes", () => {
    expect(parseUrlState("?ticker=brk.b")).toEqual({ ticker: "BRK.B" });
    expect(parseUrlState("?ticker=BF-B")).toEqual({ ticker: "BF-B" });
  });

  it("drops a hostile ticker without echoing any of it", () => {
    const state = parseUrlState("?ticker=<script>alert(1)</script>");
    expect(state).toEqual({});
    expect(JSON.stringify(state)).not.toContain("script");
  });

  it("drops a ticker that is empty, too long or carries other characters", () => {
    expect(parseUrlState("?ticker=")).toEqual({});
    expect(parseUrlState("?ticker=ABCDEFGHIJKLM")).toEqual({});
    expect(parseUrlState("?ticker=AA%20PL")).toEqual({});
    expect(parseUrlState("?ticker=AAPL%2Fx")).toEqual({});
  });

  it("drops an unknown range or metric", () => {
    expect(parseUrlState("?range=2Y&metric=ebitda")).toEqual({});
    expect(parseUrlState("?range=1d&metric=Revenue")).toEqual({});
  });

  it("ignores keys it does not know, a key and a question included", () => {
    expect(parseUrlState("?key=sk-123&question=hello&ticker=MSFT")).toEqual({ ticker: "MSFT" });
  });

  it("takes the last repeated value, as the Streamlit app does", () => {
    expect(parseUrlState("?range=1D&range=5Y")).toEqual({ range: "5Y" });
  });
});

describe("applyUrlState", () => {
  it("applies the accepted values to the store and leaves the rest alone", () => {
    applyUrlState("?ticker=nvda&range=bogus&metric=eps");
    expect(useAppStore.getState()).toMatchObject({ ticker: "NVDA", range: "1M", metric: "eps" });
  });

  it("reads the window's query string by default", () => {
    setSearch("?ticker=hood&range=5D");
    applyUrlState();
    expect(useAppStore.getState()).toMatchObject({ ticker: "HOOD", range: "5D", metric: "revenue" });
  });
});

describe("writing the address bar", () => {
  it("serialises the three keys and nothing else", () => {
    expect(serializeUrlState({ ticker: "BRK.B", range: "YTD", metric: "gross_margin" })).toBe("?ticker=BRK.B&range=YTD&metric=gross_margin");
  });

  it("replaces the query string, dropping a key or a question that was there", () => {
    setSearch("?ticker=AAPL&key=sk-secret&question=what");
    writeUrlState({ ticker: "MSFT", range: "5D", metric: "eps" });
    expect(window.location.search).toBe("?ticker=MSFT&range=5D&metric=eps");
    expect(window.location.href).not.toContain("secret");
  });

  it("keeps the address bar in step with the store until unbound", () => {
    const unbind = bindUrlState();
    expect(window.location.search).toBe("?ticker=AAPL&range=1M&metric=revenue");

    useAppStore.getState().setTicker("hood");
    expect(window.location.search).toBe("?ticker=HOOD&range=1M&metric=revenue");
    useAppStore.getState().setRange("1Y");
    useAppStore.getState().setMetric("eps");
    expect(window.location.search).toBe("?ticker=HOOD&range=1Y&metric=eps");

    // Other state never touches the URL.
    useAppStore.getState().setSettingsOpen(true);
    useAppStore.getState().watch("TSLA");
    expect(window.location.search).toBe("?ticker=HOOD&range=1Y&metric=eps");

    unbind();
    useAppStore.getState().setTicker("MSFT");
    expect(window.location.search).toBe("?ticker=HOOD&range=1Y&metric=eps");
  });
});
