// The shell's tab semantics: a tablist holds tabs only, each evidence tab
// names the panel it controls, and the mobile pane buttons say which one is
// pressed. The data hooks are stubbed; only the shell's structure is under test.
import { fireEvent, render, screen, within } from "@testing-library/react";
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

import App from "../src/App";
import { useChatStore } from "../src/state/chat";
import { useAppStore } from "../src/state/store";

beforeEach(() => {
  useChatStore.getState().reset();
  useAppStore.setState({ evidenceOpen: true, settingsOpen: false, helpOpen: false, workTab: "ask" });
});

describe("workspace shell", () => {
  it("keeps the Hide button and New conversation outside the tablists", () => {
    render(<App />);
    const evidenceTabs = screen.getByRole("tablist", { name: "Evidence pane" });
    expect(within(evidenceTabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["Company", "Evidence", "Notes & pins"]);
    expect(within(evidenceTabs).queryByRole("button", { name: "Hide" })).toBeNull();
    expect(screen.getByRole("button", { name: "Hide" })).toBeInTheDocument();

    const workTabs = screen.getByRole("tablist", { name: "Workbench" });
    // Source tools extend the workbench; surrounding actions stay outside it.
    expect(within(workTabs).getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["Ask", "Search", "Document", "Report", "Financials", "Calendar", "Changes", "Chart", "Grid"]);
    expect(within(workTabs).queryByRole("button", { name: "New conversation" })).toBeNull();
    expect(screen.getByRole("button", { name: "New conversation" })).toBeInTheDocument();
  });

  it("names the panel each evidence tab controls and switches it", () => {
    render(<App />);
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
    render(<App />);
    expect(screen.getByRole("button", { name: "Workbench" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Evidence" })).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(screen.getByRole("button", { name: "Evidence" }));
    expect(screen.getByRole("button", { name: "Evidence" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Workbench" })).toHaveAttribute("aria-pressed", "false");
  });
});
