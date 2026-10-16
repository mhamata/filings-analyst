// The terminal shell at /terminal: pages and windows render, the palette
// refuses unknown words and opens TICKER FN, the multi-issuer warning is a
// status region, the help sheet lists every shortcut, and the theme is shared
// with the classic app. Data hooks are stubbed; only the shell is under test.
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/api/queries", () => {
  const rows: [string, string][] = [["AAPL", "Apple Inc."], ["MSFT", "Microsoft Corporation"], ["NVDA", "NVIDIA Corporation"], ["AMZN", "Amazon.com, Inc."], ["CF", "CF Industries Holdings, Inc."]];
  const runtime = { mode: "demo", is_synthetic: true, live_ready: false, detail: "Synthetic fixtures", label: "Demo" };
  return {
    useRuntime: () => ({ data: runtime, isError: false, isLoading: false }),
    useSymbols: () => ({ data: rows, isError: false, isLoading: false }),
    useIngested: () => ({ data: ["AAPL", "MSFT", "NVDA", "AMZN"], isError: false, isLoading: false }),
    // The AI dock (S3.4) reads the issuer's company record and filings.
    useCompany: (ticker: string) => ({ data: { ticker, name: ticker, indexed: true, coverage: null, examples: [] }, isError: false, isLoading: false }),
    useFilings: () => ({ data: { filings: [], source: "demo", availability: "healthy", is_synthetic: true, message: "" }, isError: false, isLoading: false }),
  };
});

import Terminal from "../src/terminal/Terminal";
import { isTerminalPath } from "../src/terminal/route";
import { SHORTCUTS } from "../src/terminal/shortcuts";
import { defaultPrefs } from "../src/terminal/layout";
import { useTerminalStore } from "../src/terminal/store";
import { useAppStore } from "../src/state/store";

function renderTerminal() {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Terminal /></QueryClientProvider>);
}
const commandLine = () => screen.getByRole("combobox", { name: "Command line" });
function type(text: string) {
  const input = commandLine();
  fireEvent.change(input, { target: { value: text } });
  fireEvent.keyDown(input, { key: "Enter" });
}

beforeEach(() => {
  localStorage.clear();
  useTerminalStore.setState({ ...defaultPrefs(), undo: [], history: [], toasts: [], helpOpen: false, flash: null });
  useAppStore.setState({ theme: "dark" });
});
afterEach(() => cleanup());

describe("route (D1)", () => {
  it("serves the terminal at /terminal and below, classic everywhere else", () => {
    expect(["/terminal", "/terminal/", "/terminal/market"].map(isTerminalPath)).toEqual([true, true, true]);
    expect(["/", "/terminals", "/api/terminal", "/?ticker=AAPL"].map(isTerminalPath)).toEqual([false, false, false, false]);
  });
});

describe("terminal shell", () => {
  it("renders six page tabs and the Prep page's six windows on their issuers", () => {
    renderTerminal();
    const tabs = within(screen.getByRole("tablist", { name: "Pages" })).getAllByRole("tab");
    expect(tabs.map((tab) => tab.textContent)).toEqual(["1Prep before the print", "2Live print release + call", "3Post-mortem after the print", "4Company DES, split", "5Market watchlist + calendars", "6Macro rates, curve, FX, energy"]);
    expect(tabs[0]).toHaveAttribute("aria-selected", "true");
    const panel = screen.getByRole("tabpanel");
    expect(panel).toHaveAttribute("aria-labelledby", "tm-tab-prep");
    expect(within(panel).getAllByRole("region").map((region) => region.getAttribute("aria-label"))).toEqual([
      "EVT Earnings event · AAPL", "ERN Earnings history · AAPL", "EE Estimates & revisions · AAPL",
      "GUID Guidance tracker · AAPL", "NOTE Thesis checklist · AAPL", "G Price chart · AAPL",
    ]);
    // S3.3's EVT window replaces the placeholder; its unavailable states are always named.
    expect(within(screen.getByRole("region", { name: "EVT Earnings event · AAPL" })).getByRole("note"))
      .toHaveTextContent("Consensus bar, frozen snapshot, implied move and live call: not available.");
  });

  it("shows the runtime trust badge and links back to the classic workspace", () => {
    renderTerminal();
    expect(screen.getByText("Demo data · synthetic")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open classic workspace" })).toHaveAttribute("href", "/");
  });

  it("refuses an unknown symbol, keeps the text and changes nothing", () => {
    renderTerminal();
    type("ZZZZ DES");
    expect(screen.getByRole("alert")).toHaveTextContent("ZZZZ is not an issuer or function. Nothing changed.");
    expect(commandLine()).toHaveValue("ZZZZ DES");
    expect(screen.getAllByRole("region")).toHaveLength(6);
  });

  it("opens TICKER FN with its options and reports the target group", () => {
    renderTerminal();
    type("aapl fa q adj");
    expect(screen.getByText("Red group → AAPL · FA Financial statements · Q ADJ")).toBeInTheDocument();
    const fa = screen.getByRole("region", { name: "FA Financial statements · AAPL" });
    // S3.2's FA window honours the options: quarterly, with the A4 notice.
    expect(within(fa).getByRole("note")).toHaveTextContent("Adjusted basis not available.");
    expect(within(within(fa).getByRole("group", { name: "Periods" })).getByRole("button", { name: "Quarterly" })).toHaveAttribute("aria-pressed", "true");
    expect(commandLine()).toHaveValue("");
  });

  it("recalls valid commands with the arrow keys, newest first, and skips refused ones", () => {
    renderTerminal();
    type("AAPL DES");
    type("ZZZZ");
    fireEvent.change(commandLine(), { target: { value: "" } });
    type("MSFT G 1Y");
    const input = commandLine();
    fireEvent.keyDown(input, { key: "ArrowUp" });
    expect(input).toHaveValue("MSFT G 1Y");
    fireEvent.keyDown(input, { key: "ArrowUp" });
    expect(input).toHaveValue("AAPL DES");
    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(input).toHaveValue("MSFT G 1Y");
  });

  it("maximizes a window on a double-click of its title bar and restores it", () => {
    renderTerminal();
    const region = screen.getByRole("region", { name: "ERN Earnings history · AAPL" });
    fireEvent.doubleClick(within(region).getByText("Earnings history"));
    expect(region).toHaveClass("max");
    expect(within(region).getByRole("button", { name: "Restore ERN" })).toBeInTheDocument();
    fireEvent.doubleClick(within(region).getByText("Earnings history"));
    expect(region).not.toHaveClass("max");
  });

  it("is an ARIA combobox whose highlighted option follows the arrow keys", () => {
    renderTerminal();
    const input = commandLine();
    fireEvent.change(input, { target: { value: "c" } });
    const list = screen.getByRole("listbox", { name: "Suggestions" });
    expect(input).toHaveAttribute("aria-expanded", "true");
    const options = within(list).getAllByRole("option");
    expect(options[0]).toHaveAttribute("aria-selected", "true");
    expect(input).toHaveAttribute("aria-activedescendant", options[0].id);
    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(input).toHaveAttribute("aria-activedescendant", within(list).getAllByRole("option")[1].id);
    fireEvent.keyDown(input, { key: "Escape" });
    expect(input).toHaveAttribute("aria-expanded", "false");
  });

  it("warns about two issuers on the Market page and clears when the chart joins the red group", () => {
    renderTerminal();
    fireEvent.click(screen.getByRole("tab", { name: /Market/ }));
    const warning = screen.getAllByRole("status").find((element) => element.classList.contains("tm-warn"))!;
    expect(warning).toHaveTextContent("2 issuers on this page: AAPL · MSFT");
    const chart = screen.getByRole("region", { name: "G Price chart · MSFT" });
    fireEvent.click(within(chart).getByRole("button", { name: /Amber link group/ }));
    const menu = screen.getByRole("menu", { name: "Link G to a group" });
    expect(within(menu).getByRole("menuitemcheckbox", { name: "Pin to MSFT (stop following)" })).toBeInTheDocument();
    fireEvent.click(within(menu).getByRole("menuitemradio", { name: /Red · AAPL/ }));
    expect(warning).toBeEmptyDOMElement();
  });

  it("closes a window and restores it from the toast's Undo", () => {
    renderTerminal();
    fireEvent.click(screen.getByRole("button", { name: "Close EE" }));
    expect(screen.queryByRole("region", { name: /^EE / })).toBeNull();
    const toast = screen.getByText("Closed EE. Ctrl+Z restores it.").closest(".tm-toast") as HTMLElement;
    fireEvent.click(within(toast).getByRole("button", { name: "Undo" }));
    expect(screen.getByRole("region", { name: "EE Estimates & revisions · AAPL" })).toBeInTheDocument();
  });

  it("opens a help sheet that lists every shortcut and the reset control", () => {
    renderTerminal();
    act(() => { fireEvent.keyDown(document.body, { key: "?" }); });
    const dialog = screen.getByRole("dialog", { name: "Keyboard" });
    for (const shortcut of SHORTCUTS) expect(within(dialog).getByText(shortcut.action)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Reset layout…" })).toBeInTheDocument();
  });

  it("shares the theme with the classic app and sets S/M/L density on the terminal", () => {
    const { container } = renderTerminal();
    fireEvent.click(screen.getByRole("button", { name: "Switch between light and dark" }));
    expect(useAppStore.getState().theme).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    fireEvent.click(screen.getByRole("button", { name: "L (large text)" }));
    expect(screen.getByRole("button", { name: "L (large text)" })).toHaveAttribute("aria-pressed", "true");
    expect(container.querySelector(".term")).toHaveAttribute("data-term-density", "l");
  });

  it("switches pages with Alt+digit and cycles windows with F6", () => {
    renderTerminal();
    act(() => { fireEvent.keyDown(window, { key: "¡", code: "Digit5", altKey: true }); });
    expect(screen.getByRole("tab", { name: /Market/ })).toHaveAttribute("aria-selected", "true");
    act(() => { fireEvent.keyDown(window, { key: "F6" }); });
    const focus = useTerminalStore.getState().pages.market.focus;
    expect(useTerminalStore.getState().pages.market.wins.find((win) => win.uid === focus)?.fn).toBe("CAL");
  });
});

describe("v3 tokens (D2)", () => {
  // jsdom computes declared custom properties but neither resolves var() nor
  // inherits; resolved values are checked in the browser by the e2e spec.
  const TOKENS = ["--bg", "--panel", "--line-2", "--fg", "--muted", "--accent", "--up", "--down", "--g-red", "--g-blue", "--font-ui", "--font-mono", "--r", "--text", "--border", "--raised", "--chip-border", "--text-muted", "--mono"];
  function computed(theme: "dark" | "light"): Record<string, string> {
    // The terminal applies the shared app theme to <html data-theme>.
    useAppStore.setState({ theme });
    const { container } = renderTerminal();
    expect(document.documentElement.dataset.theme).toBe(theme);
    const style = getComputedStyle(container.querySelector(".term")!);
    return Object.fromEntries(TOKENS.map((name) => [name, style.getPropertyValue(name).trim()]));
  }

  it("computes the v3 dark palette and Geist fonts on .term and re-points classic names", () => {
    expect(computed("dark")).toEqual({
      "--bg": "#0B0D10", "--panel": "#121519", "--line-2": "rgba(255,255,255,.11)", "--fg": "#E7EAF0", "--muted": "#8E96A4",
      "--accent": "#6E8BFF", "--up": "#3FCF8E", "--down": "#F2706A", "--g-red": "#F2706A", "--g-blue": "#4FB3F6",
      "--font-ui": '"Geist", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
      "--font-mono": '"Geist Mono", ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace', "--r": "10px",
      "--text": "var(--fg)", "--border": "var(--line-2)", "--raised": "var(--panel-2)", "--chip-border": "var(--accent-line)",
      "--text-muted": "var(--muted)", "--mono": "var(--font-mono)",
    });
  });

  it("computes the tuned light palette under data-theme=light", () => {
    expect(computed("light")).toMatchObject({
      "--bg": "#F3F4F7", "--panel": "#FFFFFF", "--fg": "#0E1420", "--muted": "#646D7C", "--accent": "#4A5FE0",
      "--up": "#0E7A4C", "--down": "#C0362D", "--g-red": "#D9453B", "--text": "var(--fg)",
    });
  });
});
