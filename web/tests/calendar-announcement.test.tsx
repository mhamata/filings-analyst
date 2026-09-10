import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { AnnouncementDetails } from "../src/features/calendar/AnnouncementDetails";
import { useDocumentStore } from "../src/features/documents/state";
import type { EarningsEvent } from "../src/features/calendar/models";

const source = { ticker: "TSLA", company: "Tesla, Inc.", cik: 1318605, accession: "0001628280-26-046717", form: "8-K", filing_date: "2026-07-02", report_date: "2026-07-02", document_id: 10, filename: "ex99.htm", doc_type: "exhibit", source_url: "https://www.sec.gov/Archives/edgar/data/1318605/000162828026046717/ex99.htm" };
const event: EarningsEvent = {
  id: "announced-TSLA", ticker: "TSLA", company: "Tesla, Inc.", date: "2026-07-22", time: "Time unannounced", fiscal_period: "Q2", status: "confirmed",
  context_period: null, revenue_b: null, revenue_yoy: null, eps: null, growth_streak: null, new_risks: null, expected_filings: null, source_url: source.source_url,
  announcement: { source_kind: "indexed_sec", source, chunk_id: 102, source_excerpt: "Tesla will report second quarter results on July 22, 2026. Its conference call begins at 5:30 p.m. Eastern.", source_sha256: "a".repeat(64), release_date: "2026-07-22", release_session: "Time unannounced", fiscal_period: "Q2", checked_at: "2026-07-02T12:00:00Z", date_note: "Call time does not establish release time." },
  provider_estimate: { date: "2026-07-20", date_end: "2026-07-21", source_url: "https://finance.yahoo.com/quote/TSLA/", source_name: "Yahoo estimate", retrieved_at: "2026-07-02T12:00:00Z" },
};
afterEach(cleanup);

it("keeps the company date and unannounced release time separate from the call excerpt", () => {
  render(<AnnouncementDetails event={event} />);
  fireEvent.click(screen.getByText("Company announcement and date evidence"));
  expect(screen.getByText("Company-announced release: Jul 22, 2026").parentElement).toHaveTextContent("Time unannounced");
  expect(screen.getByText("Call time does not establish release time.")).toBeVisible();
});
it("retains a differing provider date range without calling it company confirmed", () => {
  render(<AnnouncementDetails event={event} />);
  fireEvent.click(screen.getByText("Company announcement and date evidence"));
  const estimate = screen.getByRole("region", { name: "Separate provider date estimate" });
  expect(estimate).toHaveTextContent("Provider estimate differs");
  expect(estimate).toHaveTextContent("Jul 20, 2026 through Jul 21, 2026");
  expect(within(estimate).getByRole("link")).toHaveAttribute("href", event.provider_estimate!.source_url);
});
it("opens the original announcement document and chunk instead of the newest filing", () => {
  render(<AnnouncementDetails event={event} />);
  fireEvent.click(screen.getByText("Company announcement and date evidence"));
  fireEvent.click(screen.getByRole("button", { name: "Read exact date announcement" }));
  expect(useDocumentStore.getState().target).toEqual({ ticker: "TSLA", accession: source.accession, documentId: 10, chunkId: 102, form: "8-K" });
});
it.each(["ticker", "date", "time", "source", "period"])("withholds a mismatched %s announcement", (field) => {
  const changed = structuredClone(event);
  if (field === "ticker") changed.announcement!.source.ticker = "AAPL";
  if (field === "date") changed.date = "2026-07-21";
  if (field === "time") changed.time = "After close";
  if (field === "source" && changed.announcement?.source_kind === "indexed_sec") changed.announcement.source.source_url = "https://example.com/wrong";
  if (field === "period") changed.fiscal_period = "Q1";
  render(<AnnouncementDetails event={changed} />);
  expect(screen.getByRole("alert")).toHaveTextContent("does not match this calendar event");
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});
it("does not invent announcement evidence for a provider-only date", () => {
  const { container } = render(<AnnouncementDetails event={{ ...event, status: "expected", announcement: null }} />);
  expect(container).toBeEmptyDOMElement();
});

const companyEvent: EarningsEvent = {
  ...event, id: "announced-MU", ticker: "MU", company: "Micron Technology, Inc.", date: "2026-09-30", fiscal_period: "Q4",
  source_url: "https://investors.micron.com/news/results/default.aspx",
  announcement: {
    source_kind: "company_ir", release_date: "2026-09-30", release_session: "Time unannounced", fiscal_period: "Q4", checked_at: "2026-09-07T12:00:00Z",
    date_note: "The conference-call time does not establish the release session.",
    source: {
      ticker: "MU", company: "Micron Technology, Inc.", article_url: "https://investors.micron.com/news/results/default.aspx", index_url: "https://investors.micron.com/news/default.aspx",
      press_release_id: "4945", headline: "Micron Technology to Report Fiscal Fourth Quarter Results on September 30, 2026", published_date: "2026-08-26", raw_publication_time: "08/26/2026 16:01:00",
      publication_timezone_note: "The publisher does not state a timezone for this timestamp.", source_sha256: "a".repeat(64), index_sha256: "b".repeat(64),
      source_excerpt: "Micron will hold its quarterly earnings conference call on September 30, 2026 at 2:30 p.m. Mountain time.",
    },
  },
  provider_estimate: { date: "2026-09-23", date_end: null, source_url: "https://finance.yahoo.com/quote/MU/", source_name: "Yahoo estimate", retrieved_at: "2026-09-07T12:00:00Z" },
};

it("links an official company article and index without inventing an indexed SEC document", () => {
  render(<AnnouncementDetails event={companyEvent} />);
  fireEvent.click(screen.getByText("Company announcement and date evidence"));
  expect(screen.getByRole("link", { name: /Original company announcement/ })).toHaveAttribute("href", companyEvent.source_url);
  expect(screen.getByRole("link", { name: /Company announcement index/ })).toHaveAttribute("href", "https://investors.micron.com/news/default.aspx");
  expect(screen.queryByRole("button", { name: "Read exact date announcement" })).not.toBeInTheDocument();
});

it("preserves the publisher timestamp without assigning it a timezone or using the call as release time", () => {
  render(<AnnouncementDetails event={companyEvent} />);
  fireEvent.click(screen.getByText("Company announcement and date evidence"));
  expect(screen.getByText(/Publisher's timestamp:/)).toHaveTextContent("08/26/2026 16:01:00. The publisher does not state a timezone");
  expect(screen.getByText("Company-announced release: Sep 30, 2026").parentElement).toHaveTextContent("Time unannounced");
  expect(screen.getByRole("region", { name: "Separate provider date estimate" })).toHaveTextContent("Sep 23, 2026");
});

it.each(["ticker", "date", "time", "origin", "eventSource", "publication", "period"])("withholds company IR evidence when its %s identity disagrees", (field) => {
  const changed = structuredClone(companyEvent);
  if (changed.announcement?.source_kind !== "company_ir") throw new Error("Company IR fixture required");
  if (field === "ticker") changed.announcement.source.ticker = "AAPL";
  if (field === "date") changed.date = "2026-09-23";
  if (field === "time") changed.time = "After close";
  if (field === "origin") changed.announcement.source.index_url = "https://example.com/news";
  if (field === "eventSource") changed.source_url = "https://investors.micron.com/news/another/default.aspx";
  if (field === "publication") changed.announcement.source.published_date = "2026-10-01";
  if (field === "period") changed.fiscal_period = "Q4 FY2026";
  render(<AnnouncementDetails event={changed} />);
  expect(screen.getByRole("alert")).toHaveTextContent("does not match this calendar event");
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});
