import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useAppearance } from "../src/theme/useAppearance";
import type { Theme } from "../src/state/store";

let light = false;
let listeners: Set<() => void>;

beforeEach(() => {
  light = false;
  listeners = new Set();
  const preference = {
    get matches() { return light; },
    addEventListener: (_event: string, listener: () => void) => listeners.add(listener),
    removeEventListener: (_event: string, listener: () => void) => listeners.delete(listener),
  };
  vi.stubGlobal("matchMedia", vi.fn(() => preference));
});
afterEach(() => vi.unstubAllGlobals());

function setSystemLight(next: boolean) {
  light = next;
  listeners.forEach((listener) => listener());
}

it("updates Follow system when the OS switches between light and dark", () => {
  renderHook(() => useAppearance("system", "comfortable"));
  expect(document.documentElement.dataset.theme).toBe("dark");
  setSystemLight(true);
  expect(document.documentElement.dataset.theme).toBe("light");
  setSystemLight(false);
  expect(document.documentElement.dataset.theme).toBe("dark");
});

it("keeps an explicit theme when the operating system changes", () => {
  renderHook(() => useAppearance("dark", "compact"));
  setSystemLight(true);
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(document.documentElement.dataset.density).toBe("compact");
});

it("removes the system listener when an explicit theme is chosen or the shell unmounts", () => {
  const view = renderHook(({ theme }: { theme: Theme }) => useAppearance(theme, "comfortable"), { initialProps: { theme: "system" as Theme } });
  view.rerender({ theme: "dark" });
  expect(listeners.size).toBe(0);
  setSystemLight(true);
  expect(document.documentElement.dataset.theme).toBe("dark");
  view.rerender({ theme: "system" });
  expect(document.documentElement.dataset.theme).toBe("light");
  view.unmount();
  expect(listeners.size).toBe(0);
});

it("uses the default dark appearance when system media queries are unavailable", () => {
  vi.stubGlobal("matchMedia", undefined);
  renderHook(() => useAppearance("system", "comfortable"));
  expect(document.documentElement.dataset.theme).toBe("dark");
});
