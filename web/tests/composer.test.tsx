// The composer sends on Enter, keeps Shift+Enter as a line break, disables
// send while a question streams, and shows the held question and the notices
// beside the input.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The runtime the composer sees; a test swaps the snapshot and re-renders.
const runtimeQuery = vi.hoisted(() => ({ value: { data: undefined as { live_ready: boolean } | undefined, dataUpdatedAt: 0 } }));

vi.mock("../src/api/queries", () => ({
  useCompany: () => ({ data: { placeholder: "Ask about Apple's revenue, risks, or SEC filings" } }),
  useRuntime: () => runtimeQuery.value,
}));

import { Composer, rowsFor } from "../src/features/chat/Composer";
import { useChatStore } from "../src/state/chat";
import { useSettingsStore } from "../src/state/settings";
import { useAppStore } from "../src/state/store";

const originalAsk = useChatStore.getState().ask;
const originalAskHeld = useChatStore.getState().askHeld;
const ask = vi.fn<typeof originalAsk>().mockResolvedValue(undefined);
const askHeld = vi.fn<typeof originalAskHeld>().mockResolvedValue(undefined);

beforeEach(() => {
  useChatStore.getState().reset();
  useChatStore.setState({ ask, askHeld });
  useSettingsStore.setState({ apiKey: null, webEnabled: null, webDefault: false });
  useAppStore.getState().setTicker("AAPL");
  runtimeQuery.value = { data: undefined, dataUpdatedAt: 0 };
  ask.mockClear();
  askHeld.mockClear();
});

afterEach(() => {
  // Unmount before restoring the store, or the mounted composer re-renders outside act.
  cleanup();
  useChatStore.setState({ ask: originalAsk, askHeld: originalAskHeld });
});

const box = () => screen.getByRole("textbox", { name: "Ask a question" }) as HTMLTextAreaElement;

describe("Composer", () => {
  it("sends on Enter through the store and clears the box", () => {
    render(<Composer />);
    expect(box().placeholder).toBe("Ask about Apple's revenue, risks, or SEC filings");
    fireEvent.change(box(), { target: { value: "What was revenue?" } });
    fireEvent.keyDown(box(), { key: "Enter" });
    expect(ask).toHaveBeenCalledWith("What was revenue?");
    expect(box().value).toBe("");
  });

  it("keeps Shift+Enter as a line break and grows up to six rows", () => {
    render(<Composer />);
    fireEvent.change(box(), { target: { value: "Line one" } });
    fireEvent.keyDown(box(), { key: "Enter", shiftKey: true });
    expect(ask).not.toHaveBeenCalled();
    expect(box().value).toBe("Line one");
    fireEvent.change(box(), { target: { value: "a\nb\nc" } });
    expect(box().rows).toBe(3);
    expect(rowsFor("1\n2\n3\n4\n5\n6\n7\n8")).toBe(6);
    expect(rowsFor("")).toBe(1);
  });

  it("disables send while empty or streaming", () => {
    render(<Composer />);
    const send = screen.getByRole("button", { name: "Send" });
    expect(send).toBeDisabled();
    fireEvent.change(box(), { target: { value: "q" } });
    expect(send).toBeEnabled();
    fireEvent.click(send);
    expect(ask).toHaveBeenCalledWith("q");

    act(() => useChatStore.setState({ streaming: true }));
    fireEvent.change(box(), { target: { value: "another" } });
    expect(send).toBeDisabled();
    fireEvent.keyDown(box(), { key: "Enter" });
    expect(ask).toHaveBeenCalledTimes(1);
    expect(box().value).toBe("another");
  });

  it("shows the setup notice with the saved question, then Ask now once released", () => {
    useChatStore.setState({ heldQuestion: "What was revenue?", setupNotice: "Add an OpenAI API key to ask live questions.", setupCode: "api_key_required" });
    render(<Composer />);
    expect(screen.getByText("Setup required")).toBeInTheDocument();
    expect(screen.getByText("Saved question: “What was revenue?”")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Ask now/ })).not.toBeInTheDocument();

    act(() => useChatStore.getState().clearSetupNotice());
    fireEvent.click(screen.getByRole("button", { name: "Ask now: What was revenue?" }));
    expect(askHeld).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Setup required")).not.toBeInTheDocument();
  });

  it("releases a key hold once a key is saved", async () => {
    useChatStore.setState({ heldQuestion: "q", setupNotice: "Add a key first.", setupCode: "api_key_required" });
    render(<Composer />);
    act(() => useSettingsStore.getState().setKey("sk-proj-abcdefghijklmnopqrstuvwxyz"));
    expect(await screen.findByRole("button", { name: "Ask now: q" })).toBeInTheDocument();
    expect(useChatStore.getState().setupNotice).toBeNull();
  });

  it("titles a backend hold Service unavailable and keeps Setup required for a key hold", () => {
    useChatStore.setState({ heldQuestion: "q", setupNotice: "The answer service is not available.", setupCode: "backend_unavailable" });
    const view = render(<Composer />);
    expect(screen.getByText("Service unavailable")).toBeInTheDocument();
    expect(screen.queryByText("Setup required")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Ask now/ })).not.toBeInTheDocument();
    view.unmount();

    useChatStore.setState({ heldQuestion: "q", setupNotice: "Add a key first.", setupCode: "api_key_required" });
    render(<Composer />);
    expect(screen.getByText("Setup required")).toBeInTheDocument();
  });

  it("releases a backend hold on a runtime snapshot fetched after the hold that says live is ready", () => {
    // The snapshot the hold was raised under already said ready: it predates the outage.
    runtimeQuery.value = { data: { live_ready: true }, dataUpdatedAt: 1 };
    useChatStore.setState({ heldQuestion: "q", setupNotice: "The answer service is not available.", setupCode: "backend_unavailable" });
    const view = render(<Composer />);
    expect(screen.queryByRole("button", { name: "Ask now: q" })).not.toBeInTheDocument();

    runtimeQuery.value = { data: { live_ready: false }, dataUpdatedAt: 2 };
    view.rerender(<Composer />);
    expect(screen.queryByRole("button", { name: "Ask now: q" })).not.toBeInTheDocument();

    runtimeQuery.value = { data: { live_ready: true }, dataUpdatedAt: 3 };
    view.rerender(<Composer />);
    expect(screen.getByRole("button", { name: "Ask now: q" })).toBeInTheDocument();
    expect(useChatStore.getState()).toMatchObject({ setupNotice: null, setupCode: null, heldQuestion: "q" });
  });

  it("shows the limit notice inline until dismissed", () => {
    useChatStore.setState({ limitNotice: "Session limit reached (40 questions). Start a new browser session later or contact the operator for access." });
    render(<Composer />);
    expect(screen.getByRole("alert")).toHaveTextContent("Session limit reached (40 questions).");
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("states the context, the web setting, the disclaimer and the quota in the foot", () => {
    useChatStore.setState({ questionsAsked: 3, questionLimit: 40 });
    const view = render(<Composer />);
    expect(screen.getByText("Context: AAPL")).toBeInTheDocument();
    expect(screen.getByText("filings only")).toBeInTheDocument();
    expect(screen.getByText("Explains SEC filings; not investment advice. Verify sources before acting.")).toBeInTheDocument();
    expect(screen.getByText("Questions 3 / 40")).toBeInTheDocument();
    view.unmount();

    useSettingsStore.setState({ webDefault: true });
    render(<Composer />);
    expect(screen.getByText("web background on")).toBeInTheDocument();
  });
});
