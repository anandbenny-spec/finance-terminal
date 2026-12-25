"use client";

// The theme switch in the top bar: a 32 px icon button, keyboard operable, with an accessible name that
// names the action. Dark is the default; the boot script in the layout applies a stored light choice
// before first paint. This control re-applies after React's Strict Mode remount (which can reset <html>)
// and writes the choice back to storage when the visitor uses it.
import { Moon, Sun } from "lucide-react";
import { useLayoutEffect, useSyncExternalStore } from "react";
import {
  THEME_EVENT,
  applyTheme,
  readStoredTheme,
  setTheme,
  themeOn,
  themeStorage,
  type Theme,
} from "@/lib/theme";

function subscribe(onStoreChange: () => void): () => void {
  window.addEventListener(THEME_EVENT, onStoreChange);
  return () => window.removeEventListener(THEME_EVENT, onStoreChange);
}

function currentTheme(): Theme {
  return themeOn(document.documentElement);
}

function serverTheme(): Theme {
  return "dark";
}

export function ThemeSwitch() {
  const theme = useSyncExternalStore(subscribe, currentTheme, serverTheme);

  useLayoutEffect(() => {
    applyTheme(readStoredTheme(themeStorage()), document.documentElement);
    window.dispatchEvent(new Event(THEME_EVENT));
  }, []);

  const light = theme === "light";
  const label = light ? "Switch to dark theme" : "Switch to light theme";

  return (
    <button
      type="button"
      aria-label={label}
      className="grid size-8 shrink-0 place-items-center rounded-md text-ink-1 hover:bg-raised"
      onClick={() => {
        const next: Theme = light ? "dark" : "light";
        setTheme(next, document.documentElement, themeStorage(), document);
      }}
    >
      {light ? <Moon aria-hidden className="size-4" /> : <Sun aria-hidden className="size-4" />}
    </button>
  );
}
