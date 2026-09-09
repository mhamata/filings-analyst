// The shell's tab semantics: a tablist holds tabs only, each evidence tab
// names the panel it controls, and the mobile pane buttons say which one is
// pressed. The data hooks are stubbed; only the shell's structure is under test.
import { fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/api/queries", () => {
  const idle = () => ({ data: undefined, isError: false, isLoading: false, dataUpdatedAt: 0 });
  const list = () => ({ data: [], isError: false, isLoading: false, dataUpdatedAt: 0 });
  return {
    useRuntime: idle,
    useSymbols: list,
    useIngested: list,
    useCompany: idle,
    useOverview: idle,
    useMetricSeries: idle,
    useFilings: idle,
    useFeed: idle,
    useQuote: idle,
    useHistory: idle,
    useStats: idle,
  };
});

// Watchlist reads have their own tested query contract; this suite isolates shell behavior.
vi.mock("../src/features/watchlist/useWatchlist", () => ({
  useWatchlist: (symbols: string[]) => ({ selected: symbols, isLoading: false, isError: false, refetch: vi.fn() }),
  useWatchlistFeed: () => ({ isLoading: false, isError: false, refetch: vi.fn() }),
}));

import App from "../src/App";
import { useChatStore } from "../src/state/chat";
import { useAppStore } from "../src/state/store";

beforeEach(() => {
  useChatStore.getState().reset();
  useAppStore.setState({ evidenceOpen: true, settingsOpen: false, helpOpen: false, workTab: "ask", theme: "dark" });
});

describe("workspace shell", () => {
  it("keeps the Hide button and New conversation outside the tablists", () => {
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><App /></QueryClientProvider>);
    const evidenceTabs = screen.getByRole("tablist", { name: "Evidence pane" });
    expect(within(evidenceTabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["Company", "Evidence", "Notes & pins", "Reader"]);
    expect(within(evidenceTabs).queryByRole("button", { name: "Hide" })).toBeNull();
    expect(screen.getByRole("button", { name: "Hide" })).toBeInTheDocument();

    const workTabs = screen.getByRole("tablist", { name: "Workbench" });
    // Source tools extend the workbench; surrounding actions stay outside it.
    expect(within(workTabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["Ask", "Search", "Document", "Report", "Financials", "Calendar", "Changes", "Chart", "Grid"]);
    expect(within(workTabs).queryByRole("button", { name: "New conversation" })).toBeNull();
    expect(screen.getByRole("button", { name: "New conversation" })).toBeInTheDocument();
  });

  it("names the panel each evidence tab controls and switches it", () => {
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><App /></QueryClientProvider>);
    const company = screen.getByRole("tab", { name: "Company" });
    expect(company).toHaveAttribute("aria-selected", "true");
    expect(company).toHaveAttribute("aria-controls", "etab-panel-company");
    // The workbench has its own tabpanel now (Ask or Report); name the evidence one.
    expect(screen.getByRole("tabpanel", { name: "Company" })).toHaveAttribute("aria-labelledby", company.id);

    fireEvent.click(screen.getByRole("tab", { name: "Evidence" }));
    const panel = screen.getByRole("tabpanel", { name: "Evidence" });
    expect(panel).toHaveAttribute("id", "etab-panel-evidence");
    expect(panel).toHaveAttribute("aria-labelledby", "etab-evidence");
    expect(screen.getByRole("tab", { name: "Evidence" })).toHaveAttribute("aria-selected", "true");
    expect(within(panel).getByRole("region", { name: "Evidence" })).toBeInTheDocument();
  });

  it("marks the current mobile pane as pressed", () => {
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><App /></QueryClientProvider>);
    expect(screen.getByRole("button", { name: "Workbench" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Evidence" })).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(screen.getByRole("button", { name: "Evidence" }));
    expect(screen.getByRole("button", { name: "Evidence" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Workbench" })).toHaveAttribute("aria-pressed", "false");
  });

  it("activates and focuses workbench tabs with arrows, Home and End", () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><App /></QueryClientProvider>);
    const tabs = within(screen.getByRole("tablist", { name: "Workbench" })).getAllByRole("tab");
    tabs[0].focus();
    fireEvent.keyDown(tabs[0], { key: "ArrowRight" });
    expect([document.activeElement, useAppStore.getState().workTab]).toEqual([tabs[1], "search"]);
    expect(tabs.filter((tab) => tab.tabIndex === 0)).toEqual([tabs[1]]);
    fireEvent.keyDown(tabs[1], { key: "End" });
    expect([document.activeElement, useAppStore.getState().workTab]).toEqual([tabs[8], "grid"]);
    fireEvent.keyDown(tabs[8], { key: "ArrowRight" });
    expect(document.activeElement).toBe(tabs[0]);
    fireEvent.keyDown(tabs[0], { key: "ArrowLeft" });
    expect(document.activeElement).toBe(tabs[8]);
    fireEvent.keyDown(tabs[8], { key: "Home" });
    expect([document.activeElement, useAppStore.getState().workTab]).toEqual([tabs[0], "ask"]);
  });

  it("moves evidence tab focus in displayed order with one sequential Tab stop", () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><App /></QueryClientProvider>);
    const tabs = within(screen.getByRole("tablist", { name: "Evidence pane" })).getAllByRole("tab");
    tabs[0].focus();
    fireEvent.keyDown(tabs[0], { key: "ArrowRight" });
    expect([document.activeElement, useChatStore.getState().etab]).toEqual([tabs[1], "evidence"]);
    expect(tabs.filter((tab) => tab.tabIndex === 0)).toEqual([tabs[1]]);
    fireEvent.keyDown(tabs[1], { key: "End" });
    expect([document.activeElement, useChatStore.getState().etab]).toEqual([tabs[3], "document"]);
    fireEvent.keyDown(tabs[3], { key: "Home" });
    expect(document.activeElement).toBe(tabs[0]);
    fireEvent.keyDown(tabs[0], { key: "ArrowLeft" });
    expect(document.activeElement).toBe(tabs[3]);
  });

  it("suppresses background workspace and command-bar shortcuts until the modal closes", () => {
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><App /></QueryClientProvider>);
    const opener = screen.getByRole("button", { name: "Settings" });
    opener.focus();
    fireEvent.click(opener);
    const close = screen.getByRole("button", { name: "Close settings" });
    ["T", "D", "E", "N", "2", "?", "/"].forEach((key) => fireEvent.keyDown(close, { key, shiftKey: key === "N" }));
    fireEvent.keyDown(close, { key: "k", ctrlKey: true });
    fireEvent.keyDown(close, { key: "k", metaKey: true });
    expect([useAppStore.getState().theme, useAppStore.getState().workTab, useAppStore.getState().evidenceOpen, useAppStore.getState().helpOpen]).toEqual(["dark", "ask", true, false]);
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(close, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.activeElement).toBe(opener);
    fireEvent.keyDown(opener, { key: "/" });
    expect(document.activeElement).toBe(screen.getByRole("combobox", { name: "Search companies by ticker or name" }));
  });
});
