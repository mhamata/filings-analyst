// CF · Filings & sources: openCitationInTerminal sets the single reader target
// and opens CF in the focused window's group (pinned to the cited issuer when
// the group shows another), the reader marks the cited passage, the filing
// index reads indexed filings, the Item 1A change view states its exact
// scope, and hosted openDocument calls route to CF.
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Citation } from "../src/api/answers";
import { openDocument, useDocumentStore } from "../src/features/documents/state";
import { CFWindow, CHANGES_SCOPE } from "../src/terminal/windows/CF";
import { openCitationInTerminal } from "../src/terminal/windows/openSource";
import { useTerminalStore } from "../src/terminal/store";
import { useChatStore } from "../src/state/chat";
import {
  ACCESSION, changesOut, documentOut, fail, filingsOut, installApi, liveScope, PENDING, renderWindow, runtime, storeWindow,
} from "./terminal-windows-a-fixtures";

const citation = (ticker: string, text = "services revenue grew"): Citation => ({
  n: 1, ticker, accession: ACCESSION, form: "10-Q", section: "PI-2", chunk_id: 501, document_id: 11,
  evidence_span: { kind: "filing_text", text, chunk_ids: [501], document_id: 11 } as Citation["evidence_span"],
});
const cfWindow = () => useTerminalStore.getState().pages[useTerminalStore.getState().page].wins.find((win) => win.fn === "CF");

beforeEach(() => {
  localStorage.clear();
  useDocumentStore.setState({ target: null });
  useChatStore.setState({ streaming: false, filingScopeSupported: true });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("openCitationInTerminal", () => {
  it("sets the reader target and opens CF pinned to the cited issuer when the group shows another", () => {
    storeWindow("DES", "company");
    const result = openCitationInTerminal(citation("MSFT"));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "MSFT", accession: ACCESSION, item: "PI-2", documentId: 11, chunkId: 501 });
    expect(result).toMatchObject({ ok: true, link: "red", pinned: "MSFT", reason: null });
    const cf = cfWindow();
    expect(cf).toMatchObject({ uid: result.uid, link: "red", pin: "MSFT", st: { view: "reader" } });
    expect(useTerminalStore.getState().groups.red).toBe("AAPL");
    expect(useTerminalStore.getState().pages.company.focus).toBe(cf!.uid);
  });

  it("follows the focused group unpinned when the group already shows the cited issuer, and reuses CF", () => {
    storeWindow("DES", "company");
    openCitationInTerminal(citation("MSFT"));
    const first = cfWindow()!;
    useTerminalStore.getState().setWindowState(first.uid, { view: "index" });
    const result = openCitationInTerminal(citation("AAPL"));
    expect(result).toMatchObject({ ok: true, uid: first.uid, pinned: null });
    expect(cfWindow()).toMatchObject({ uid: first.uid, pin: null, st: { view: "reader" } });
    expect(useTerminalStore.getState().pages.company.wins.filter((win) => win.fn === "CF")).toHaveLength(1);
  });

  it("changes nothing for a citation with no readable passage", () => {
    storeWindow("DES", "company");
    const result = openCitationInTerminal({ n: 2, ticker: "AAPL", snippet: "A web page." });
    expect(result).toMatchObject({ ok: false, uid: null });
    expect(result.reason).toMatch(/no readable filing passage/);
    expect(useDocumentStore.getState().target).toBeNull();
    expect(cfWindow()).toBeUndefined();
  });

  it("routes a hosted component's openDocument to CF instead of the classic tabs", () => {
    storeWindow("CAL", "market");
    openDocument({ ticker: "NVDA", accession: ACCESSION });
    expect(useDocumentStore.getState().target).toEqual({ ticker: "NVDA", accession: ACCESSION });
    expect(cfWindow()).toMatchObject({ link: "red", pin: "NVDA" });
  });
});

describe("CF window", () => {
  it("scrolls to and marks the cited passage; the marked text equals evidence_span.text (A9)", async () => {
    installApi({ "/api/runtime": runtime, [`/api/documents/MSFT/${ACCESSION}`]: documentOut("MSFT", "services revenue grew") });
    storeWindow("DES", "company");
    openCitationInTerminal(citation("MSFT", "services revenue grew"));
    renderWindow(<CFWindow />, liveScope("CF"));
    const block = await screen.findByRole("region", { name: "Filing block b2" });
    await waitFor(() => expect(block.querySelector("mark")?.textContent).toBe("services revenue grew"));
    expect(block).toHaveClass("focused");
    expect(screen.getByText("Reading MSFT · selected filing")).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Find within Item" })).toBeInTheDocument();
  });

  it("keeps the reader on the window's issuer: a new issuer loads its latest 10-K", async () => {
    installApi({ "/api/runtime": runtime, "/api/documents/NVDA/latest": { ...documentOut("NVDA"), filing: { ...documentOut("NVDA").filing, form: "10-K" } } });
    useDocumentStore.setState({ target: { ticker: "AAPL", accession: ACCESSION } });
    renderWindow(<CFWindow />, { fn: "CF", issuer: "NVDA" });
    await waitFor(() => expect(useDocumentStore.getState().target).toMatchObject({ ticker: "NVDA", form: "10-K" }));
    expect(await screen.findByText("Reading NVDA · selected filing")).toBeInTheDocument();
    expect(screen.queryByText(/Reading AAPL/)).not.toBeInTheDocument();
  });

  it("lists indexed and SEC filings; Read opens the exact filing in the reader view", async () => {
    installApi({ "/api/runtime": runtime,
      "/api/filings/recent": filingsOut([{ form: "10-Q", title: "Quarterly report", filed: "2026-08-01", accession: ACCESSION, ticker: "AAPL" }, { form: "8-K", title: "Other issuer", filed: "2026-08-02", accession: "0000000000-26-000001", ticker: "MSFT" }], "FILING DATABASE · LIVE"),
      "/api/companies/AAPL/filings": filingsOut([{ form: "10-Q", title: "Quarterly report", filed: "2026-08-01", accession: ACCESSION }, { form: "4", title: "Insider filing", filed: "2026-08-03", accession: "0000320193-26-000099" }]) });
    const scope = storeWindow("CF", "post");
    renderWindow(<CFWindow />, { ...scope, st: { view: "index" } });
    const read = await screen.findAllByRole("button", { name: `Read AAPL 10-Q ${ACCESSION}` });
    expect(read).toHaveLength(2);
    expect(screen.queryByText("Other issuer")).not.toBeInTheDocument();
    expect(await screen.findByText("not indexed")).toBeInTheDocument();
    expect(screen.getByText("FILING DATABASE · LIVE")).toBeInTheDocument();
    fireEvent.click(read[0]);
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: ACCESSION, form: "10-Q" });
    expect(cfWindow()?.st.view).toBe("reader");
  });

  it("shows loading, error and empty filing-index states", async () => {
    installApi({ "/api/runtime": runtime, "/api/filings/recent": PENDING, "/api/companies/AAPL/filings": fail(503, "SEC EDGAR is temporarily unavailable.") });
    renderWindow(<CFWindow />, { fn: "CF", st: { view: "index" } });
    expect(await screen.findByText("Loading indexed filings…")).toBeInTheDocument();
    expect(await screen.findByText("SEC filing list could not load.")).toBeInTheDocument();
    cleanup();
    installApi({ "/api/runtime": runtime, "/api/filings/recent": filingsOut([]), "/api/companies/AAPL/filings": filingsOut([]) });
    renderWindow(<CFWindow />, { fn: "CF", st: { view: "index" } });
    expect(await screen.findByText("No indexed filings for AAPL.")).toBeInTheDocument();
    expect(await screen.findByText("No recent SEC filings listed for AAPL.")).toBeInTheDocument();
  });

  it("labels the 10-K Item 1A change view with its exact scope and reads either filing", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/changes": changesOut() });
    storeWindow("CF", "post");
    renderWindow(<CFWindow />, { ...liveScope("CF"), st: { view: "changes" } });
    expect(screen.getByRole("note")).toHaveTextContent(CHANGES_SCOPE["10-K-1A"]);
    expect(await screen.findByRole("article", { name: "Added wording" })).toHaveTextContent("Tariffs and trade restrictions could reduce demand.");
    fireEvent.click(screen.getByRole("button", { name: "Read prior Item 1A" }));
    expect(useDocumentStore.getState().target).toEqual({ ticker: "AAPL", accession: "0000320193-24-000123", documentId: 20, item: "1A" });
  });

  it("shows the change view's error and no-change states", async () => {
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/changes": fail(500, "Comparison failed.") });
    renderWindow(<CFWindow />, { fn: "CF", st: { view: "changes" } });
    expect(await screen.findByText("The Item 1A comparison could not load.")).toBeInTheDocument();
    cleanup();
    installApi({ "/api/runtime": runtime, "/api/companies/AAPL/changes": { ...changesOut(), rows: [] } });
    renderWindow(<CFWindow />, { fn: "CF", st: { view: "changes" } });
    expect(await screen.findByText("No added, removed or reworded headings between these two 10-Ks.")).toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "Filings view" })).getByRole("button", { name: "Filing changes" })).toHaveAttribute("aria-pressed", "true");
  });
});
