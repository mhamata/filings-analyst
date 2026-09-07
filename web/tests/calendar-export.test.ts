import { expect, it } from "vitest";
import { easternReleaseTime, eventCalendarFile, foldCalendarLine } from "../src/features/calendar/export";
import type { EconomicEvent, EarningsEvent } from "../src/features/calendar/models";

const economic: EconomicEvent = { id: "cpi-2026-09", date: "2026-09-11", time: "08:30", title: "Consumer Price Index", agency: "BLS", importance: "high", previous: null, description: "", topic: "inflation", exposed_tickers: [], source_url: "https://www.bls.gov/schedule/" };
const earnings: EarningsEvent = { id: "aapl-expected", ticker: "AAPL", company: "Apple Inc.", date: "2026-10-28", date_end: "2026-10-30", time: "After close", fiscal_period: "Unknown", context_period: null, status: "expected", revenue_b: null, revenue_yoy: null, eps: null, growth_streak: null, new_risks: null, expected_filings: null, source_url: "https://example.com/calendar" };
const now = new Date("2026-09-07T14:00:00Z");

it("exports actual Eastern release times with the correct summer and winter UTC offsets", () => {
  expect([easternReleaseTime("2026-09-11", "08:30").toISOString(), easternReleaseTime("2026-12-11", "08:30").toISOString()]).toEqual(["2026-09-11T12:30:00.000Z", "2026-12-11T13:30:00.000Z"]);
});

it("does not invent a duration for an economic release", () => {
  const result = eventCalendarFile(economic, "economic", false, now);
  expect(result).toContain("DTSTART:20260911T123000Z\r\n");
  expect(result).not.toMatch(/DTEND|DURATION/);
});

it("keeps an expected earnings range tentative and all-day through its inclusive last date", () => {
  const result = eventCalendarFile(earnings, "earnings", false, now);
  expect(result).toContain("DTSTART;VALUE=DATE:20261028\r\nDTEND;VALUE=DATE:20261031");
  expect(result).toContain("STATUS:TENTATIVE");
  expect(result).toContain("TRIGGER:-P1D");
});

it("keeps a date-only release date-only instead of assigning an invented time", () => {
  const result = eventCalendarFile({ ...economic, time: null }, "economic", false, now).replace(/\r\n /g, "");
  expect(result).toContain("DTSTART;VALUE=DATE:20260911");
  expect(result).toContain("Release time unverified\\; shown as an all-day entry.");
  expect(result).not.toContain("null Eastern Time");
});

it("separates synthetic event identities from real events and labels their titles", () => {
  const result = eventCalendarFile(earnings, "earnings", true, now).replace(/\r\n /g, "");
  expect(result).toContain("UID:demo-earnings-");
  expect(result).toContain("SUMMARY:DEMO · AAPL earnings (expected)");
  expect(result).toContain("SYNTHETIC DEMO EVENT");
});

it("escapes calendar text so a headline cannot add a new event or alarm", () => {
  const result = eventCalendarFile({ ...economic, title: "Release, rates;\r\nEND:VEVENT\r\nBEGIN:VEVENT" }, "economic", false, now);
  expect(result.match(/\r\nBEGIN:VEVENT\r\n/g)).toHaveLength(1);
  expect(result).toContain("Release\\, rates\\;\\nEND:VEVENT\\nBEGIN:VEVENT");
});

it("folds Unicode lines by bytes without breaking or changing their text", () => {
  const original = "DESCRIPTION:" + "Réalité 📆 ".repeat(30);
  const folded = foldCalendarLine(original);
  expect(folded.split("\r\n").every((line) => new TextEncoder().encode(line).length <= 75)).toBe(true);
  expect(folded.replace(/\r\n /g, "")).toBe(original);
});

it("rejects impossible dates, reversed ranges and nonexistent Eastern times", () => {
  expect(() => eventCalendarFile({ ...earnings, date: "2026-02-30" }, "earnings", false, now)).toThrow();
  expect(() => eventCalendarFile({ ...earnings, date_end: "2026-10-20" }, "earnings", false, now)).toThrow();
  expect(() => easternReleaseTime("2026-03-08", "02:30")).toThrow(/daylight-saving/);
});
