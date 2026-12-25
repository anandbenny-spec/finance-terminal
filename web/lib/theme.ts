// Theme choice: dark is the default for every visitor, whatever the system setting. Light is applied only
// when the visitor has stored that choice. Storage can be blocked: every read and write is guarded, and a
// failure leaves the site dark. The boot script (THEME_BOOT_SCRIPT) runs before first paint so a stored
// light choice never flashes dark. Pages stay prerendered: the layout never reads cookies or headers.

export const THEME_KEY = "ft.theme";
export const THEME_EVENT = "ft-theme";
export type Theme = "dark" | "light";
export const DEFAULT_THEME: Theme = "dark";

/** The part of Storage the theme uses: localStorage in the browser, a stand-in in tests. */
export type ThemeStore = Pick<Storage, "getItem" | "setItem">;

/** localStorage, or null where there is none or the browser refuses access to it. */
export function themeStorage(): ThemeStore | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

/** The stored choice, or dark when nothing is stored, the value is unknown, or storage throws. */
export function readStoredTheme(store: ThemeStore | null): Theme {
  if (!store) return DEFAULT_THEME;
  try {
    return store.getItem(THEME_KEY) === "light" ? "light" : DEFAULT_THEME;
  } catch {
    return DEFAULT_THEME;
  }
}

/** Remembers the choice. A blocked or full store is ignored: the page still switches for this visit. */
export function writeStoredTheme(store: ThemeStore | null, theme: Theme): void {
  if (!store) return;
  try {
    store.setItem(THEME_KEY, theme);
  } catch {
    // blocked or full storage: this visit still uses the choice
  }
}

export type ThemeRoot = {
  classList: { add(token: string): void; remove(token: string): void; contains(token: string): boolean };
  style: { colorScheme: string };
};

/** Puts the theme on <html>: `dark` for shadcn's class variant, `light` for the palette, color-scheme for the browser. */
export function applyTheme(theme: Theme, root: ThemeRoot): void {
  if (theme === "light") {
    root.classList.add("light");
    root.classList.remove("dark");
    root.style.colorScheme = "light";
  } else {
    root.classList.add("dark");
    root.classList.remove("light");
    root.style.colorScheme = "dark";
  }
}

/** The theme currently on <html>, dark when the light class is absent. */
export function themeOn(root: { classList: { contains(token: string): boolean } }): Theme {
  return root.classList.contains("light") ? "light" : DEFAULT_THEME;
}

type ChromeMeta = {
  setAttribute(name: string, value: string): void;
  remove?: () => void;
  parentNode?: { removeChild(node: ChromeMeta): unknown } | null;
};

type ChromeDocument = {
  documentElement: ThemeRoot;
  querySelector(selector: string): ChromeMeta | null;
  querySelectorAll?(selector: string): ArrayLike<ChromeMeta>;
  createElement?(tag: string): ChromeMeta;
  head?: { appendChild(node: ChromeMeta): void };
  defaultView?: { getComputedStyle(elt: never): { getPropertyValue(name: string): string } } | null;
};

function metas(doc: ChromeDocument, selector: string): ChromeMeta[] {
  if (doc.querySelectorAll) return Array.from(doc.querySelectorAll(selector));
  const one = doc.querySelector(selector);
  return one ? [one] : [];
}

/** Leaves exactly one meta of this name, with `value`, creating it when missing and removing any extra copy. */
function keepOneMeta(doc: ChromeDocument, name: string, value: string): void {
  const selector = `meta[name="${name}"]`;
  let nodes = metas(doc, selector);
  if (nodes.length === 0 && doc.createElement && doc.head) {
    const created = doc.createElement("meta");
    created.setAttribute("name", name);
    doc.head.appendChild(created);
    nodes = [created];
  }
  if (nodes[0]) nodes[0].setAttribute("content", value);
  for (const extra of nodes.slice(1)) {
    if (extra.parentNode) extra.remove?.();
  }
}

/** Browser theme-colour and color-scheme metas follow the canvas token of the active palette. */
export function syncThemeChrome(doc: ChromeDocument): void {
  const root = doc.documentElement;
  const theme = themeOn(root);
  root.style.colorScheme = theme;
  const view = doc.defaultView;
  const canvas = view?.getComputedStyle(root as never).getPropertyValue("--canvas").trim() ?? "";
  if (canvas) keepOneMeta(doc, "theme-color", canvas);
  keepOneMeta(doc, "color-scheme", theme);
}

/** Applies a choice, remembers it when storage allows, updates chrome, and tells charts to recolour. */
export function setTheme(theme: Theme, root: ThemeRoot, store: ThemeStore | null, doc?: ChromeDocument | Document): void {
  applyTheme(theme, root);
  writeStoredTheme(store, theme);
  if (doc) {
    try {
      syncThemeChrome(doc as ChromeDocument);
    } catch {
      // the address-bar colour is cosmetic: the page still switches
    }
  }
  if (typeof window !== "undefined") window.dispatchEvent(new Event(THEME_EVENT));
}

/** The switch's click: reads the theme on <html> and applies the other one. Takes no arguments, so it can be the
 *  onClick handler itself (React's event is ignored). */
export function toggleTheme(): void {
  const root = document.documentElement;
  setTheme(themeOn(root) === "light" ? "dark" : "light", root, themeStorage(), document);
}

// Runs in <head> before first paint. Dark is already on <html> from the server; this only switches to light
// when storage holds that choice. A throw (blocked storage) leaves the default. Colours stay in CSS.
export const THEME_BOOT_SCRIPT =
  `(function(){try{var t=localStorage.getItem("${THEME_KEY}");if(t==="light"){var r=document.documentElement;r.classList.add("light");r.classList.remove("dark");r.style.colorScheme="light";}}catch(e){}})();`;

// After stylesheets: the address-bar colour follows --canvas of the palette the boot script chose.
// One tag of each name: extras are removed if a previous copy is still in the head.
export const THEME_CHROME_SCRIPT =
  `(function(){try{var r=document.documentElement;var light=r.classList.contains("light");r.style.colorScheme=light?"light":"dark";var c=getComputedStyle(r).getPropertyValue("--canvas").trim();function keep(list,n,v){var m=list[0];if(!m){m=document.createElement("meta");m.setAttribute("name",n);document.head.appendChild(m);}m.setAttribute("content",v);for(var i=1;i<list.length;i++)if(list[i].parentNode)list[i].parentNode.removeChild(list[i]);}if(c)keep(document.querySelectorAll('meta[name="theme-color"]'),"theme-color",c);keep(document.querySelectorAll('meta[name="color-scheme"]'),"color-scheme",light?"light":"dark");}catch(e){}})();`;
