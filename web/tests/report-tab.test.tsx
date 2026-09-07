// The Report tab lists the blueprints for the console symbol; Run asks the
// canned question through the conversation store and returns the workbench
// to the Ask tab. The peer card needs a second watchlist symbol.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const companyQuery = vi.hoisted(() => ({ value: { data: undefined as { ingested: boolean } | undefined, isError: false, isLoading: false, dataUpdatedAt: 0 } }));

vi.mock("../src/api/queries", () => {
  const idle = () => ({ data: undefined, isError: false, isLoading: false, dataUpdatedAt: 0 });
  const list = () => ({ data: [], isError: false, isLoading: false, dataUpdatedAt: 0 });
  return {
    useRuntime: idle,
    useSymbols: list,
    useIngested: list,
    useCompany: () => companyQuery.value,
    useOverview: idle,
    useMetricSeries: idle,
    useFilings: idle,
    useFeed: idle,
    useQuote: idle,
    useHistory: idle,
    useStats: idle,
  };
});

vi.mock("../src/features/watchlist/useWatchlist", () => ({
  useWatchlist: (symbols: string[]) => ({ selected: symbols, isLoading: false, isError: false, refetch: vi.fn() }),
  useWatchlistFeed: () => ({ isLoading: false, isError: false, refetch: vi.fn() }),
}));

import App from "../src/App";
import { BLUEPRINTS, ReportTab, blueprintCards, blueprintQuestion, peerFor } from "../src/features/report-tab/ReportTab";
import { useChatStore } from "../src/state/chat";
import { useAppStore } from "../src/state/store";

const originalAsk = useChatStore.getState().ask;
const ask = vi.fn<typeof originalAsk>().mockResolvedValue(undefined);

beforeEach(() => {
  useChatStore.getState().reset();
  useChatStore.setState({ ask });
  useAppStore.setState({ ticker: "AAPL", watchlist: ["AAPL", "MSFT", "NVDA"], workTab: "report", evidenceOpen: true, settingsOpen: false, helpOpen: false });
  companyQuery.value = { data: undefined, isError: false, isLoading: false, dataUpdatedAt: 0 };
  ask.mockClear();
});

afterEach(() => {
  cleanup();
  useChatStore.setState({ ask: originalAsk });
});

describe("blueprint questions", () => {
  it("names the next watchlist symbol as the peer, wrapping around", () => {
    expect(peerFor("AAPL", ["AAPL", "MSFT", "NVDA"])).toBe("MSFT");
    expect(peerFor("NVDA", ["AAPL", "MSFT", "NVDA"])).toBe("AAPL");
    expect(peerFor("TSLA", ["AAPL", "MSFT"])).toBe("AAPL");
    expect(peerFor("AAPL", ["AAPL"])).toBeNull();
    expect(peerFor("AAPL", [])).toBeNull();
  });

  it("asks each blueprint's question for the console symbol", () => {
    expect(blueprintQuestion("income", "AAPL", "MSFT")).toBe("Analyze AAPL's income statement");
    expect(blueprintQuestion("balance", "AAPL", "MSFT")).toBe("How strong is AAPL's balance sheet?");
    expect(blueprintQuestion("cash_flow", "AAPL", "MSFT")).toBe("Analyze AAPL's cash flow statement");
    expect(blueprintQuestion("review", "AAPL", "MSFT")).toBe("Run an analytical review of AAPL's filed statements");
    expect(blueprintQuestion("peer", "AAPL", "MSFT")).toBe("Compare AAPL with MSFT on growth, margins and cash");
    expect(blueprintQuestion("peer", "AAPL", null)).toBeNull();
    expect(blueprintQuestion("changes", "AAPL", "MSFT")).toBe("What changed in AAPL's risk factors between its two latest 10-Ks?");
  });

  it("leaves the peer card out when the watchlist holds no other symbol", () => {
    expect(blueprintCards("AAPL", ["AAPL", "MSFT"]).map((card) => card.key)).toEqual(BLUEPRINTS.map((blueprint) => blueprint.key));
    expect(blueprintCards("AAPL", ["AAPL"]).map((card) => card.key)).not.toContain("peer");
  });
});

describe("ReportTab", () => {
  it("renders a card per blueprint with the prototype's copy", () => {
    render(<ReportTab />);
    for (const blueprint of BLUEPRINTS) {
      expect(screen.getByText(blueprint.title)).toBeInTheDocument();
      expect(screen.getByText(blueprint.description)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: `Run ${blueprint.title}` })).toBeEnabled();
    }
    expect(screen.getByText(/Blueprints run on/)).toHaveTextContent("Blueprints run on AAPL. Each report is verified sentence by sentence");
  });

  it("asks the blueprint's question and returns to the Ask tab", () => {
    render(<ReportTab />);
    fireEvent.click(screen.getByRole("button", { name: "Run Statement analysis · balance sheet" }));
    expect(ask).toHaveBeenCalledWith("How strong is AAPL's balance sheet?");
    expect(useAppStore.getState().workTab).toBe("ask");
  });

  it("compares with the next watchlist symbol and omits the card without one", () => {
    const view = render(<ReportTab />);
    fireEvent.click(screen.getByRole("button", { name: "Run Peer comparison" }));
    expect(ask).toHaveBeenCalledWith("Compare AAPL with MSFT on growth, margins and cash");

    act(() => useAppStore.setState({ watchlist: ["AAPL"], workTab: "report" }));
    view.rerender(<ReportTab />);
    expect(screen.queryByRole("button", { name: "Run Peer comparison" })).toBeNull();
    expect(screen.getAllByRole("button", { name: /^Run / })).toHaveLength(BLUEPRINTS.length - 1);
  });

  it("notes a company that is not indexed and holds Run while an answer streams", () => {
    companyQuery.value = { data: { ingested: false }, isError: false, isLoading: false, dataUpdatedAt: 0 };
    useChatStore.setState({ streaming: true });
    render(<ReportTab />);
    expect(screen.getByText(/not indexed: pick an indexed company first/)).toBeInTheDocument();
    for (const button of screen.getAllByRole("button", { name: /^Run / })) expect(button).toBeDisabled();
  });
});

describe("workbench tabs", () => {
  it("opens the Report tab alongside Search, and Run switches back to Ask", () => {
    useAppStore.setState({ workTab: "ask" });
    render(<App />);
    const report = screen.getByRole("tab", { name: "Report" });
    expect(report).toBeEnabled();
    expect(screen.getByRole("tab", { name: "Search" })).toBeEnabled();
    expect(screen.getByRole("tab", { name: "Search" })).toHaveAttribute("aria-controls", "wtab-panel-search");
    expect(screen.getByRole("tabpanel", { name: "Ask" })).toContainElement(screen.getByRole("textbox", { name: "Ask a question" }));

    fireEvent.click(report);
    expect(report).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel", { name: "Report" })).toContainElement(screen.getByTestId("report-tab"));
    expect(screen.queryByRole("textbox", { name: "Ask a question" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Run What changed" }));
    expect(ask).toHaveBeenCalledWith("What changed in AAPL's risk factors between its two latest 10-Ks?");
    expect(screen.getByRole("tab", { name: "Ask" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel", { name: "Ask" })).toContainElement(screen.getByRole("textbox", { name: "Ask a question" }));
  });
});
