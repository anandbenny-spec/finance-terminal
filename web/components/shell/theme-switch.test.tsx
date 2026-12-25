// The theme switch: a named button in the top bar, dark by default in the server HTML.
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ThemeSwitch } from "@/components/shell/ThemeSwitch";
import { TopBar } from "@/components/shell/TopBar";
import { TooltipProvider } from "@/components/ui/tooltip";

const html = (node: ReactNode) => renderToStaticMarkup(<TooltipProvider>{node}</TooltipProvider>);

describe("ThemeSwitch", () => {
  it("is a button with an accessible name for the default dark theme", () => {
    const out = html(<ThemeSwitch />);
    expect(out).toMatch(/<button[^>]*type="button"/);
    expect(out).toContain('aria-label="Switch to light theme"');
    expect(out).toContain("size-8");
  });

  it("sits in the top bar", () => {
    const out = html(<TopBar />);
    expect(out).toContain('aria-label="Switch to light theme"');
  });

  it("calls setTheme from its click handler", async () => {
    const { readFileSync } = await import("node:fs");
    const { join } = await import("node:path");
    const src = readFileSync(join(new URL("../../", import.meta.url).pathname, "components/shell/ThemeSwitch.tsx"), "utf8");
    const click = /onClick=\{\(\) => \{([\s\S]*?)\}\}/.exec(src);
    expect(click, "the switch has a click handler").not.toBeNull();
    expect(click![1]).toContain("setTheme(");
  });
});

describe("overlays stay a dark scrim in both themes", () => {
  it("dims the menu drawer and the guided tour with --overlay, not --canvas", async () => {
    const { readFileSync } = await import("node:fs");
    const { join } = await import("node:path");
    const web = new URL("../../", import.meta.url).pathname;
    const sheet = readFileSync(join(web, "components/ui/sheet.tsx"), "utf8");
    const tour = readFileSync(join(web, "components/shell/GuidedTour.tsx"), "utf8");
    expect(sheet).toContain("bg-overlay/80");
    expect(sheet).not.toContain("bg-canvas/");
    expect(tour).toContain("bg-overlay/70");
    expect(tour).not.toContain("bg-canvas/");
  });
});
