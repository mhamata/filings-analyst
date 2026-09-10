// Paid ingestion now has one root-owned review and stream. No test contacts a
// provider; each stream and runtime refresh is controlled explicitly.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { IngestionPolicy, RuntimeOut } from "../src/api/models";

vi.mock("../src/api/answers", async (importOriginal) => ({ ...await importOriginal<typeof import("../src/api/answers")>(), ingestStream: vi.fn() }));
vi.mock("../src/api/queries", () => ({
  useRuntime: () => ({ data: runtime, isError: false, refetch }),
  useCompany: (ticker: string) => ({ data: { ticker, name: `${ticker} company` } }),
}));
import { ingestStream, type IngestStreamEvent, type Presentation } from "../src/api/answers";
import { NextActions } from "../src/features/chat/NextActions";
import { useChatStore, type AssistantMessage } from "../src/state/chat";
import { IngestControl } from "../src/features/console/IngestControl";
import { IngestButton } from "../src/features/console/IngestButton";
import { useIngestReview } from "../src/features/console/ingestReview";
import { ingestedQueryKeys } from "../src/features/console/useIngest";
import { useSettingsStore } from "../src/state/settings";
import { useAppStore } from "../src/state/store";
import { SettingsDrawer } from "../src/features/settings/SettingsDrawer";

const POLICY: IngestionPolicy = { policy_id: "a".repeat(64), lookback_years: 5, since_date: "2021-09-08",
  supported_forms: ["10-K", "10-K/A", "10-Q", "10-Q/A", "8-K"], earnings_8k_only: true, requires_user_key: true,
  embedding_model: "text-embedding-3-small", max_input_tokens: 50_000_000, max_usd: "1.00", input_usd_per_million: "0.02",
  filing_limit: null, scope: "embedding_input_only", sdk_retries: 0 };
const KEY = "sk-proj-fixture-key-never-persisted";
const STATUS: IngestStreamEvent = { event: "status", data: { label: "Ingesting AAPL", detail: "Filing 1 of 6: 0000320193-26-000001" } };
const DONE: IngestStreamEvent & { event: "done" } = { event: "done", data: { ticker: "AAPL", filings_registered: 6,
  filings_ingested: 6, failed: 0, chunks: 1204, fact_rows: 25135, readiness: {}, attempts: [],
  label: "Ingested 6 filings, 1,204 chunks, 25,135 facts", since_date: POLICY.since_date, scoped_filings: 6,
  indexed_filings: 6, scope_gaps: 0, remaining_filings: 0, stopped_reason: null, embedding_budget: { reserved_usd: "0.0042" } } };
let runtime: RuntimeOut;
let client: QueryClient;
const refetch = vi.fn();
const streamMock = vi.mocked(ingestStream);
function gate() { let open!: () => void; const promise = new Promise<void>((resolve) => { open = resolve; }); return { promise, open }; }
function streamOf(frames: IngestStreamEvent[], hold?: Promise<void>) { return async function* () {
  for (const [index, frame] of frames.entries()) { if (index === 1 && hold) await hold; yield frame; }
}; }
function Surface({ ticker: override }: { ticker?: string }) {
  const selected = useAppStore((s) => s.ticker);
  const ticker = override ?? selected;
  const settings = useAppStore((s) => s.settingsOpen);
  return <QueryClientProvider client={client}><IngestControl ticker={ticker} /><IngestButton ticker={ticker} />
    <SettingsDrawer open={settings} onClose={() => useAppStore.getState().setSettingsOpen(false)} /></QueryClientProvider>;
}
const start = () => screen.getByRole("button", { name: "Start ingestion" });
async function openReview() { fireEvent.click(screen.getByRole("button", { name: "Ingest company" })); await waitFor(() => expect(refetch).toHaveBeenCalled()); await waitFor(() => expect(screen.queryByText("Checking current policy…")).not.toBeInTheDocument()); }
async function begin() { await openReview(); expect(start()).toBeEnabled(); fireEvent.click(start()); }
beforeEach(() => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  runtime = { mode: "live", requested_mode: "live", availability: "healthy", label: "Live", detail: "", is_synthetic: false,
    live_ready: true, require_user_key: false, question_limit: 40, can_ingest: true, web_enrich_default: false, watcher_enabled: false,
    ingestion_policy: structuredClone(POLICY) };
  refetch.mockReset().mockImplementation(async () => ({ data: runtime, isError: false })); streamMock.mockReset();
  useIngestReview.setState({ ticker: null }); useSettingsStore.setState({ apiKey: KEY, rememberKey: false });
  useAppStore.setState({ ticker: "AAPL", settingsOpen: false, helpOpen: false });
  useChatStore.setState({ streaming: false });
});
afterEach(() => { cleanup(); client.clear(); });

describe("reviewed company ingestion", () => {
  it("opens the existing entry point without a charged request and requires visible scope and budget review", async () => {
    render(<Surface />); fireEvent.click(screen.getByRole("button", { name: "Ingest AAPL now" }));
    await waitFor(() => expect(start()).toBeEnabled());
    expect(screen.getByText("Maximum US$1.00 per run")).toBeInTheDocument();
    expect(screen.getByText("Past 5 years · filed since 2021-09-08")).toBeInTheDocument();
    expect(screen.getByText(/Item 2.02/)).toBeInTheDocument(); expect(streamMock).not.toHaveBeenCalled();
  });
  it("routes an answer's ingest action through the same review, even during maintenance", async () => {
    runtime.can_ingest = false;
    // Only fields consumed by this action renderer are fixture inputs; no
    // answer generation or source-evidence claims are exercised here.
    render(<><Surface /><NextActions message={{ id: "answer-fixture" } as AssistantMessage} presentation={{
      actions: [{ kind: "ingest", ticker: "MSFT", label: "Ingest MSFT from this answer", caption: null }], actions_note: null,
    } as Presentation} /></>);
    fireEvent.click(screen.getByRole("button", { name: "Ingest MSFT from this answer" }));
    await waitFor(() => expect(refetch).toHaveBeenCalled()); expect(useAppStore.getState().ticker).toBe("MSFT");
    expect(screen.getByRole("heading", { name: "Ingest MSFT" })).toBeInTheDocument(); expect(streamMock).not.toHaveBeenCalled();
  });
  it("sends the frozen policy and visitor key once, retains filing progress, then refreshes pure reads", async () => {
    const hold = gate(); streamMock.mockImplementation(streamOf([STATUS, DONE], hold.promise));
    const invalidate = vi.spyOn(client, "invalidateQueries"); render(<Surface />); await begin(); fireEvent.click(start());
    expect(await screen.findByText(STATUS.data.detail)).toBeInTheDocument(); expect(start()).toBeDisabled();
    expect(streamMock).toHaveBeenCalledTimes(1);
    expect(streamMock).toHaveBeenCalledWith("AAPL", expect.objectContaining({ policyId: POLICY.policy_id, apiKey: KEY }));
    await act(async () => hold.open()); expect(await screen.findByText(/AAPL: Ingested 6 filings/)).toBeInTheDocument();
    for (const queryKey of ingestedQueryKeys("AAPL")) expect(invalidate).toHaveBeenCalledWith({ queryKey });
    expect(start()).toBeDisabled(); expect(document.body.textContent).not.toContain(KEY);
  });
  it("keeps the maintenance-disabled action available with a reason and no start request", async () => {
    runtime.can_ingest = false; runtime.ingest_unavailable_reason = "Temporarily paused while existing filing sources are copied.";
    render(<Surface />); await openReview(); expect(start()).toBeDisabled();
    expect(screen.getByText(runtime.ingest_unavailable_reason)).toBeInTheDocument(); expect(streamMock).not.toHaveBeenCalled();
  });
  it("moves a missing key to Settings with one modal and returns focus without saving an ingestion key", async () => {
    useSettingsStore.setState({ apiKey: null }); render(<Surface />); await openReview(); expect(start()).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Open Settings for your key" }));
    expect(screen.getAllByRole("dialog")).toHaveLength(1); expect(screen.getByRole("dialog", { name: "Settings" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close settings" }));
    expect(screen.getByRole("button", { name: "Ingest company" })).toHaveFocus(); expect(streamMock).not.toHaveBeenCalled();
  });
  it("closes and reopens active progress without retargeting when the selected company changes", async () => {
    const hold = gate(); streamMock.mockImplementation(streamOf([STATUS, DONE], hold.promise));
    const view = render(<Surface />); await begin(); await screen.findByText(STATUS.data.detail);
    fireEvent.click(screen.getByRole("button", { name: "Close ingestion review" }));
    view.rerender(<Surface ticker="MSFT" />); expect(screen.getByText("MSFT", { selector: "strong" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /AAPL · Ingesting · View progress/ }));
    expect(screen.getByRole("region", { name: "Ingestion progress for AAPL" })).toBeInTheDocument();
    expect(start()).toBeDisabled(); expect(streamMock).toHaveBeenCalledTimes(1);
    await act(async () => hold.open()); expect(await screen.findByText(/AAPL: Ingested 6 filings/)).toBeInTheDocument();
  });
  it.each(["embedding_budget", "provider_quota", "provider_access", "filing_limit"])("reports %s as partial with remaining counts", async (reason) => {
    streamMock.mockImplementation(streamOf([{ ...DONE, data: { ...DONE.data, label: "Run stopped", filings_ingested: 2, indexed_filings: 2,
      scope_gaps: 4, remaining_filings: 4, stopped_reason: reason } }])); render(<Surface />); await begin();
    expect(await screen.findByText("AAPL · Finished with gaps")).toBeInTheDocument();
    expect(screen.getByText("Remaining filings").nextElementSibling).toHaveTextContent("4");
    expect(screen.queryByText("AAPL · Run finished")).not.toBeInTheDocument();
  });
  it("keeps done-zero with historical scope gaps visibly incomplete", async () => {
    streamMock.mockImplementation(streamOf([{ ...DONE, data: { ...DONE.data, label: "Ingested 0 filings", filings_ingested: 0,
      failed: 0, indexed_filings: 3, scope_gaps: 3, remaining_filings: 0 } }])); render(<Surface />); await begin();
    expect(await screen.findByText(/Partial coverage · Ingested 0 filings/)).toBeInTheDocument();
    expect(screen.getByText("Total scope gaps").nextElementSibling).toHaveTextContent("3");
  });
  it("ends a stream without a final frame as unconfirmed and never retries", async () => {
    streamMock.mockImplementation(streamOf([STATUS])); render(<Surface />); await begin();
    expect(await screen.findByRole("alert")).toHaveTextContent("Completion could not be confirmed");
    expect(screen.getByRole("button", { name: "View company coverage for AAPL" })).toBeEnabled();
    expect(screen.queryByText("AAPL · In progress")).not.toBeInTheDocument(); expect(streamMock).toHaveBeenCalledTimes(1);
  });
  it("refuses a terminal frame for another issuer instead of refreshing or claiming success", async () => {
    streamMock.mockImplementation(streamOf([{ ...DONE, data: { ...DONE.data, ticker: "MSFT" } }]));
    const invalidate = vi.spyOn(client, "invalidateQueries"); render(<Surface />); await begin();
    expect(await screen.findByRole("alert")).toHaveTextContent("Completion could not be confirmed"); expect(invalidate).not.toHaveBeenCalled();
  });
  it("requires another reviewed click after a stale policy response and never retries automatically", async () => {
    streamMock.mockImplementation(streamOf([{ event: "error", data: { error_code: "ingestion_policy_changed", message: "Review the current budget again.", status: 409 } }]));
    render(<Surface />); await begin(); expect(await screen.findByRole("alert")).toHaveTextContent("Review the current budget again.");
    expect(start()).toBeDisabled(); expect(streamMock).toHaveBeenCalledTimes(1);
    runtime.ingestion_policy = { ...POLICY, policy_id: "b".repeat(64) };
    fireEvent.click(screen.getByRole("button", { name: "Refresh scope and budget review" }));
    await waitFor(() => expect(start()).toBeEnabled()); expect(streamMock).toHaveBeenCalledTimes(1);
  });
  it("requires review again when the same policy ID carries changed displayed terms", async () => {
    const view = render(<Surface />); await openReview(); expect(start()).toBeEnabled();
    runtime.ingestion_policy = { ...POLICY, since_date: "2021-09-09" }; view.rerender(<Surface />);
    expect(start()).toBeDisabled(); expect(screen.getByText(/The company or spending policy changed/)).toBeInTheDocument();
  });
  it("does not admit malformed policy terms or an over-one-dollar limit", async () => {
    runtime.ingestion_policy = { ...POLICY, max_usd: "2.00" }; render(<Surface />); await openReview();
    expect(start()).toBeDisabled(); expect(screen.getByRole("alert")).toHaveTextContent("could not be verified");
  });
  it("does not use a late policy read after the review was closed", async () => {
    const hold = gate(); refetch.mockImplementation(async () => { await hold.promise; return { data: runtime, isError: false }; });
    render(<Surface />); fireEvent.click(screen.getByRole("button", { name: "Ingest company" }));
    fireEvent.click(screen.getByRole("button", { name: "Close ingestion review" })); await act(async () => hold.open());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(); expect(streamMock).not.toHaveBeenCalled();
  });
  it("shows an empty supported scope without claiming that filings were imported", async () => {
    streamMock.mockImplementation(streamOf([{ ...DONE, data: { ...DONE.data, filings_ingested: 0, scoped_filings: 0, indexed_filings: 0 } }]));
    render(<Surface />); await begin(); expect(await screen.findByText(/No supported filings found in this period/)).toBeInTheDocument();
  });
  it("distinguishes an already-indexed scope from a new import", async () => {
    streamMock.mockImplementation(streamOf([{ ...DONE, data: { ...DONE.data, filings_ingested: 0 } }]));
    render(<Surface />); await begin(); expect(await screen.findByText(/Already up to date: 6 supported filings are indexed/)).toBeInTheDocument();
  });
  it("preserves a clear pre-start server rejection without describing a disconnected paid run", async () => {
    streamMock.mockImplementation(streamOf([{ event: "error", data: { error_code: "corpus_transfer_active", message: "Paused while filing data is copied.", status: 503 } }]));
    render(<Surface />); await begin(); expect(await screen.findByRole("alert")).toHaveTextContent("Paused while filing data is copied.");
    expect(screen.queryByText(/Work may still be running/)).not.toBeInTheDocument(); expect(streamMock).toHaveBeenCalledTimes(1);
  });
  it("withholds success for malformed counts", async () => {
    streamMock.mockImplementation(streamOf([{ ...DONE, data: { ...DONE.data, indexed_filings: -1 } }]));
    render(<Surface />); await begin(); expect(await screen.findByRole("alert")).toHaveTextContent("Completion could not be confirmed");
  });
  it.each(["api_key_required", "api_key_invalid"])("offers Settings after %s without opening a second dialog automatically", async (code) => {
    streamMock.mockImplementation(streamOf([{ event: "error", data: { error_code: code, message: "Check the visitor key." } }]));
    render(<Surface />); await begin(); expect(await screen.findByRole("alert")).toHaveTextContent("Check the visitor key.");
    expect(screen.getByRole("button", { name: "Open Settings for your key" })).toBeEnabled(); expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });
  it("stops listening on app unmount without starting a replacement run", async () => {
    const hold = gate(); streamMock.mockImplementation(streamOf([STATUS, DONE], hold.promise));
    const invalidate = vi.spyOn(client, "invalidateQueries"); const view = render(<Surface />); await begin(); await screen.findByText(STATUS.data.detail);
    const signal = streamMock.mock.calls[0][1].signal; view.unmount(); expect(signal?.aborted).toBe(true);
    await act(async () => hold.open()); expect(streamMock).toHaveBeenCalledTimes(1); expect(invalidate).not.toHaveBeenCalled();
  });
  it("restores opener focus with Escape and wraps focus within the review", async () => {
    render(<Surface />); const opener = screen.getByRole("button", { name: "Ingest company" }); opener.focus(); await openReview();
    const dialog = screen.getByRole("dialog"); const controls = within(dialog).getAllByRole("button").filter((b) => !(b as HTMLButtonElement).disabled);
    const close = screen.getByRole("button", { name: "Close ingestion review" }); expect(close).toHaveFocus();
    fireEvent.keyDown(close, { key: "Tab", shiftKey: true }); expect(controls.at(-1)).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "Escape" }); expect(screen.queryByRole("dialog")).not.toBeInTheDocument(); expect(opener).toHaveFocus();
  });
});
