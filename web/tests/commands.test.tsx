import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

vi.mock("../src/api/queries", () => ({
  useSymbols: () => ({ data: [["AAPL", "Apple Inc."], ["MSFT", "Microsoft Corp."]], isLoading: false }),
  useIngested: () => ({ data: ["AAPL", "MSFT"] }),
}));

import { SymbolSearch } from "../src/features/symbols/SymbolSearch";
import { useAppStore } from "../src/state/store";
import { useChatStore } from "../src/state/chat";
import { useCalendarView } from "../src/features/calendar/viewState";
import { useDocumentStore } from "../src/features/documents/state";
import { useCompanyView } from "../src/features/console/state";
import { handleHotkey, type HotkeyActions } from "../src/lib/hotkeys";

beforeEach(() => {
  useAppStore.setState({ ticker: "MSFT", workTab: "ask" });
  useChatStore.getState().reset();
});

function enterCommand(text: string) {
  const input = screen.getByRole("combobox");
  fireEvent.change(input, { target: { value: text } });
  fireEvent.keyDown(input, { key: "Enter" });
}

it("opens the economic calendar without using a question", () => {
  render(<SymbolSearch />);
  enterCommand(">economic");
  expect([useAppStore.getState().workTab, useCalendarView.getState().kind, useChatStore.getState().questionsAsked]).toEqual(["calendar", "economic", 0]);
});

it("opens the selected company's exact requested Item instead of a different company", () => {
  render(<SymbolSearch />);
  enterCommand(">1a");
  expect(useDocumentStore.getState().target).toEqual({ ticker: "MSFT", form: "10-K", item: "1A" });
});

it("opens historical segment disclosures directly in the company pane", () => {
  render(<SymbolSearch />);
  enterCommand(">segments");
  expect([useCompanyView.getState().section, useChatStore.getState().etab, useChatStore.getState().mobile]).toEqual(["disclosures", "company", "evid"]);
  expect(useChatStore.getState().questionsAsked).toBe(0);
});

it("supports arrow selection in the command list", () => {
  render(<SymbolSearch />);
  const input = screen.getByRole("combobox");
  fireEvent.change(input, { target: { value: ">" } });
  fireEvent.keyDown(input, { key: "ArrowDown" });
  const selected = screen.getByRole("option", { selected: true });
  expect(selected).toHaveTextContent("Open Search");
  fireEvent.keyDown(input, { key: "Enter" });
  expect(useAppStore.getState().workTab).toBe("search");
});

it("does not turn an unknown command into a charged question", () => {
  const ask = vi.spyOn(useChatStore.getState(), "ask");
  render(<SymbolSearch />);
  enterCommand(">madeup");
  expect(ask).not.toHaveBeenCalled();
  ask.mockRestore();
});

it("sends an explicitly selected question through the regular answer path with company context", () => {
  const ask = vi.spyOn(useChatStore.getState(), "ask").mockResolvedValue(undefined);
  render(<SymbolSearch />);
  enterCommand("What changed in cash flow?");
  expect(ask).toHaveBeenCalledWith("What changed in cash flow?", { ticker: "MSFT" });
  ask.mockRestore();
});

it("still opens matching symbols through the same command input", () => {
  render(<SymbolSearch />);
  enterCommand("AAPL");
  expect(useAppStore.getState().ticker).toBe("AAPL");
});

const actions = (): HotkeyActions => ({ toggleEvidence: vi.fn(), toggleTheme: vi.fn(), toggleDensity: vi.fn(), newConversation: vi.fn(), stepEvidence: vi.fn(), toggleHelp: vi.fn(), escape: vi.fn(), selectWorkTab: vi.fn() });

it("numeric navigation selects the corresponding visible tab", () => {
  const handlers = actions();
  handleHotkey(new KeyboardEvent("keydown", { key: "9" }), handlers);
  expect(handlers.selectWorkTab).toHaveBeenCalledWith(8);
});

it("numeric typing and already handled dialog keys do not trigger global navigation", () => {
  const handlers = actions();
  const input = document.createElement("input");
  input.addEventListener("keydown", (event) => handleHotkey(event, handlers));
  input.dispatchEvent(new KeyboardEvent("keydown", { key: "3" }));
  const canceled = new KeyboardEvent("keydown", { key: "Escape", cancelable: true });
  canceled.preventDefault();
  handleHotkey(canceled, handlers);
  expect([handlers.selectWorkTab, handlers.escape].every((handler) => vi.mocked(handler!).mock.calls.length === 0)).toBe(true);
});
