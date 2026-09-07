// A console view is recorded a second after the symbol settles, at most once
// per symbol per minute, never on a demo runtime, and a failed call is
// swallowed.
import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../src/api/answers", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/api/answers")>();
  return { ...actual, recordConsoleView: vi.fn() };
});

import { recordConsoleView } from "../src/api/answers";
import { CONSOLE_VIEW_DEBOUNCE_MS, CONSOLE_VIEW_REPEAT_MS, resetConsoleViews, useConsoleView } from "../src/features/console/useConsoleView";

const record = vi.mocked(recordConsoleView);

function Harness({ ticker, enabled = true }: { ticker: string; enabled?: boolean }) {
  useConsoleView(ticker, enabled);
  return null;
}

const settle = () => act(() => vi.advanceTimersByTime(CONSOLE_VIEW_DEBOUNCE_MS));

beforeEach(() => {
  vi.useFakeTimers();
  resetConsoleViews();
  record.mockReset();
  record.mockResolvedValue({ recorded: true });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("useConsoleView", () => {
  it("records a view one second after the symbol settles, upper-cased", () => {
    render(<Harness ticker="aapl" />);
    act(() => vi.advanceTimersByTime(CONSOLE_VIEW_DEBOUNCE_MS - 1));
    expect(record).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(1));
    expect(record).toHaveBeenCalledTimes(1);
    expect(record).toHaveBeenCalledWith("AAPL");
  });

  it("records only the last stop when the symbol changes within the second", () => {
    const view = render(<Harness ticker="AAPL" />);
    act(() => vi.advanceTimersByTime(500));
    view.rerender(<Harness ticker="MSFT" />);
    settle();
    expect(record).toHaveBeenCalledTimes(1);
    expect(record).toHaveBeenCalledWith("MSFT");
  });

  it("records the same symbol at most once a minute", () => {
    const view = render(<Harness ticker="AAPL" />);
    settle();
    view.rerender(<Harness ticker="MSFT" />);
    settle();
    view.rerender(<Harness ticker="AAPL" />);
    settle();
    expect(record).toHaveBeenCalledTimes(2);

    act(() => vi.advanceTimersByTime(CONSOLE_VIEW_REPEAT_MS));
    view.rerender(<Harness ticker="MSFT" />);
    settle();
    view.rerender(<Harness ticker="AAPL" />);
    settle();
    expect(record).toHaveBeenCalledTimes(4);
    expect(record.mock.calls.map(([ticker]) => ticker)).toEqual(["AAPL", "MSFT", "MSFT", "AAPL"]);
  });

  it("records nothing while the runtime is synthetic, then records once it is live", () => {
    const view = render(<Harness ticker="AAPL" enabled={false} />);
    settle();
    expect(record).not.toHaveBeenCalled();
    view.rerender(<Harness ticker="AAPL" enabled />);
    settle();
    expect(record).toHaveBeenCalledWith("AAPL");
  });

  it("stops the pending view when the console unmounts", () => {
    const view = render(<Harness ticker="AAPL" />);
    view.unmount();
    settle();
    expect(record).not.toHaveBeenCalled();
  });

  it("swallows a failed call", async () => {
    record.mockRejectedValue(new Error("403"));
    render(<Harness ticker="AAPL" />);
    settle();
    await act(async () => {
      await Promise.resolve();
    });
    expect(record).toHaveBeenCalledTimes(1);
  });
});
