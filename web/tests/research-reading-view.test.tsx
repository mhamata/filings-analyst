import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ResearchReadingView } from "../src/features/research/ResearchReadingView";

afterEach(cleanup);

describe("expanded research inspection", () => {
  it("opens outside the narrow pane and returns keyboard focus to its opener", () => {
    const { container } = render(<ResearchReadingView title="Exact release" buttonLabel="Read in expanded view"><p>Retained text</p></ResearchReadingView>);
    const opener = screen.getByRole("button", { name: "Read in expanded view" });
    opener.focus(); fireEvent.click(opener);
    const dialog = screen.getByRole("dialog", { name: "Exact release" });
    expect(container.contains(dialog)).toBe(false);
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close reading view" }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("does not inspect a source until its own reading action is selected", () => {
    const read = vi.fn();
    render(<ResearchReadingView title="Frozen source" buttonLabel="Open frozen source"><button type="button" onClick={read}>Read original</button></ResearchReadingView>);
    fireEvent.click(screen.getByRole("button", { name: "Open frozen source" }));
    expect(read).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Read original" }));
    expect(read).toHaveBeenCalledTimes(1);
  });

  it("removes the inspection and restores the workspace when its selected review disappears", () => {
    const { container, unmount } = render(<ResearchReadingView title="Old selection" buttonLabel="Inspect"><p>Old retained source</p></ResearchReadingView>);
    fireEvent.click(screen.getByRole("button", { name: "Inspect" }));
    expect(container.hasAttribute("inert")).toBe(true);
    unmount();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(container.hasAttribute("inert")).toBe(false);
  });
});
