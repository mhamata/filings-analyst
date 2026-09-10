import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ReportedEarningsEvent, ReportedEarningsOut } from "../src/features/reported-earnings/models";

const query = vi.hoisted(() => vi.fn());
vi.mock("../src/features/reported-earnings/useReportedEarnings", () => ({ useReportedEarnings: query }));
import { ReportedEarningsHistory } from "../src/features/reported-earnings/ReportedEarningsHistory";
import { useDocumentStore } from "../src/features/documents/state";
import { useChatStore } from "../src/state/chat";

const event: ReportedEarningsEvent = {
  id: "reported-ex", ticker: "EX", company: "Example Inc.", title: "Example Reports Second Quarter 2026 Results",
  date: "2026-07-29", date_basis: "release_date", release_date: "2026-07-29", filing_date: "2026-07-30", fiscal_period: "Second Quarter 2026", release_time: null,
  source: { ticker: "EX", company: "Example Inc.", cik: 123, accession: "0000000123-26-000001", form: "8-K", filing_date: "2026-07-30", report_date: "2026-06-30", document_id: 42,
    filename: "ex99.htm", doc_type: "ex99", source_url: "https://www.sec.gov/Archives/edgar/data/123/000000012326000001/ex99.htm" },
  chunk_id: 99, source_excerpt: "CITY — July 29, 2026 — Example today announced financial results.", date_note: "Explicit printed dateline; release time unverified.", can_read: true,
};
const data: ReportedEarningsOut = { tickers: ["EX"], events: [event], source: "SEC · indexed earnings exhibits", is_synthetic: false, availability: "healthy",
  checked_at: "2026-09-07T12:00:00Z", coverage_note: "Latest 4 indexed filings per company; incomplete history.", message: "Printed release dates and SEC filing dates stay separate.", missing_tickers: [], more_available: true };
const ready = (value = data) => ({ data: value, isLoading: false, isError: false, error: null, refetch: vi.fn() });

beforeEach(() => { query.mockReturnValue(ready()); useChatStore.getState().reset(); useDocumentStore.setState({ target: null }); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("displays the actual release date separately from the SEC filing date", () => {
  render(<ReportedEarningsHistory tickers={["EX"]} />);
  const article = screen.getByRole("article", { name: "EX released 2026-07-29" });
  expect(article).toHaveTextContent("Released Jul 29, 2026");
  expect(article).toHaveTextContent("SEC filed Jul 30, 2026 · Release time unverified");
});

it("labels an unknown release date using SEC filed without claiming the announcement date", () => {
  query.mockReturnValue(ready({ ...data, events: [{ ...event, date: event.filing_date, date_basis: "filing_date", release_date: null }] }));
  render(<ReportedEarningsHistory tickers={["EX"]} />);
  expect(screen.getByRole("article", { name: "EX SEC filed 2026-07-30" })).toHaveTextContent("Release date unverified · shown on the SEC filing date");
});

it("opens the exact indexed exhibit and date passage", () => {
  render(<ReportedEarningsHistory tickers={["EX"]} />);
  fireEvent.click(screen.getByRole("button", { name: "Read exact exhibit" }));
  expect(useDocumentStore.getState().target).toEqual({ ticker: "EX", accession: event.source.accession, documentId: 42, chunkId: 99, form: "8-K" });
});

it("scopes a release question to the historical accession instead of the latest release", () => {
  const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue();
  useChatStore.setState({ filingScopeSupported: true });
  render(<ReportedEarningsHistory tickers={["EX"]} />);
  fireEvent.click(screen.getByRole("button", { name: "Ask about this filing" }));
  expect(ask).toHaveBeenCalledWith(expect.any(String), { ticker: "EX", filingScope: { ticker: "EX", accessions: [event.source.accession] } });
});

it("disables historical questions if exact filing scope is unsupported", () => {
  useChatStore.setState({ filingScopeSupported: false });
  render(<ReportedEarningsHistory tickers={["EX"]} />);
  expect(screen.getByRole("button", { name: "Ask about this filing" })).toBeDisabled();
});

it("shows supporting date text only when its details are opened", () => {
  render(<ReportedEarningsHistory tickers={["EX"]} />);
  expect(screen.getByText(event.source_excerpt)).not.toBeVisible();
  fireEvent.click(screen.getByText("Source text and date basis"));
  expect(screen.getByText(event.source_excerpt)).toBeVisible();
});

it("filters the bounded history by its labelled calendar date month", () => {
  query.mockReturnValue(ready({ ...data, events: [event, { ...event, id: "earlier", date: "2026-04-29", release_date: "2026-04-29" }] }));
  render(<ReportedEarningsHistory tickers={["EX"]} />);
  fireEvent.change(screen.getByRole("combobox", { name: "Month" }), { target: { value: "2026-04" } });
  expect(screen.getAllByRole("article")).toHaveLength(1);
  expect(screen.getByRole("article")).toHaveAttribute("aria-label", "EX released 2026-04-29");
});

it("hides stale company history while the requested company scope changes", () => {
  render(<ReportedEarningsHistory tickers={["MSFT"]} />);
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
});

it("hides old events after a failed source refresh and offers retry", () => {
  query.mockReturnValue({ ...ready(), isError: true, error: new Error("Index unavailable") });
  render(<ReportedEarningsHistory tickers={["EX"]} />);
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Retry reported earnings" })).toBeVisible();
});

it("offers retry for an unavailable source returned in a successful HTTP response", () => {
  const response = ready({ ...data, availability: "unavailable", events: [], message: "Indexed earnings releases could not be read." });
  query.mockReturnValue(response);
  render(<ReportedEarningsHistory tickers={["EX"]} />);
  expect(screen.getByRole("alert")).toHaveTextContent("could not be read");
  expect(screen.queryByText(/No qualifying indexed earnings exhibits/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Retry reported earnings" }));
  expect(response.refetch).toHaveBeenCalledOnce();
});

it("discloses that questions cover the filing while the reader targets the exhibit", () => {
  query.mockReturnValue(ready({ ...data, events: [event, { ...event, id: "earlier", date: "2026-04-29", release_date: "2026-04-29" }] }));
  render(<ReportedEarningsHistory tickers={["EX"]} />);
  const scope = "Questions use indexed passages in the full selected filing, including its indexed exhibits.";
  expect(screen.getAllByText(scope)).toHaveLength(1);
  expect(screen.getByText(scope)).toBeVisible();
  const actions = screen.getAllByRole("group", { name: "EX exhibit actions" });
  expect(actions).toHaveLength(2);
  for (const action of actions) expect(action).toHaveAccessibleDescription(scope);
});

it("keeps the source count separate from unavailable company coverage", () => {
  query.mockReturnValue(ready({ ...data, tickers: ["EX", "MISSING"], missing_tickers: ["MISSING"] }));
  render(<ReportedEarningsHistory tickers={["EX", "MISSING"]} />);
  expect(screen.getByText(/No qualifying source found/)).toHaveTextContent("MISSING");
  expect(screen.getByRole("article")).toBeVisible();
});

it("does not expose an unsafe original source URL", () => {
  query.mockReturnValue(ready({ ...data, events: [{ ...event, source: { ...event.source, source_url: "javascript:alert(1)" } }] }));
  render(<ReportedEarningsHistory tickers={["EX"]} />);
  expect(within(screen.getByRole("article")).queryByRole("link")).not.toBeInTheDocument();
});
