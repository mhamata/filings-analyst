// The AI dock inside the terminal shell: exactly one question box named
// "Ask a question"; Ctrl/Cmd+J, each window's AI button and the AI command
// focus it with a window-specific placeholder; the wide dock hides and shows;
// below 760px it is a bottom sheet, closed and inert by default, opened from
// the "Ask AI" button with focus moved in, and closed with Esc with focus
// returned. Window bodies are stubbed; only the shell and the dock are tested.
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/terminal/registry", () => {
  const Body = () => null;
  return { WINDOW_COMPONENTS: new Proxy({}, { get: () => Body }) };
});
vi.mock("../src/terminal/windows/openSource", () => ({ openCitationInTerminal: vi.fn(() => ({ ok: true, uid: null, link: null, pinned: null, reason: null })) }));
vi.mock("../src/api/queries", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/queries")>();
  const rows: [string, string][] = [["AAPL", "Apple Inc."], ["MSFT", "Microsoft Corporation"], ["NVDA", "NVIDIA Corporation"], ["AMZN", "Amazon.com, Inc."]];
  const runtime = { mode: "demo", is_synthetic: true, live_ready: false, detail: "Synthetic fixtures", label: "Demo", require_user_key: false, question_limit: 40, web_enrich_default: false, filing_scope_supported: true };
  return {
    ...actual,
    useRuntime: () => ({ data: runtime, isError: false, isLoading: false, dataUpdatedAt: 1 }),
    useSymbols: () => ({ data: rows, isError: false, isLoading: false }),
    useIngested: () => ({ data: ["AAPL", "MSFT", "NVDA", "AMZN"], isError: false, isLoading: false }),
    useCompany: (ticker: string) => ({ data: { ticker, name: `${ticker} Inc.`, indexed: true, coverage: null, examples: [] }, isError: false, isLoading: false }),
    useFilings: () => ({ data: { filings: [], source: "demo", availability: "healthy", is_synthetic: true, message: "" }, isError: false, isLoading: false }),
  };
});

import { useChatStore } from "../src/state/chat";
import { useAppStore } from "../src/state/store";
import Terminal from "../src/terminal/Terminal";
import { useDockStore } from "../src/terminal/dock/dockStore";
import { defaultPrefs } from "../src/terminal/layout";
import { SHORTCUTS } from "../src/terminal/shortcuts";
import { focusedWindow, useTerminalStore } from "../src/terminal/store";

const originalMatchMedia = window.matchMedia;
function setNarrow(narrow: boolean) {
  window.matchMedia = ((query: string) => ({
    matches: narrow && query.includes("max-width: 760px"), media: query, onchange: null,
    addEventListener: () => undefined, removeEventListener: () => undefined, addListener: () => undefined, removeListener: () => undefined, dispatchEvent: () => false,
  })) as typeof window.matchMedia;
}

function renderTerminal() {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Terminal /></QueryClientProvider>);
}
const composer = () => screen.getByRole("textbox", { name: "Ask a question" }) as HTMLTextAreaElement;
const dock = () => document.getElementById("tm-ai")!;

beforeEach(() => {
  localStorage.clear();
  setNarrow(false);
  useChatStore.getState().reset();
  useDockStore.getState().reset();
  useTerminalStore.setState({ ...defaultPrefs(), undo: [], history: [], toasts: [], helpOpen: false, flash: null });
  useAppStore.setState({ theme: "dark" });
});
afterEach(() => {
  cleanup();
  window.matchMedia = originalMatchMedia;
});

describe("one composer", () => {
  it("has exactly one question box, inside the AI dock", () => {
    renderTerminal();
    const boxes = screen.getAllByRole("textbox", { name: "Ask a question" });
    expect(boxes).toHaveLength(1);
    expect(dock()).toContainElement(boxes[0]);
    expect(dock()).toHaveAttribute("aria-label", "AI research");
  });
});

describe("asking about a window", () => {
  it("Ctrl+J and Cmd+J focus the box with the focused window's placeholder", () => {
    renderTerminal();
    const focused = focusedWindow(useTerminalStore.getState())!;
    fireEvent.keyDown(window, { key: "j", ctrlKey: true });
    expect(composer()).toHaveFocus();
    expect(composer().placeholder).toMatch(new RegExp(`^Ask about ${focused.fn} · AAPL — e\\.g\\. “`));
    act(() => composer().blur());
    fireEvent.keyDown(window, { key: "j", metaKey: true });
    expect(composer()).toHaveFocus();
    expect(useTerminalStore.getState().toasts).toEqual([]);
  });

  it("a window's AI button focuses that window and the box, naming the window", () => {
    renderTerminal();
    fireEvent.click(screen.getByRole("button", { name: "Ask AI about ERN" }));
    expect(focusedWindow(useTerminalStore.getState())?.fn).toBe("ERN");
    expect(composer()).toHaveFocus();
    expect(composer().placeholder).toBe("Ask about ERN · AAPL — e.g. “How did AAPL's reported EPS trend over the last four quarters?”");
    expect(screen.getByRole("group", { name: "Suggested questions" })).toHaveTextContent("How did AAPL's reported EPS trend over the last four quarters?");
    expect(screen.getByRole("group", { name: "Question context" })).toHaveTextContent("From ERN Earnings history");
  });

  it("the AI command shows the dock and focuses the box", () => {
    renderTerminal();
    act(() => useDockStore.getState().hide());
    expect(dock()).not.toBeVisible();
    const line = screen.getByRole("combobox", { name: "Command line" });
    fireEvent.change(line, { target: { value: "AI" } });
    fireEvent.keyDown(line, { key: "Enter" });
    expect(dock()).toBeVisible();
    expect(composer()).toHaveFocus();
  });

  it("the help sheet lists the dock's keys", () => {
    const actions = SHORTCUTS.map((shortcut) => shortcut.action).join(" | ");
    expect(actions).toContain("Ask AI about the focused window (focuses the question box; also each window's AI button)");
    expect(actions).not.toMatch(/arrives with/);
  });
});

describe("wide dock", () => {
  it("hides and shows from the AI button in the top bar", () => {
    renderTerminal();
    const toggle = screen.getByRole("button", { name: "AI", pressed: true });
    fireEvent.click(toggle);
    expect(dock()).not.toBeVisible();
    expect(screen.getByRole("button", { name: "AI", pressed: false })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "j", ctrlKey: true });
    expect(dock()).toBeVisible();
    expect(composer()).toHaveFocus();
  });
});

describe("narrow sheet (A10)", () => {
  it("is closed, off-screen and inert by default, with an Ask AI button", () => {
    setNarrow(true);
    renderTerminal();
    expect(dock()).toHaveAttribute("inert");
    expect(dock()).toHaveAttribute("data-state", "closed");
    expect(dock()).not.toHaveClass("open");
    expect(screen.getByRole("button", { name: "Ask AI" })).toHaveAttribute("aria-expanded", "false");
  });

  it("opens from the button with focus in the box and closes with Esc, returning focus", () => {
    setNarrow(true);
    renderTerminal();
    const fab = screen.getByRole("button", { name: "Ask AI" });
    fireEvent.click(fab);
    expect(dock()).not.toHaveAttribute("inert");
    expect(dock()).toHaveClass("open");
    expect(fab).toHaveAttribute("aria-expanded", "true");
    expect(composer()).toHaveFocus();
    fireEvent.keyDown(composer(), { key: "Escape" });
    expect(dock()).toHaveAttribute("inert");
    expect(fab).toHaveFocus();
    // Esc on the sheet closes only the sheet, never the focused window.
    expect(useTerminalStore.getState().pages.prep.wins).toHaveLength(6);
  });

  it("closes from its own close button", () => {
    setNarrow(true);
    renderTerminal();
    fireEvent.click(screen.getByRole("button", { name: "Ask AI" }));
    fireEvent.click(within(dock()).getByRole("button", { name: "Close the AI sheet" }));
    expect(dock()).toHaveAttribute("data-state", "closed");
    expect(screen.getByRole("button", { name: "Ask AI" })).toHaveFocus();
  });
});
