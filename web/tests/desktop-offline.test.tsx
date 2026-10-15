import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { api } from "../src/api/client";
import { OfflineBanner } from "../src/features/desktop/OfflineBanner";
import { getOfflineState, parseOfflineMarker, resetOfflineState } from "../src/features/desktop/offlineState";

function respond(body: unknown, init: ResponseInit = {}) {
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json", ...(init.headers ?? {}) }, ...init });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  resetOfflineState();
});

it("parses the desktop proxy's offline marker and ignores other values", () => {
  expect(parseOfflineMarker("offline; fetched-at=2026-10-15T08:00:00Z")).toBe("2026-10-15T08:00:00Z");
  expect(parseOfflineMarker("offline")).toBeNull();
  expect(parseOfflineMarker("revalidated")).toBeUndefined();
  expect(parseOfflineMarker(null)).toBeUndefined();
});

it("shows the offline banner with the save time while the desktop app serves saved copies", async () => {
  const fetchMock = vi.fn()
    .mockResolvedValueOnce(respond({ ticker: "AAPL" }, { headers: { "X-FA-Desktop-Cache": "offline; fetched-at=2026-10-15T08:00:00Z" } }))
    .mockResolvedValueOnce(respond({ ticker: "AAPL" }));
  vi.stubGlobal("fetch", fetchMock);
  render(<OfflineBanner />);
  expect(screen.queryByRole("status")).toBeNull();

  await act(async () => { await api("/api/companies/AAPL/filings"); });
  const banner = screen.getByRole("status");
  expect(banner.textContent).toMatch(/^Offline\. Showing data saved on this computer at .+\.$/);
  expect(banner.querySelector("time")?.getAttribute("datetime")).toBe("2026-10-15T08:00:00Z");

  await act(async () => { await api("/api/companies/AAPL/filings"); });
  expect(screen.queryByRole("status")).toBeNull();
});

it("keeps the oldest save time when several saved copies are shown", async () => {
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(respond({}, { headers: { "X-FA-Desktop-Cache": "offline; fetched-at=2026-10-15T09:00:00Z" } }))
    .mockResolvedValueOnce(respond({}, { headers: { "X-FA-Desktop-Cache": "offline; fetched-at=2026-10-14T21:00:00Z" } })));
  await api("/api/companies/AAPL/overview");
  await api("/api/companies/AAPL/filings");
  expect(getOfflineState()).toEqual({ offline: true, fetchedAt: "2026-10-14T21:00:00Z" });
});

it("stays online in the browser, where the header never appears", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(respond({ detail: "x" }, { status: 503 })));
  await expect(api("/api/companies/AAPL/filings")).rejects.toThrow();
  expect(getOfflineState().offline).toBe(false);
});
