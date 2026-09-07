import { useEffect } from "react";
import { resolvedTheme, type Density, type Theme } from "../state/store";

export function useAppearance(theme: Theme, density: Density): void {
  useEffect(() => {
    document.documentElement.dataset.density = density;
  }, [density]);

  useEffect(() => {
    const root = document.documentElement;
    root.dataset.theme = resolvedTheme(theme);
    if (theme !== "system" || !window.matchMedia) return;
    const preference = window.matchMedia("(prefers-color-scheme: light)");
    const update = () => { root.dataset.theme = preference.matches ? "light" : "dark"; };
    update();
    // Only Follow system subscribes; a saved explicit theme stays unchanged.
    preference.addEventListener("change", update);
    return () => preference.removeEventListener("change", update);
  }, [theme]);
}
