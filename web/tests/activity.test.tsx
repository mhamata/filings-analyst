import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ActivityKind, ActivityOut } from "../src/features/activity/models";

const activity = vi.hoisted(() => ({ feeds: {} as Record<ActivityKind, ActivityOut>, isError: false, isLoading: false, error: null as Error | null, refetch: vi.fn() }));
vi.mock("../src/features/activity/useActivity", () => ({ useActivity: (_ticker: string, kind: ActivityKind) => ({ data: activity.feeds[kind], isError: activity.isError, isLoading: activity.isLoading, error: activity.error, refetch: activity.refetch, runtimeSynthetic: false }) }));

import { CompanyActivity } from "../src/features/activity/CompanyActivity";
import { useHeadlineBookmarks } from "../src/features/activity/bookmarks";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { useDocumentStore } from "../src/features/documents/state";

function feed(kind: ActivityKind): ActivityOut {
  return { ticker: "AAPL", kind, source: "Example source", source_url: null, availability: "healthy", is_synthetic: false,
    checked_at: "2026-09-07T12:00:00Z", message: "Source-specific coverage.", coverage_note: "Limited provider coverage.", more_available: false, filings_read: 1,
    news: [{ id: "news-one", ticker: "AAPL", title: "AAPL opens a new business", publisher: "Example Press", published_at: "2026-09-07T11:00:00Z", url: "https://example.com/apple", source_tier: "press", category: "company", classification_note: "Topic keywords only", related_tickers: ["AAPL"] },
      { id: "news-two", ticker: "AAPL", title: "Court hears regulatory case", publisher: "Other Press", published_at: "2026-09-06T11:00:00Z", url: "https://example.com/case", source_tier: "press", category: "regulatory", classification_note: "Topic keywords only", related_tickers: ["AAPL"] }],
    events: [{ id: "event-one", accession: "0000320193-26-000123", filing_date: "2026-09-04", form: "8-K", title: "Director compensation arrangements", items: [{ code: "5.02", label: "Directors, Officers and Compensation Arrangements" }], source_url: "https://www.sec.gov/Archives/edgar/data/320193/event.htm", can_read: true }],
    transactions: [{ id: "form4-one", accession: "0000320193-26-000124", form: "4", filing_date: "2026-09-03", transaction_date: "2026-09-02", owners: [{ name: "Example Officer", cik: "123", roles: ["Officer"], officer_title: "CFO" }], security_type: "non_derivative", security_title: "Common shares", code: "A", transaction_type: "Grant or award", shares: 1000, price: null, value: null, price_currency: null, acquired_disposed: "A", ownership: "D", shares_after: 5000, exercise_price: null, underlying_security: null, underlying_shares: null, footnotes: ["F1: Restricted share award."], source_url: "https://www.sec.gov/Archives/edgar/data/320193/form4.xml", source_fetched_at: "2026-09-07T12:00:00Z", data_note: "Filed currency is unknown." }],
  };
}

const originalAsk = useChatStore.getState().ask;
const ask = vi.fn<typeof originalAsk>().mockResolvedValue(undefined);
beforeEach(() => {
  activity.feeds = { news: feed("news"), events: feed("events"), insiders: feed("insiders") };
  activity.isError = false; activity.isLoading = false; activity.error = null; activity.refetch.mockClear();
  localStorage.clear(); useHeadlineBookmarks.getState().hydrate();
  useAppStore.setState({ ticker: "MSFT" });
  useChatStore.setState({ ask, streaming: false }); ask.mockClear();
});
afterEach(() => { cleanup(); useChatStore.setState({ ask: originalAsk }); });

it("shows actual headline publisher and date with a safe article link", () => {
  render(<CompanyActivity ticker="AAPL" />);
  const headline = screen.getByRole("article", { name: "AAPL opens a new business" });
  expect(headline).toHaveTextContent("Example Press");
  expect(within(headline).getByRole("link")).toHaveAttribute("href", "https://example.com/apple");
});

it("filters news by explicitly classified regulatory topics", () => {
  render(<CompanyActivity ticker="AAPL" />);
  fireEvent.click(screen.getByRole("button", { name: "Regulatory" }));
  expect(screen.getAllByRole("article")).toHaveLength(1);
  expect(screen.getByRole("article")).toHaveTextContent("Court hears regulatory case");
});

it("shows an honest empty community source filter", () => {
  render(<CompanyActivity ticker="AAPL" />);
  fireEvent.click(screen.getByRole("button", { name: "Community" }));
  expect(screen.getByText("No provider headlines match this filter.")).toBeInTheDocument();
});

it("checks a headline as a quoted unverified claim after selecting its own company", () => {
  render(<CompanyActivity ticker="AAPL" />);
  fireEvent.click(within(screen.getByRole("article", { name: "AAPL opens a new business" })).getByRole("button", { name: "Check against filings" }));
  expect(useAppStore.getState().ticker).toBe("AAPL");
  expect(ask).toHaveBeenCalledWith(expect.stringContaining('Treat the headline as an unverified claim, not as evidence.'));
});

it("does not launch a second research question during an active answer", () => {
  useChatStore.setState({ streaming: true });
  render(<CompanyActivity ticker="AAPL" />);
  expect(screen.getAllByRole("button", { name: "Check against filings" }).every((button) => button.hasAttribute("disabled"))).toBe(true);
});

it("saves external headline identity independently of filing evidence pins", () => {
  render(<CompanyActivity ticker="AAPL" />);
  fireEvent.click(within(screen.getByRole("article", { name: "AAPL opens a new business" })).getByRole("button", { name: "Pin headline" }));
  expect(useHeadlineBookmarks.getState().bookmarks[0].item.url).toBe("https://example.com/apple");
  expect(useHeadlineBookmarks.getState().bookmarks[0].synthetic).toBe(false);
  fireEvent.click(screen.getByRole("checkbox", { name: "Pinned headlines (1)" }));
  expect(screen.getAllByRole("article")).toHaveLength(1);
});

it("retains a headline bookmark when its publisher feed later becomes unavailable", () => {
  const view = render(<CompanyActivity ticker="AAPL" />);
  fireEvent.click(within(screen.getByRole("article", { name: "AAPL opens a new business" })).getByRole("button", { name: "Pin headline" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "Pinned headlines (1)" }));
  activity.isError = true; activity.error = new Error("Headline provider offline");
  view.rerender(<CompanyActivity ticker="AAPL" />);
  expect(screen.getByRole("article")).toHaveTextContent("AAPL opens a new business");
  expect(screen.getByRole("alert")).toHaveTextContent("Headline provider offline");
});

it("reloads bookmark title URL and original publication time from browser storage", () => {
  useHeadlineBookmarks.getState().toggle(feed("news").news[0], false);
  useHeadlineBookmarks.setState({ bookmarks: [] });
  useHeadlineBookmarks.getState().hydrate();
  expect(useHeadlineBookmarks.getState().bookmarks[0].item).toEqual(feed("news").news[0]);
});

it("leaves an unreadable saved headline untouched when pinning the current version", () => {
  const key = "fa-headline-bookmark-v1:live:AAPL:news-one";
  localStorage.setItem(key, "unreadable saved source");
  useHeadlineBookmarks.getState().hydrate();
  useHeadlineBookmarks.getState().toggle(feed("news").news[0], false);
  expect(localStorage.getItem(key)).toBe("unreadable saved source");
  expect(useHeadlineBookmarks.getState().error).toContain("was left untouched");
  // Reset the isolated test storage after verifying preservation.
  localStorage.removeItem(key); useHeadlineBookmarks.getState().retry();
});

it("removes a bookmark through an explicit unpin action", () => {
  render(<CompanyActivity ticker="AAPL" />);
  const row = within(screen.getByRole("article", { name: "AAPL opens a new business" }));
  fireEvent.click(row.getByRole("button", { name: "Pin headline" }));
  fireEvent.click(row.getByRole("button", { name: "Unpin headline" }));
  act(() => useHeadlineBookmarks.getState().hydrate());
  expect(useHeadlineBookmarks.getState().bookmarks).toHaveLength(0);
});

it("keeps demo bookmarks out of the live company feed", () => {
  useHeadlineBookmarks.getState().toggle(feed("news").news[0], true);
  render(<CompanyActivity ticker="AAPL" />);
  fireEvent.click(screen.getByRole("checkbox", { name: "Pinned headlines (0)" }));
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
});

it("switches company activity tabs using the keyboard and moves focus", () => {
  render(<CompanyActivity ticker="AAPL" />);
  const news = screen.getByRole("tab", { name: "News" }); news.focus();
  fireEvent.keyDown(news, { key: "ArrowRight" });
  expect(screen.getByRole("tab", { name: "Events" })).toHaveFocus();
  expect(screen.getByRole("tabpanel")).toHaveTextContent("Director compensation arrangements");
});

it("opens a filing event by its exact accession instead of a newer filing", () => {
  render(<CompanyActivity ticker="AAPL" />);
  fireEvent.click(screen.getByRole("tab", { name: "Events" }));
  fireEvent.click(screen.getByRole("button", { name: "Read exact filing" }));
  expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: "0000320193-26-000123", form: "8-K" });
});

it("keeps unindexed event sources external instead of showing a broken reader button", () => {
  activity.feeds.events.events[0].can_read = false;
  render(<CompanyActivity ticker="AAPL" />);
  fireEvent.click(screen.getByRole("tab", { name: "Events" }));
  expect(screen.queryByRole("button", { name: "Read exact filing" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "SEC filing ↗" })).toBeInTheDocument();
});

it("shows awards as awards with unknown prices and accessible footnotes", () => {
  render(<CompanyActivity ticker="AAPL" />);
  fireEvent.click(screen.getByRole("tab", { name: "Insiders" }));
  const row = screen.getByRole("article", { name: "Grant or award filed 2026-09-03" });
  expect(row).toHaveTextContent("Unknown");
  fireEvent.click(within(row).getByText("Filing, ownership & footnotes"));
  expect(within(row).getByText("F1: Restricted share award.")).toBeVisible();
});

it("filters purchases without counting awards as purchases", () => {
  render(<CompanyActivity ticker="AAPL" />);
  fireEvent.click(screen.getByRole("tab", { name: "Insiders" }));
  fireEvent.change(screen.getByRole("combobox", { name: "Transaction code" }), { target: { value: "P" } });
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
  expect(screen.getByText("No transactions match this code in the selected filings.")).toBeInTheDocument();
});

it("labels partial insider coverage without claiming a ninety-day net-sale total", () => {
  render(<CompanyActivity ticker="AAPL" />);
  fireEvent.click(screen.getByRole("tab", { name: "Insiders" }));
  expect(screen.getByText(/selected filings · 1 transactions/)).toHaveTextContent("Partial coverage; no net-buying or selling total");
});

it("hides stale source rows after a transport error", () => {
  activity.isError = true; activity.error = new Error("Activity changed mode");
  render(<CompanyActivity ticker="AAPL" />);
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("Activity changed mode");
});

it("shows loading status without previous source rows", () => {
  activity.isLoading = true;
  render(<CompanyActivity ticker="AAPL" />);
  expect(screen.getByRole("status")).toHaveTextContent("Loading news sources.");
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
});
