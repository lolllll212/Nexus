import { useCallback, useEffect, useState } from "react";
import { log } from '../lib/logs';

export type ThemeMode = "light" | "dark" | "system";
export type AccentId = "coral" | "violet" | "ocean" | "moss" | "amber";
export type Density = "comfortable" | "compact";

export interface Appearance {
  theme: ThemeMode;
  accent: AccentId;
  density: Density;
  motion: boolean;
  glass: boolean;
}

export const DEFAULT_APPEARANCE: Appearance = {
  theme: "light",
  accent: "coral",
  density: "comfortable",
  motion: true,
  glass: true,
};

export const ACCENTS: {
  id: AccentId;
  label: string;
  swatch: string;
  soft: string;
  deep: string;
}[] = [
  { id: "coral", label: "Ember", swatch: "#ea5830", soft: "#fbe8df", deep: "#c94319" },
  { id: "violet", label: "Iris", swatch: "#7c5cf0", soft: "#ede8fd", deep: "#6447d8" },
  { id: "ocean", label: "Tide", swatch: "#1f7fa8", soft: "#e2f1f7", deep: "#176783" },
  { id: "moss", label: "Moss", swatch: "#3f8b68", soft: "#e5f2eb", deep: "#2f7353" },
  { id: "amber", label: "Honey", swatch: "#cf8a1d", soft: "#faf0da", deep: "#ad6f12" },
];

const THEME_KEY = "nexus.chat.appearance.v1";

function readAppearance(): Appearance {
  try {
    const raw = window.localStorage.getItem(THEME_KEY);
    if (!raw) return DEFAULT_APPEARANCE;
    const parsed = JSON.parse(raw) as Partial<Appearance>;
    return {
      theme:
        parsed.theme === "dark" || parsed.theme === "system" ? parsed.theme : "light",
      accent: ACCENTS.some((accent) => accent.id === parsed.accent)
        ? (parsed.accent as AccentId)
        : "coral",
      density: parsed.density === "compact" ? "compact" : "comfortable",
      motion: parsed.motion !== false,
      glass: parsed.glass !== false,
    };
  } catch {
    return DEFAULT_APPEARANCE;
  }
}

function systemPrefersDark() {
  return typeof window !== "undefined" && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export function useAppearance() {
  const [appearance, setAppearance] = useState<Appearance>(readAppearance);
  const [systemDark, setSystemDark] = useState(systemPrefersDark);

  useEffect(() => {
    const query = window.matchMedia("(prefers-color-scheme: dark)");
    const listener = (event: MediaQueryListEvent) => setSystemDark(event.matches);
    query.addEventListener("change", listener);
    return () => query.removeEventListener("change", listener);
  }, []);

  const resolvedTheme: "light" | "dark" =
    appearance.theme === "system" ? (systemDark ? "dark" : "light") : appearance.theme;

  useEffect(() => {
    const root = document.documentElement;
    root.dataset.theme = resolvedTheme;
    root.dataset.accent = appearance.accent;
    root.dataset.density = appearance.density;
    root.dataset.motion = appearance.motion ? "on" : "off";
    root.dataset.glass = appearance.glass ? "on" : "off";
    root.style.colorScheme = resolvedTheme;
    root.classList.add("theme-transition");
    const timer = window.setTimeout(() => root.classList.remove("theme-transition"), 420);
    try {
      window.localStorage.setItem(THEME_KEY, JSON.stringify(appearance));
    } catch {
      // Appearance is a convenience; storage may be unavailable.
    }
    return () => window.clearTimeout(timer);
  }, [appearance, resolvedTheme]);

  const setTheme = useCallback((theme: ThemeMode) => {
    setAppearance((current) => ({ ...current, theme }));
    log.info("ui", "Theme changed", `mode=${theme}`);
  }, []);

  const setAccent = useCallback((accent: AccentId) => {
    setAppearance((current) => ({ ...current, accent }));
    log.info("ui", "Accent changed", `accent=${accent}`);
  }, []);

  const setDensity = useCallback((density: Density) => {
    setAppearance((current) => ({ ...current, density }));
    log.debug("ui", "Density changed", `density=${density}`);
  }, []);

  const setMotion = useCallback((motion: boolean) => {
    setAppearance((current) => ({ ...current, motion }));
    log.info("ui", `Motion ${motion ? "enabled" : "reduced"}`);
  }, []);

  const setGlass = useCallback((glass: boolean) => {
    setAppearance((current) => ({ ...current, glass }));
    log.debug("ui", `Glass surfaces ${glass ? "enabled" : "disabled"}`);
  }, []);

  const toggleTheme = useCallback(() => {
    setAppearance((current) => {
      const currentlyDark =
        current.theme === "system" ? systemDark : current.theme === "dark";
      const next: ThemeMode = currentlyDark ? "light" : "dark";
      log.info("ui", "Theme toggled", `mode=${next}`);
      return { ...current, theme: next };
    });
  }, [systemDark]);

  return {
    appearance,
    resolvedTheme,
    setTheme,
    setAccent,
    setDensity,
    setMotion,
    setGlass,
    toggleTheme,
  };
}
