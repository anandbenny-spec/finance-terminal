// Target size (WCAG 2.2 SC 2.5.8, #437): the footer's links and the top bar's wordmark are at least 24 × 24 px.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Footer } from "@/components/shell/Footer";
import { TopBar } from "@/components/shell/TopBar";
import { readWeb } from "@/tests/css";

describe("tap targets (#437)", () => {
  it("gives every footer link a 24 px minimum in both directions", () => {
    const markup = renderToStaticMarkup(<Footer />);
    const links = markup.match(/<a [^>]*>/g) ?? [];
    expect(links.length).toBe(5);
    for (const link of links) {
      expect(link).toContain("min-h-6");
      expect(link).toContain("min-w-6");
    }
  });

  it("gives the wordmark a 24 px minimum in both directions, so it stays 24 × 24 with only the square shown", () => {
    const markup = renderToStaticMarkup(<TopBar />);
    const wordmark = (markup.match(/<a [^>]*href="\/"[^>]*>/) ?? [""])[0];
    const classes = (/class="([^"]*)"/.exec(wordmark) ?? ["", ""])[1].split(/\s+/);
    expect(classes).toContain("min-h-6");
    expect(classes).toContain("min-w-6");
    expect(classes).not.toContain("min-w-0");
  });

  it("hides the wordmark's text below 360 px for a visitor and below 390 px only with the admin badge", () => {
    const css = readWeb("app/globals.css").replace(/\/\*[\s\S]*?\*\//g, "");
    const rules = [...css.matchAll(/@media \(width < (\d+)px\)\s*\{\s*([^{]+)\{/g)]
      .filter(([, , selector]) => selector.includes(".topbar-wordmark-name"))
      .map(([, width, selector]) => [width, selector.trim()]);
    expect(rules).toEqual([
      ["360", ".topbar-wordmark-name"],
      ["390", "header:has([data-admin-badge]) .topbar-wordmark-name"],
    ]);
  });

  it("adds the owner's part of the name only from 480 px, where the whole name fits beside the search button and the badge", () => {
    const css = readWeb("app/globals.css").replace(/\/\*[\s\S]*?\*\//g, "");
    const rules = [...css.matchAll(/@media \(width < (\d+)px\)\s*\{\s*([^{]+)\{/g)]
      .filter(([, , selector]) => selector.includes(".topbar-wordmark-owner"))
      .map(([, width, selector]) => [width, selector.trim()]);
    expect(rules).toEqual([["480", ".topbar-wordmark-owner"]]);
  });
});
