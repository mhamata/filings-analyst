// The settings drawer and the help overlay are modal dialogs: the first
// control takes focus when they open and the opener gets it back on close.
import { useRef } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { HelpOverlay } from "../src/features/settings/HelpOverlay";
import { KeyPanel } from "../src/features/settings/KeyPanel";
import { SettingsDrawer } from "../src/features/settings/SettingsDrawer";
import { useSettingsStore } from "../src/state/settings";
import { hasActiveDialog, useDialogFocus } from "../src/features/settings/useDialogFocus";

let opener: HTMLButtonElement;

beforeEach(() => {
  opener = document.createElement("button");
  opener.textContent = "opener";
  document.body.appendChild(opener);
  opener.focus();
});

afterEach(() => {
  cleanup();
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

  it("wraps Tab and Shift+Tab across only the selected radio buttons", () => {
    render(<SettingsDrawer open onClose={() => {}} />);
    const first = screen.getByRole("button", { name: "Close settings" });
    fireEvent.keyDown(first, { key: "Tab", shiftKey: true });
    const last = screen.getByRole("radio", { name: "Comfortable density" });
    expect(document.activeElement).toBe(last);
    fireEvent.keyDown(last, { key: "Tab" });
    expect(document.activeElement).toBe(first);
  });

  it("makes background controls inert and redirects escaped focus inside", () => {
    const view = render(<SettingsDrawer open onClose={() => {}} />);
    expect(opener).toHaveAttribute("inert");
    opener.focus();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close settings" }));
    view.unmount();
    expect(opener).not.toHaveAttribute("inert");
    expect(document.activeElement).toBe(opener);
  });

  it("preserves an existing inert background attribute after closing", () => {
    opener.setAttribute("inert", "");
    const view = render(<SettingsDrawer open onClose={() => {}} />);
    view.unmount();
    expect(opener).toHaveAttribute("inert");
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

  it("closes only the top dialog on Escape and restores focus to the underlying one", () => {
    const settingsClose = vi.fn();
    const helpClose = vi.fn();
    const view = render(<><SettingsDrawer open onClose={settingsClose} /><HelpOverlay open={false} onClose={helpClose} /></>);
    const settingsButton = screen.getByRole("button", { name: "Close settings" });
    view.rerender(<><SettingsDrawer open onClose={settingsClose} /><HelpOverlay open onClose={helpClose} /></>);
    fireEvent.keyDown(screen.getByRole("button", { name: "Close" }), { key: "Escape" });
    expect([settingsClose.mock.calls.length, helpClose.mock.calls.length]).toEqual([0, 1]);
    view.rerender(<><SettingsDrawer open onClose={settingsClose} /><HelpOverlay open={false} onClose={helpClose} /></>);
    expect(document.activeElement).toBe(settingsButton);
    expect(opener).toHaveAttribute("inert");
    view.unmount();
    expect(hasActiveDialog()).toBe(false);
    expect(opener).not.toHaveAttribute("inert");
  });
});

function DisclosureDialog() {
  const root = useRef<HTMLDivElement>(null);
  useDialogFocus(true, root);
  return <div ref={root} role="dialog" aria-modal="true"><button>First</button><button disabled>Disabled</button><button hidden>Hidden</button><details><summary>More controls</summary><button>Closed detail control</button></details></div>;
}

it("wraps focus at a closed disclosure summary and skips hidden controls", () => {
  render(<DisclosureDialog />);
  const first = screen.getByRole("button", { name: "First" });
  const summary = screen.getByText("More controls");
  fireEvent.keyDown(first, { key: "Tab", shiftKey: true });
  expect(document.activeElement).toBe(summary);
  fireEvent.keyDown(summary, { key: "Tab" });
  expect(document.activeElement).toBe(first);
});

describe("key panel", () => {
  it("says the key goes to OpenAI through this app's API and nowhere else", () => {
    useSettingsStore.getState().setKey("sk-proj-abcdefghijklmnopqrstuvwxyz");
    render(<KeyPanel />);
    expect(screen.getByText("Key sk-…wxyz is active for this tab and sent to OpenAI through this app's own API and nowhere else.")).toBeInTheDocument();
  });
});
