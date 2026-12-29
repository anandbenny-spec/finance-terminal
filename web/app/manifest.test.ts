// The installable app: Chrome's install criteria, the icons' real pixel sizes, and no offline caching.
import { readdirSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { GET as icon192 } from "./app-icon-192.png/route";
import { GET as icon512 } from "./app-icon-512.png/route";
import manifest from "./manifest";

describe("web app manifest", () => {
  const m = manifest();

  it("has what Chrome needs to install the site", () => {
    expect(m.name).toBe("Anand's Finance Terminal");
    expect(m.short_name).toBe("Terminal");
    expect(m.start_url).toBe("/");
    expect(m.display).toBe("standalone");
    expect(m.prefer_related_applications).toBeUndefined();
    for (const sizes of ["192x192", "512x512"]) {
      for (const purpose of ["any", "maskable"]) {
        expect(m.icons).toContainEqual(expect.objectContaining({ sizes, purpose, type: "image/png" }));
      }
    }
  });

  it.each([
    [192, icon192],
    [512, icon512],
  ])("serves a real %i px PNG", async (side, get) => {
    const res = await get();
    expect(res.headers.get("content-type")).toBe("image/png");
    const png = Buffer.from(await res.arrayBuffer());
    // A PNG's width and height are the two numbers at bytes 16 and 20.
    expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([side, side]);
  });

  // Replaces "registers no service worker" (Anand asked for phone alerts, 30 Dec 2026). What that test protected still holds.
  it("keeps nothing for offline use: one service worker, for the admin's alerts, that never answers a page request", () => {
    const root = new URL("../", import.meta.url);
    const sources = ["app", "components", "lib"].flatMap((dir) =>
      readdirSync(new URL(`${dir}/`, root), { recursive: true, encoding: "utf8" })
        .filter((f) => /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f))
        .map((f) => `${dir}/${f}`),
    );
    expect(sources.filter((f) => /serviceWorker/.test(readFileSync(new URL(f, root), "utf8")))).toEqual(["lib/admin/phone-alerts.ts"]);
    expect(readdirSync(new URL("public/", root))).toEqual(["sw.js"]);
    const worker = readFileSync(new URL("public/sw.js", root), "utf8");
    expect([...worker.matchAll(/addEventListener\("(\w+)"/g)].map((m) => m[1])).toEqual(["push", "notificationclick"]);
    expect(worker).not.toMatch(/\bfetch\b|\bcaches\b|indexedDB|importScripts|\bon(fetch|install|activate)\b/);
  });
});
