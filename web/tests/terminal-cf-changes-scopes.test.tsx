// CF's Filing changes view chooses 10-K risk factors, 10-K MD&A or 10-Q risk
// factors. The scope lives in the window's own state, each scope is fetched
// with its own form and item, and the labels come from the response.
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useDocumentStore } from "../src/features/documents/state";
import { useChatStore } from "../src/state/chat";
import type { WindowState } from "../src/terminal/layout";
import { WindowScope } from "../src/terminal/WindowScope";
import { CFWindow } from "../src/terminal/windows/CF";
import { changesOut, filingIdentity, installApi, runtime, scopeOf, storeWindow } from "./terminal-windows-a-fixtures";

const quarter = filingIdentity("AAPL", { accession: "0000320193-25-000010", form: "10-Q", report_date: "2024-12-28", filing_date: "2025-01-31", document_id: 31 });
const annual = filingIdentity("AAPL", { accession: "0000320193-24-000123", form: "10-K", report_date: "2024-09-28", filing_date: "2024-11-01", document_id: 30 });
const PASSED_OVER = "1 nearer periodic report without risk-heading candidates was passed over.";
const quarterly = () => ({
  ...changesOut(), form: "10-Q", item: "1A", latest: quarter, prior: annual,
  message: `Compared the latest indexed 10-Q with the most recent earlier periodic report whose indexed risk factors contain heading candidates (the 10-K for the period ended 2024-09-28). ${PASSED_OVER}`,
  counts: { added: 0, removed: 1, reworded: 0, unchanged: 1, latest_headings: 1, prior_headings: 2 },
  rows: [{ id: "q1", status: "removed", latest: null, similarity: null,
    prior: { text: "Regulatory approval may be delayed.", accession: annual.accession, document_id: 30, chunk_id: 601, item: "1A", source_url: null } }],
});
const mdna = () => ({ ...changesOut(), form: "10-K", item: "7", rows: [], counts: { added: 0, removed: 0, reworded: 0, unchanged: 3, latest_headings: 3, prior_headings: 3 } });

/** CF in a window whose state changes like the store's (setSt merges a patch). */
function Harness({ initial, seen }: { initial: WindowState; seen: WindowState[] }) {
  const [st, setState] = useState<WindowState>(initial);
  const value = scopeOf({ fn: "CF", st, setSt: (patch) => setState((current) => { const next = { ...current, ...patch }; seen.push(next); return next; }) });
  return <WindowScope value={value}><CFWindow /></WindowScope>;
}
function mount(initial: WindowState = { view: "changes" }) {
  const seen: WindowState[] = [];
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><div className="term"><Harness initial={initial} seen={seen} /></div></QueryClientProvider>);
  return seen;
}
let calls: string[] = [];
const scopeButton = (name: string) => within(screen.getByRole("group", { name: "Comparison scope" })).getByRole("button", { name });

beforeEach(() => {
  localStorage.clear();
  storeWindow("CF", "post");
  useDocumentStore.setState({ target: null });
  useChatStore.setState({ streaming: false, filingScopeSupported: true });
  ({ calls } = installApi({ "/api/runtime": runtime, "/api/companies/AAPL/changes": (url: URL) =>
    url.searchParams.get("form") === "10-Q" ? quarterly() : url.searchParams.get("item") === "7" ? mdna() : changesOut() }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("CF filing changes scopes", () => {
  it("offers the three comparison scopes", () => {
    mount();
    expect(within(screen.getByRole("group", { name: "Comparison scope" })).getAllByRole("button").map((button) => button.textContent)).toEqual([
      "10-K risk factors (Item 1A)", "10-K MD&A (Item 7)", "10-Q risk factors (Part II Item 1A)"]);
  });
  it("starts on 10-K risk factors", () => {
    mount();
    expect(scopeButton("10-K risk factors (Item 1A)")).toHaveAttribute("aria-pressed", "true");
  });
  it("falls back to 10-K risk factors for an unknown stored scope", () => {
    mount({ view: "changes", scope: "10-K-99" });
    expect(scopeButton("10-K risk factors (Item 1A)")).toHaveAttribute("aria-pressed", "true");
  });
  it("keeps the chosen scope in the window's state", () => {
    const seen = mount();
    fireEvent.click(scopeButton("10-K MD&A (Item 7)"));
    expect(seen.at(-1)).toEqual({ view: "changes", scope: "10-K-7" });
  });
  it("fetches the 10-Q comparison with its form and item", async () => {
    mount();
    fireEvent.click(scopeButton("10-Q risk factors (Part II Item 1A)"));
    await screen.findByText(/passed over/);
    expect(calls).toContain("/api/companies/AAPL/changes?form=10-Q&item=1A");
  });
  it("no longer states that 10-Q risk updates are not compared", () => {
    mount({ view: "changes", scope: "10-Q-1A" });
    expect(screen.getByRole("note")).not.toHaveTextContent("10-Q risk updates");
  });
  it("states that a 10-Q may list only changes", () => {
    mount({ view: "changes", scope: "10-Q-1A" });
    expect(screen.getByRole("note")).toHaveTextContent("a 10-Q may list only changes, so a heading it does not repeat was not necessarily removed");
  });
  it("shows the response's message about passed-over refer-back reports", async () => {
    mount({ view: "changes", scope: "10-Q-1A" });
    expect(await screen.findByText(new RegExp(PASSED_OVER))).toBeVisible();
  });
  it("names the base filing's form from the response", async () => {
    mount({ view: "changes", scope: "10-Q-1A" });
    expect(await screen.findByText("Prior 10-K")).toBeVisible();
  });
  it("labels a 10-K base heading the 10-Q does not repeat", async () => {
    mount({ view: "changes", scope: "10-Q-1A" });
    expect(await screen.findByRole("article", { name: "Not repeated in this 10-Q" })).toHaveTextContent("Regulatory approval may be delayed.");
  });
  it("opens the 10-Q at Part II Item 1A from its card", async () => {
    mount({ view: "changes", scope: "10-Q-1A" });
    fireEvent.click(await screen.findByRole("button", { name: "Read latest 10-Q Part II Item 1A" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: quarter.accession, documentId: 31, item: "PII-1A" });
  });
  it("opens the unrepeated heading at its exact 10-K chunk", async () => {
    mount({ view: "changes", scope: "10-Q-1A" });
    fireEvent.click(within(await screen.findByRole("article", { name: "Not repeated in this 10-Q" })).getByRole("button", { name: "Read prior source" }));
    expect(useDocumentStore.getState().target).toMatchObject({ ticker: "AAPL", accession: annual.accession, documentId: 30, item: "1A", chunkId: 601 });
  });
  it("describes an MD&A result as sentence candidates", async () => {
    mount({ view: "changes", scope: "10-K-7" });
    expect(await screen.findByText("No added, removed or reworded sentence candidates between these two 10-Ks.")).toBeVisible();
  });
  it("withholds a response for another scope", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/changes": changesOut() });
    mount({ view: "changes", scope: "10-Q-1A" });
    expect(await screen.findByText("The server did not return the 10-Q risk factors (Part II Item 1A) comparison.")).toBeVisible();
  });
});
