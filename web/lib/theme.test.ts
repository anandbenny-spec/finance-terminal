// Theme choice: dark by default, remembered in the browser, dark again when storage is blocked.
import { describe, expect, it, vi } from "vitest";
import {
  DEFAULT_THEME,
  THEME_BOOT_SCRIPT,
  THEME_CHROME_SCRIPT,
  THEME_KEY,
  applyTheme,
  readStoredTheme,
  setTheme,
  syncThemeChrome,
  themeOn,
  toggleTheme,
  writeStoredTheme,
  type ThemeRoot,
  type ThemeStore,
} from "./theme";
import { readWeb } from "../tests/css";

function memoryStore(initial: Record<string, string> = {}): ThemeStore & { data: Record<string, string> } {
  const data = { ...initial };
  return {
    data,
    getItem: (key) => (key in data ? data[key] : null),
    setItem: (key, value) => {
      data[key] = value;
    },
  };
}

function blockedStore(): ThemeStore {
  return {
    getItem: () => {
      throw new Error("blocked");
    },
    setItem: () => {
      throw new Error("blocked");
    },
  };
}

function fakeRoot(classes: string[] = ["dark"]): ThemeRoot & { classes: Set<string> } {
  const set = new Set(classes);
  return {
    classes: set,
    classList: {
      add: (token) => {
        set.add(token);
      },
      remove: (token) => {
        set.delete(token);
      },
      contains: (token) => set.has(token),
    },
    style: { colorScheme: "dark" },
  };
}

describe("the default theme", () => {
  it("is dark when nothing is stored", () => {
    expect(DEFAULT_THEME).toBe("dark");
    expect(readStoredTheme(memoryStore())).toBe("dark");
    expect(readStoredTheme(null)).toBe("dark");
  });

  it("stays dark when the stored value is not light", () => {
    expect(readStoredTheme(memoryStore({ [THEME_KEY]: "dark" }))).toBe("dark");
    expect(readStoredTheme(memoryStore({ [THEME_KEY]: "sepia" }))).toBe("dark");
  });
});

describe("the remembered choice", () => {
  it("reads a stored light choice and writes it back", () => {
    const store = memoryStore();
    writeStoredTheme(store, "light");
    expect(store.data[THEME_KEY]).toBe("light");
    expect(readStoredTheme(store)).toBe("light");
    writeStoredTheme(store, "dark");
    expect(readStoredTheme(store)).toBe("dark");
  });

  it("puts light on the root: light class, no dark class, color-scheme light", () => {
    const root = fakeRoot();
    applyTheme("light", root);
    expect(root.classes.has("light")).toBe(true);
    expect(root.classes.has("dark")).toBe(false);
    expect(root.style.colorScheme).toBe("light");
    expect(themeOn(root)).toBe("light");
  });

  it("puts dark back: dark class, no light class, color-scheme dark", () => {
    const root = fakeRoot(["light"]);
    applyTheme("dark", root);
    expect(root.classes.has("dark")).toBe(true);
    expect(root.classes.has("light")).toBe(false);
    expect(root.style.colorScheme).toBe("dark");
  });
});

describe("blocked storage", () => {
  it("reads as dark and never throws", () => {
    expect(readStoredTheme(blockedStore())).toBe("dark");
    expect(() => writeStoredTheme(blockedStore(), "light")).not.toThrow();
    expect(() => writeStoredTheme(null, "light")).not.toThrow();
  });

  it("still switches the page for this visit", () => {
    const root = fakeRoot();
    setTheme("light", root, blockedStore());
    expect(themeOn(root)).toBe("light");
  });
});

describe("the boot script", () => {
  it("reads the same key, applies light before paint, and stays dark when storage throws", () => {
    expect(THEME_BOOT_SCRIPT).toContain(`localStorage.getItem("${THEME_KEY}")`);
    expect(THEME_BOOT_SCRIPT).toContain('t==="light"');
    expect(THEME_BOOT_SCRIPT).toContain('classList.add("light")');
    expect(THEME_BOOT_SCRIPT).toContain('classList.remove("dark")');
    expect(THEME_BOOT_SCRIPT).toContain("catch(e)");
    expect(THEME_BOOT_SCRIPT).not.toContain("prefers-color-scheme");
  });

  it("syncs the browser theme colour from --canvas", () => {
    expect(THEME_CHROME_SCRIPT).toContain("--canvas");
    expect(THEME_CHROME_SCRIPT).toContain('meta[name="theme-color"]');
    expect(THEME_CHROME_SCRIPT).toContain('meta[name="color-scheme"]');
  });

  it("is what the layout runs, without reading cookies or headers", () => {
    const layout = readWeb("app/layout.tsx");
    expect(layout).toContain("THEME_BOOT_SCRIPT");
    expect(layout).toContain("__html: THEME_CHROME_SCRIPT");
    expect(layout).not.toMatch(/themeColor|colorScheme/);
    expect(layout).not.toMatch(/cookies\(|headers\(/);
  });
});

describe("theme chrome", () => {
  it("writes the canvas token into the theme-color meta", () => {
    const root = fakeRoot(["light"]);
    const metas: Record<string, { content: string; setAttribute(name: string, value: string): void }> = {
      'meta[name="theme-color"]': {
        content: "",
        setAttribute(_n, value) {
          this.content = value;
        },
      },
      'meta[name="color-scheme"]': {
        content: "dark",
        setAttribute(_n, value) {
          this.content = value;
        },
      },
    };
    syncThemeChrome({
      documentElement: root,
      querySelector: (selector) => metas[selector] ?? null,
      querySelectorAll: (selector) => (metas[selector] ? [metas[selector]] : []),
      defaultView: { getComputedStyle: () => ({ getPropertyValue: (name) => (name === "--canvas" ? "#ffffff" : "") }) },
    });
    expect(metas['meta[name="theme-color"]'].content).toBe("#ffffff");
    expect(metas['meta[name="color-scheme"]'].content).toBe("light");
    expect(root.style.colorScheme).toBe("light");
  });

  it("leaves exactly one theme-color and one color-scheme tag", () => {
    const root = fakeRoot(["light"]);
    const make = (name: string, content: string) => {
      const node = {
        name,
        content,
        setAttribute(attr: string, value: string) {
          if (attr === "content") this.content = value;
        },
        parentNode: { removeChild() {} },
        remove() {
          const list = tags[name];
          const i = list.indexOf(node);
          if (i >= 0) list.splice(i, 1);
        },
      };
      return node;
    };
    const tags: Record<string, ReturnType<typeof make>[]> = {
      "theme-color": [make("theme-color", "#fff"), make("theme-color", "#000000")],
      "color-scheme": [make("color-scheme", "light"), make("color-scheme", "dark")],
    };
    syncThemeChrome({
      documentElement: root,
      querySelector: (selector) => {
        const name = selector.includes("theme-color") ? "theme-color" : "color-scheme";
        return tags[name][0] ?? null;
      },
      querySelectorAll: (selector) => {
        const name = selector.includes("theme-color") ? "theme-color" : "color-scheme";
        return tags[name];
      },
      defaultView: { getComputedStyle: () => ({ getPropertyValue: (n) => (n === "--canvas" ? "#ffffff" : "") }) },
    });
    expect(tags["theme-color"]).toHaveLength(1);
    expect(tags["color-scheme"]).toHaveLength(1);
    expect(tags["theme-color"][0].content).toBe("#ffffff");
    expect(tags["color-scheme"][0].content).toBe("light");
  });
});

describe("toggleTheme, the switch's click", () => {
  function click(start: string[], stored: Record<string, string> = {}) {
    const root = fakeRoot(start);
    const store = memoryStore(stored);
    const events: string[] = [];
    vi.stubGlobal("document", { documentElement: root, querySelector: () => null, querySelectorAll: () => [] });
    vi.stubGlobal("localStorage", store);
    vi.stubGlobal("window", { dispatchEvent: (event: Event) => events.push(event.type) });
    try {
      toggleTheme();
    } finally {
      vi.unstubAllGlobals();
    }
    return { root, store, events };
  }

  it("turns dark into light, stores light and fires ft-theme once", () => {
    const { root, store, events } = click(["dark"]);
    expect(themeOn(root)).toBe("light");
    expect(root.classes.has("dark")).toBe(false);
    expect(root.style.colorScheme).toBe("light");
    expect(store.data[THEME_KEY]).toBe("light");
    expect(events).toEqual(["ft-theme"]);
  });

  it("turns light into dark, stores dark and fires ft-theme once", () => {
    const { root, store, events } = click(["light"], { [THEME_KEY]: "light" });
    expect(themeOn(root)).toBe("dark");
    expect(root.classes.has("light")).toBe(false);
    expect(root.style.colorScheme).toBe("dark");
    expect(store.data[THEME_KEY]).toBe("dark");
    expect(events).toEqual(["ft-theme"]);
  });

  it("reads the theme from the root, not from storage", () => {
    const { root, store } = click(["dark"], { [THEME_KEY]: "light" });
    expect(themeOn(root)).toBe("light");
    expect(store.data[THEME_KEY]).toBe("light");
  });
});

describe("setTheme's event", () => {
  it("fires ft-theme on window so charts and the switch can follow", () => {
    const seen: string[] = [];
    const previous = globalThis.window;
    Object.defineProperty(globalThis, "window", {
      configurable: true,
      value: { dispatchEvent: (event: Event) => seen.push(event.type) },
    });
    try {
      setTheme("light", fakeRoot(), memoryStore());
      expect(seen).toEqual(["ft-theme"]);
    } finally {
      Object.defineProperty(globalThis, "window", { configurable: true, value: previous });
    }
  });
});
