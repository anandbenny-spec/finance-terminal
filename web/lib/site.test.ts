import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import unavailable from "./calls-delivery/unavailable.json";
import { pageTitle, SITE_NAME, siteOrigin } from "./site";

describe("siteOrigin (#86: the preview image's absolute URL)", () => {
  it("uses the production domain on a production build", () => {
    expect(siteOrigin({ VERCEL_ENV: "production", VERCEL_PROJECT_PRODUCTION_URL: "example.vercel.app", VERCEL_URL: "x-abc.vercel.app" }).origin).toBe(
      "https://example.vercel.app",
    );
  });
  it("uses the deployment's own host on a preview", () => {
    expect(siteOrigin({ VERCEL_ENV: "preview", VERCEL_PROJECT_PRODUCTION_URL: "example.vercel.app", VERCEL_URL: "x-abc.vercel.app" }).origin).toBe(
      "https://x-abc.vercel.app",
    );
  });
  it("tolerates a scheme or trailing slash in the value", () => {
    expect(siteOrigin({ VERCEL_ENV: "production", VERCEL_PROJECT_PRODUCTION_URL: "https://example.vercel.app/" }).origin).toBe("https://example.vercel.app");
  });
  it("falls back to localhost when Vercel's variables are absent", () => {
    expect(siteOrigin({}).origin).toBe("http://localhost:3000");
    expect(siteOrigin({ PORT: "4000" }).origin).toBe("http://localhost:4000");
  });
});

describe("the site's name (renamed 28 Dec 2026)", () => {
  const web = fileURLToPath(new URL("..", import.meta.url));
  const sources = (dir: string): string[] =>
    readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
      const path = join(dir, e.name);
      if (e.isDirectory()) return sources(path);
      return /\.tsx?$/.test(e.name) && !e.name.includes(".test.") ? [path] : [];
    });

  it("is Anand's Finance Terminal, in tab titles too", () => {
    expect(SITE_NAME).toBe("Anand's Finance Terminal");
    expect(pageTitle("Screener")).toBe("Screener · Anand's Finance Terminal");
  });

  it("is typed only in lib/site.ts, so no page can keep an old name", () => {
    const typed = ["app", "components", "lib"]
      .flatMap((d) => sources(join(web, d)))
      .filter((path) => relative(web, path) !== join("lib", "site.ts"))
      .filter((path) => /Finance Terminal/.test(readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\/|^\s*\/\/.*$/gm, "")))
      .map((path) => relative(web, path));
    expect(typed).toEqual([]);
  });

  it("is on the \"being updated\" page, which can't import it", () => {
    expect(unavailable.page.split(SITE_NAME)).toHaveLength(3);
  });
});
