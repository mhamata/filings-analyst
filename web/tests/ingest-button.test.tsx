// The console's ingest call to action drives the ingest stream: the status
// frame shows inline and disables the button, the done frame shows its label
// and refreshes the company queries, an error frame shows its message and a
// missing key opens the settings drawer.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/api/answers", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/answers")>();
  return { ...actual, ingestStream: vi.fn() };
});

import { ingestStream, type IngestStreamEvent } from "../src/api/answers";
import { INGEST_FAILED_MESSAGE } from "../src/features/chat/fallbacks";
import { IngestButton } from "../src/features/console/IngestButton";
import { ingestedQueryKeys } from "../src/features/console/useIngest";
import { useSettingsStore } from "../src/state/settings";
import { useAppStore } from "../src/state/store";

const streamMock = vi.mocked(ingestStream);

const STATUS: IngestStreamEvent = {
  event: "status",
  data: { label: "Ingesting AAPL", detail: "Fetching filings, loading XBRL facts, embedding sections. A minute or three." },
};
const DONE: IngestStreamEvent = {
  event: "done",
  data: {
    ticker: "AAPL",
    filings_registered: 6,
    filings_ingested: 6,
    failed: 0,
    chunks: 1204,
    fact_rows: 25135,
    readiness: {},
    attempts: [],
    label: "Ingested 6 filings, 1,204 chunks, 25,135 facts",
  },
};

/** A promise the test resolves by hand, so the stream pauses between frames. */
function gate() {
  let open!: () => void;
  const promise = new Promise<void>((resolve) => {
    open = resolve;
  });
  return { promise, open };
}

/** A stream that yields the given frames, waiting on the gate after the first. */
function streamOf(frames: IngestStreamEvent[], hold?: Promise<void>) {
  return async function* () {
    for (const [index, frame] of frames.entries()) {
      if (index === 1 && hold) await hold;
      yield frame;
    }
  };
}

let client: QueryClient;
const renderButton = () => render(<QueryClientProvider client={client}><IngestButton ticker="aapl" /></QueryClientProvider>);
const button = () => screen.getByRole("button", { name: "Ingest AAPL now" });

beforeEach(() => {
  client = new QueryClient();
  streamMock.mockReset();
  useSettingsStore.setState({ apiKey: null });
  useAppStore.setState({ settingsOpen: false });
});

afterEach(cleanup);

describe("IngestButton", () => {
  it("shows the status frame, disables the button, then shows the done label and refreshes the console", async () => {
    const hold = gate();
    streamMock.mockImplementation(streamOf([STATUS, DONE], hold.promise));
    const invalidate = vi.spyOn(client, "invalidateQueries");
    renderButton();
    expect(button()).toBeEnabled();

    fireEvent.click(button());
    // The immediate starting label matches the later status label. Wait for
    // the frame's unique detail so the test observes the received status.
    expect(await screen.findByText("Fetching filings, loading XBRL facts, embedding sections. A minute or three.")).toBeInTheDocument();
    expect(screen.getByText("Ingesting AAPL")).toBeInTheDocument();
    expect(button()).toBeDisabled();
    expect(streamMock).toHaveBeenCalledWith("AAPL", expect.objectContaining({ apiKey: null }));
    expect(screen.queryByText(DONE.data.label)).not.toBeInTheDocument();
    expect(invalidate).not.toHaveBeenCalled();

    await act(async () => hold.open());
    expect(await screen.findByText("Ingested 6 filings, 1,204 chunks, 25,135 facts")).toBeInTheDocument();
    expect(screen.queryByText(STATUS.data.detail)).not.toBeInTheDocument();
    expect(button()).toBeEnabled();
    for (const queryKey of ingestedQueryKeys("AAPL")) expect(invalidate).toHaveBeenCalledWith({ queryKey });
  });

  it("sends the visitor key only when one is set", async () => {
    useSettingsStore.setState({ apiKey: "sk-proj-abcdefghijklmnopqrstuvwxyz" });
    streamMock.mockImplementation(streamOf([DONE]));
    renderButton();
    fireEvent.click(button());
    await screen.findByText(DONE.data.label);
    expect(streamMock).toHaveBeenCalledWith("AAPL", expect.objectContaining({ apiKey: "sk-proj-abcdefghijklmnopqrstuvwxyz" }));
  });

  it("shows the error frame's message and opens the settings drawer when a key is required", async () => {
    streamMock.mockImplementation(streamOf([{ event: "error", data: { error_code: "api_key_required", message: "Add an OpenAI API key to ingest." } }]));
    renderButton();
    fireEvent.click(button());
    expect(await screen.findByRole("alert")).toHaveTextContent("Add an OpenAI API key to ingest.");
    expect(button()).toBeEnabled();
    expect(useAppStore.getState().settingsOpen).toBe(true);
  });

  it("shows an ingest failure without opening the drawer", async () => {
    streamMock.mockImplementation(streamOf([{ event: "error", data: { error_code: "ingest_failed", message: "EDGAR did not answer." } }]));
    renderButton();
    fireEvent.click(button());
    expect(await screen.findByRole("alert")).toHaveTextContent("EDGAR did not answer.");
    expect(useAppStore.getState().settingsOpen).toBe(false);
  });

  it("falls back to the client's message when the stream itself fails", async () => {
    streamMock.mockImplementation(async function* () {
      yield STATUS;
      throw new Error("network");
    });
    renderButton();
    fireEvent.click(button());
    expect(await screen.findByRole("alert")).toHaveTextContent(INGEST_FAILED_MESSAGE);
    expect(button()).toBeEnabled();
  });
});
