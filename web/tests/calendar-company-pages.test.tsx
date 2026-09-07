import { StrictMode, type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { CalendarOut, EarningsEvent } from "../src/features/calendar/models";
import type { ReportedEarningsOut } from "../src/features/reported-earnings/models";

const request = vi.hoisted(() => vi.fn());
const runtime = vi.hoisted(() => ({ value: { data: { mode: "live", is_synthetic: false, availability: "healthy" },
  isLoading: false, isError: false, error: null, refetch: vi.fn() } }));
vi.mock("../src/api/client", async (original) => ({ ...await original<object>(), api: request }));
vi.mock("../src/api/queries", () => ({ useRuntime: () => runtime.value }));
vi.mock("../src/features/economic-mentions/EconomicFilingMentions", () => ({ EconomicFilingMentions: () => null }));
import { CalendarTab } from "../src/features/calendar/CalendarTab";
import { CalendarPreview } from "../src/features/calendar/CalendarPreview";
import { CalendarCompanyPager } from "../src/features/calendar/CalendarCompanyPager";
import { useCalendar } from "../src/features/calendar/useCalendar";
import { calendarCompanyPage, calendarCompanyPool, companyPageKey } from "../src/features/calendar/trackedCompanies";
import { DEFAULT_CALENDAR_VIEW, useCalendarView } from "../src/features/calendar/viewState";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { useDocumentStore } from "../src/features/documents/state";

const symbols = Array.from({ length: 45 }, (_, index) => `CO${String(index + 1).padStart(2, "0")}`);
const originalScrollIntoView = Element.prototype.scrollIntoView;
let client: QueryClient;
// Synthetic in-memory documents exercise live response boundaries without
// making any provider, database or answer request.
function event(ticker: string): EarningsEvent {
  return { id: `event-${ticker}`, ticker, company: `${ticker} fixture company`, date: "2026-09-10", time: "After close",
    status: "expected", fiscal_period: "Q3 2026", context_period: null, revenue_b: null, revenue_yoy: null, eps: null,
    growth_streak: null, new_risks: null, expected_filings: null, source_url: null };
}
function schedule(tickers: string[], synthetic = runtime.value.data.is_synthetic): CalendarOut {
  return { earnings: tickers.map(event), economic: [], source: "Isolated source contract", availability: "healthy",
    is_synthetic: synthetic, message: "Fixtures only", as_of: "2026-09-07", timezone: "America/New_York" };
}
function reported(tickers: string[]): ReportedEarningsOut {
  return { tickers, events: tickers.map((ticker, index) => ({ id: `reported-${ticker}`, ticker, company: `${ticker} fixture company`,
    title: `Reported fixture for ${ticker}`, date: "2026-08-12", date_basis: "release_date", release_date: "2026-08-12",
    filing_date: "2026-08-13", fiscal_period: "Q2 2026", release_time: null, chunk_id: 2045 + index,
    source: { ticker, company: `${ticker} fixture company`, cik: 45 + index, accession: `0000000045-26-0000${index + 10}`,
      form: "8-K", filing_date: "2026-08-13", report_date: "2026-08-12", document_id: 1045 + index,
      filename: "ex99-1.htm", doc_type: "EX-99.1", source_url: null }, source_excerpt: `Literal ${ticker} result`,
    date_note: "Printed fixture release date", can_read: true })), source: "Isolated indexed source contract",
    is_synthetic: runtime.value.data.is_synthetic, availability: "healthy", checked_at: "2026-09-07T12:00:00Z",
    coverage_note: "Test fixture", message: "Test fixture", missing_tickers: [], more_available: false };
}
function answer(path: string): CalendarOut | ReportedEarningsOut {
  const url = new URL(path, "http://fixture.test");
  const tickers = url.searchParams.get("tickers")?.split(",") ?? [];
  if (url.pathname === "/api/calendar/earnings/reported") return reported(tickers);
  if (url.pathname !== "/api/calendar") throw new Error(`Unexpected source request ${path}`);
  if (!tickers.length && url.searchParams.get("include_earnings") !== "false") throw new Error("Unscoped earnings request");
  return schedule(tickers);
}
const calendarCalls = () => request.mock.calls.filter(([path]) => new URL(path, "http://fixture.test").pathname === "/api/calendar");
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
const renderCalendar = () => render(<CalendarTab />, { wrapper });

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
  runtime.value.data = { mode: "live", is_synthetic: false, availability: "healthy" };
  useAppStore.setState({ watchlist: symbols, ticker: "AAPL", workTab: "calendar" });
  useCalendarView.setState({ ...DEFAULT_CALENDAR_VIEW, companyAnchors: {} });
  useDocumentStore.setState({ target: null }); useChatStore.getState().reset();
  request.mockReset(); request.mockImplementation(async (path: string) => answer(path));
});
afterEach(() => { cleanup(); client.clear(); Element.prototype.scrollIntoView = originalScrollIntoView; });

it("keeps all eligible companies but limits each selected page to twenty", () => {
  const pages = [undefined, "CO21", "CO41"].map((anchor) => calendarCompanyPage(symbols, "watchlist", "live:false", anchor));
  expect(pages.map((page) => page.symbols.length)).toEqual([20, 20, 5]);
  expect(pages.flatMap((page) => page.symbols)).toEqual(symbols);
  expect(calendarCompanyPool([...symbols, "AAPL", "AAPL"], "all")).toEqual([...symbols, "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "TSLA", "NFLX", "HOOD", "MU", "F"]);
});

it("waits for the workspace mode before accepting a page choice that would be lost on resolution", () => {
  render(<CalendarCompanyPager page={calendarCompanyPage(symbols, "watchlist", "pending")} />);
  expect(screen.getByRole("combobox", { name: "Earnings company page" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Next companies" })).toBeDisabled();
  expect(request).not.toHaveBeenCalled();
});

it("loads only requested company pages and reaches the forty-fifth company without changing the watchlist", async () => {
  renderCalendar();
  await screen.findByRole("article", { name: "CO01 earnings on Sep 10, 2026" });
  expect(calendarCalls()).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Next companies" }));
  await screen.findByRole("article", { name: "CO21 earnings on Sep 10, 2026" });
  fireEvent.click(screen.getByRole("button", { name: "Next companies" }));
  await screen.findByRole("article", { name: "CO45 earnings on Sep 10, 2026" });
  expect(screen.getByText(/Companies 41–45 of 45 watched/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Next companies" })).toBeDisabled();
  expect(calendarCalls().map(([path]) => new URL(path, "http://fixture.test").searchParams.get("tickers")?.split(",").length)).toEqual([20, 20, 5]);
  expect(useAppStore.getState().watchlist).toEqual(symbols);
  expect(request.mock.calls.every(([path]) => !path.includes("/answers"))).toBe(true);
});

it("shares the last page with reported history and opens its exact filing without switching the active company", async () => {
  const view = renderCalendar();
  fireEvent.change(screen.getByRole("combobox", { name: "Earnings company page" }), { target: { value: "2" } });
  await screen.findByRole("article", { name: "CO45 earnings on Sep 10, 2026" });
  fireEvent.change(screen.getByRole("combobox", { name: "Earnings period" }), { target: { value: "reported" } });
  const row = await screen.findByRole("article", { name: "CO45 released 2026-08-12" });
  fireEvent.click(within(row).getByRole("button", { name: "Read exact exhibit" }));
  expect(useDocumentStore.getState().target).toEqual({ ticker: "CO45", accession: "0000000045-26-000014", documentId: 1049, chunkId: 2049, form: "8-K" });
  expect(useAppStore.getState().ticker).toBe("AAPL");
  view.unmount(); renderCalendar();
  expect(screen.getByRole("combobox", { name: "Earnings company page" })).toHaveValue("2");
  fireEvent.change(screen.getByRole("combobox", { name: "Earnings period" }), { target: { value: "upcoming" } });
  await screen.findByRole("article", { name: "CO45 earnings on Sep 10, 2026" });
  expect(useChatStore.getState().questionsAsked).toBe(0);
});

it("retains a surviving page anchor and discards a removed anchor before a later re-addition", async () => {
  renderCalendar();
  fireEvent.change(screen.getByRole("combobox", { name: "Earnings company page" }), { target: { value: "2" } });
  await screen.findByRole("article", { name: "CO45 earnings on Sep 10, 2026" });
  act(() => useAppStore.setState({ watchlist: ["EXTRA", ...symbols] }));
  await screen.findByRole("article", { name: "CO41 earnings on Sep 10, 2026" });
  expect(screen.getByRole("combobox", { name: "Earnings company page" })).toHaveValue("2");
  act(() => useAppStore.setState({ watchlist: symbols.filter((ticker) => ticker !== "CO41") }));
  await screen.findByRole("article", { name: "CO01 earnings on Sep 10, 2026" });
  act(() => useAppStore.setState({ watchlist: symbols }));
  expect(screen.getByRole("combobox", { name: "Earnings company page" })).toHaveValue("0");
  expect(useCalendarView.getState().companyAnchors[companyPageKey("live:false", "watchlist")]).toBeUndefined();
});

it("discards removed inactive group and runtime anchors while retaining eligible choices", async () => {
  renderCalendar();
  fireEvent.change(screen.getByRole("combobox", { name: "Earnings company page" }), { target: { value: "2" } });
  await screen.findByRole("article", { name: "CO45 earnings on Sep 10, 2026" });
  fireEvent.click(screen.getByRole("button", { name: "Tracked companies" }));
  await screen.findByRole("article", { name: "CO01 earnings on Sep 10, 2026" });
  act(() => useCalendarView.setState({ companyAnchors: { ...useCalendarView.getState().companyAnchors,
    [companyPageKey("demo:true", "watchlist")]: "CO41", [companyPageKey("demo:true", "all")]: "AAPL",
    [companyPageKey("live:false", "all")]: "CO01" } }));
  act(() => useAppStore.setState({ watchlist: symbols.filter((ticker) => ticker !== "CO41") }));
  expect(useCalendarView.getState().companyAnchors).toEqual({
    [companyPageKey("demo:true", "all")]: "AAPL", [companyPageKey("live:false", "all")]: "CO01",
  });
  act(() => useAppStore.setState({ watchlist: symbols }));
  fireEvent.click(screen.getByRole("button", { name: "Watchlist" }));
  expect(screen.getByRole("combobox", { name: "Earnings company page" })).toHaveValue("0");
  await screen.findByRole("article", { name: "CO01 earnings on Sep 10, 2026" });
  expect(screen.queryByRole("article", { name: "CO45 earnings on Sep 10, 2026" })).not.toBeInTheDocument();
});

it("keeps independent tracked and watchlist pages and aligns preview jumps for tracked-only companies", async () => {
  useAppStore.setState({ watchlist: symbols.slice(0, 40) });
  render(<><CalendarTab /><CalendarPreview /></>, { wrapper });
  fireEvent.click(screen.getByRole("button", { name: "Tracked companies" }));
  fireEvent.change(screen.getByRole("combobox", { name: "Earnings company page" }), { target: { value: "2" } });
  const preview = screen.getByRole("region", { name: "Upcoming calendar preview" });
  fireEvent.click(await within(preview).findByRole("button", { name: /AAPL earnings/ }));
  expect(useCalendarView.getState()).toMatchObject({ scope: "all", selectedWeek: "2026-09-07" });
  expect(screen.getByRole("article", { name: "AAPL earnings on Sep 10, 2026" })).toBeVisible();
  expect(document.activeElement).toHaveAttribute("id", "calendar-event-AAPL");
  fireEvent.click(screen.getByRole("button", { name: "Watchlist" }));
  expect(screen.getByRole("combobox", { name: "Earnings company page" })).toHaveValue("0");
  fireEvent.click(screen.getByRole("button", { name: "Tracked companies" }));
  expect(screen.getByRole("combobox", { name: "Earnings company page" })).toHaveValue("2");
});

it("uses an economic-only request for an empty pool and never requests default company earnings", async () => {
  useAppStore.setState({ watchlist: [] }); renderCalendar();
  await waitFor(() => expect(calendarCalls()).toHaveLength(1));
  expect(calendarCalls()[0][0]).toBe("/api/calendar?include_earnings=false");
  expect(screen.getByText(/Your watchlist is empty/)).toBeVisible();
  fireEvent.change(screen.getByRole("combobox", { name: "Earnings period" }), { target: { value: "reported" } });
  expect(screen.getByText("Select companies to inspect their reported earnings.")).toBeVisible();
  expect(request.mock.calls.some(([path]) => path.includes("/reported"))).toBe(false);
});

it("suppresses a late old-page response after selecting another company page", async () => {
  let finish: (data: CalendarOut) => void = () => {};
  request.mockImplementationOnce(() => new Promise<CalendarOut>((resolve) => { finish = resolve; }));
  renderCalendar();
  await waitFor(() => expect(calendarCalls()).toHaveLength(1));
  fireEvent.change(screen.getByRole("combobox", { name: "Earnings company page" }), { target: { value: "2" } });
  await screen.findByRole("article", { name: "CO45 earnings on Sep 10, 2026" });
  await act(async () => finish(schedule(symbols.slice(0, 20))));
  expect(screen.queryByRole("article", { name: "CO01 earnings on Sep 10, 2026" })).not.toBeInTheDocument();
  expect(screen.getByRole("article", { name: "CO45 earnings on Sep 10, 2026" })).toBeVisible();
});

it.each([false, true])("keeps reported exhibits independent of a failed schedule in synthetic mode %s", async (synthetic) => {
  runtime.value.data = { mode: synthetic ? "demo" : "live", is_synthetic: synthetic, availability: "healthy" };
  request.mockImplementation(async (path: string) => {
    if (new URL(path, "http://fixture.test").pathname === "/api/calendar") throw new Error("Schedule temporarily unavailable");
    return answer(path);
  });
  renderCalendar();
  await screen.findByText("Schedule temporarily unavailable");
  fireEvent.change(screen.getByRole("combobox", { name: "Earnings company page" }), { target: { value: "2" } });
  await screen.findByText("Schedule temporarily unavailable");
  fireEvent.change(screen.getByRole("combobox", { name: "Earnings period" }), { target: { value: "reported" } });
  await screen.findByRole("article", { name: "CO45 released 2026-08-12" });
  expect(screen.queryByRole("heading", { name: "Calendar unavailable" })).not.toBeInTheDocument();
  expect(request.mock.calls.filter(([path]) => path.includes("/reported")).map(([path]) => new URL(path, "http://fixture.test").searchParams.get("tickers"))).toEqual([symbols.slice(40).join(",")]);
  expect(useChatStore.getState().questionsAsked).toBe(0);
});

it("separates live and synthetic page preferences and clears an old week when runtime changes", async () => {
  const view = renderCalendar();
  fireEvent.change(screen.getByRole("combobox", { name: "Earnings company page" }), { target: { value: "2" } });
  await screen.findByRole("article", { name: "CO45 earnings on Sep 10, 2026" });
  fireEvent.click(screen.getByRole("button", { name: "Next week" }));
  runtime.value.data = { mode: "demo", is_synthetic: true, availability: "healthy" };
  view.rerender(<CalendarTab />);
  await screen.findByRole("article", { name: "CO01 earnings on Sep 10, 2026" });
  expect(screen.getByRole("combobox", { name: "Earnings company page" })).toHaveValue("0");
  expect(screen.getByRole("heading", { name: "Week of Sep 7, 2026" })).toBeVisible();
  runtime.value.data = { mode: "live", is_synthetic: false, availability: "healthy" }; view.rerender(<CalendarTab />);
  await screen.findByRole("article", { name: "CO45 earnings on Sep 10, 2026" });
});

it("rejects a response containing another company's earnings rather than widening the selected page", async () => {
  request.mockResolvedValueOnce(schedule(["AAPL"])); renderCalendar();
  await screen.findByText("The earnings response does not match the selected companies. Retry this selection.");
  expect(screen.queryByRole("article", { name: /AAPL earnings/ })).not.toBeInTheDocument();
});

it("lets StrictMode cancel and restart a request without reusing an aborted initial promise", async () => {
  request.mockImplementation((path: string, init: RequestInit) => new Promise((resolve, reject) => {
    const timer = setTimeout(() => resolve(answer(path)), 5);
    init.signal?.addEventListener("abort", () => { clearTimeout(timer); reject(new DOMException("Aborted", "AbortError")); }, { once: true });
  }));
  function Probe() { const query = useCalendar(); return <p>{query.isError ? "Failed" : query.data ? `Loaded ${query.data.earnings.length}` : "Pending"}</p>; }
  render(<StrictMode><Probe /></StrictMode>, { wrapper });
  expect(await screen.findByText("Loaded 20")).toBeVisible();
  expect(screen.queryByText("Failed")).not.toBeInTheDocument();
});
