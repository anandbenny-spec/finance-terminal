// The installable app: Chrome's install criteria, the icons' real pixel sizes, and no offline caching.
import { existsSync, readdirSync, readFileSync } from "node:fs";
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

  it("registers no service worker, so nothing is kept for offline use", () => {
    const root = new URL("../", import.meta.url);
    const sources = ["app", "components", "lib"].flatMap((dir) =>
      readdirSync(new URL(`${dir}/`, root), { recursive: true, encoding: "utf8" })
        .filter((f) => /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f))
        .map((f) => new URL(`${dir}/${f}`, root)),
    );
    expect(sources.filter((f) => /serviceWorker/.test(readFileSync(f, "utf8")))).toEqual([]);
    expect(existsSync(new URL("public/sw.js", root))).toBe(false);
  });
});
