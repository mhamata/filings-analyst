// The watchlist rows hold two real buttons side by side, a pick and a
// remove, so no interactive control nests inside another and both are
// reachable from the keyboard.
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/api/queries", () => {
  const idle = () => ({ data: undefined, isError: false, isLoading: false, dataUpdatedAt: 0 });
  return {
    useIngested: () => ({ data: ["AAPL"], isError: false, isLoading: false, dataUpdatedAt: 0 }),
    useCompany: () => ({ data: { name: "Apple Inc." }, isError: false, isLoading: false, dataUpdatedAt: 0 }),
    useFilings: idle,
    useFeed: idle,
  };
});

import { Navigator } from "../src/features/console/Navigator";
import { useAppStore } from "../src/state/store";

beforeEach(() => {
  useAppStore.setState({ ticker: "AAPL", watchlist: ["AAPL", "MSFT"] });
});

afterEach(cleanup);

describe("Navigator watchlist", () => {
  it("picks a symbol with a real button and marks the console symbol as current", () => {
    render(<Navigator />);
    const apple = screen.getByRole("button", { name: "Show AAPL in the console" });
    const microsoft = screen.getByRole("button", { name: "Show MSFT in the console" });
    expect(apple.tagName).toBe("BUTTON");
    expect(apple).toHaveAttribute("aria-current", "true");
    expect(microsoft).not.toHaveAttribute("aria-current");
    expect(apple).toHaveTextContent("Apple");

    fireEvent.click(microsoft);
    expect(useAppStore.getState().ticker).toBe("MSFT");
    expect(screen.getByRole("button", { name: "Show MSFT in the console" })).toHaveAttribute("aria-current", "true");
  });

  it("removes a symbol with the sibling button without changing the console symbol", () => {
    render(<Navigator />);
    fireEvent.click(screen.getByRole("button", { name: "Remove MSFT from the watchlist" }));
    expect(useAppStore.getState().watchlist).toEqual(["AAPL"]);
    expect(useAppStore.getState().ticker).toBe("AAPL");
  });

  it("nests no interactive control inside another", () => {
    render(<Navigator />);
    expect(document.querySelectorAll("[role='button']")).toHaveLength(0);
    for (const button of screen.getAllByRole("button")) {
      expect(button.querySelector("button, a, [role='button'], [tabindex]")).toBeNull();
      expect(button.parentElement?.closest("button, a, [role='button']")).toBeNull();
    }
  });
});
