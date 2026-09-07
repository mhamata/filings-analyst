// The settings drawer and the help overlay are modal dialogs: the first
// control takes focus when they open and the opener gets it back on close.
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { HelpOverlay } from "../src/features/settings/HelpOverlay";
import { KeyPanel } from "../src/features/settings/KeyPanel";
import { SettingsDrawer } from "../src/features/settings/SettingsDrawer";
import { useSettingsStore } from "../src/state/settings";

let opener: HTMLButtonElement;

beforeEach(() => {
  opener = document.createElement("button");
  opener.textContent = "opener";
  document.body.appendChild(opener);
  opener.focus();
});

afterEach(() => {
  opener.remove();
  useSettingsStore.getState().clearKey();
});

describe("settings drawer", () => {
  it("is modal, focuses its first control on open and returns focus on close", () => {
    const view = render(<SettingsDrawer open={false} onClose={() => {}} />);
    expect(document.activeElement).toBe(opener);

    view.rerender(<SettingsDrawer open onClose={() => {}} />);
    expect(screen.getByRole("dialog", { name: "Settings" })).toHaveAttribute("aria-modal", "true");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close settings" }));

    view.rerender(<SettingsDrawer open={false} onClose={() => {}} />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(document.activeElement).toBe(opener);
  });
});

describe("help overlay", () => {
  it("is modal, focuses its Close button on open and returns focus on close", () => {
    const view = render(<HelpOverlay open={false} onClose={() => {}} />);
    view.rerender(<HelpOverlay open onClose={() => {}} />);
    expect(screen.getByRole("dialog", { name: "Keyboard shortcuts" })).toHaveAttribute("aria-modal", "true");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close" }));

    view.rerender(<HelpOverlay open={false} onClose={() => {}} />);
    expect(document.activeElement).toBe(opener);
  });
});

describe("key panel", () => {
  it("says the key goes to OpenAI through this app's API and nowhere else", () => {
    useSettingsStore.getState().setKey("sk-proj-abcdefghijklmnopqrstuvwxyz");
    render(<KeyPanel />);
    expect(screen.getByText("Key sk-…wxyz is active for this tab and sent to OpenAI through this app's own API and nowhere else.")).toBeInTheDocument();
  });
});
