// What a visitor gets from a build with no prepared Calls pages (#620; Anand, 23 Dec 2026). An ordinary build, which is what
// every merge makes, renders them as before; a build made for prepared pages never does, whatever settings it is missing.
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { proxy } from "./proxy";

const visit = (path: string, headers = {}) => proxy(new NextRequest(`https://site.example${path}`, { headers }));
const paths = ["/earnings", "/companies/tcs/calls", "/companies/tcs/calls/q1-fy27"];

beforeEach(() => {
  vi.spyOn(console, "info").mockImplementation(() => {});
  vi.spyOn(console, "warn").mockImplementation(() => {});
  for (const name of ["CALLS_PREPARED", "CALLS_PRIVATE_RENDERER", "CALLS_BUILD_ID", "CALLS_READER_DATABASE_URL"]) vi.stubEnv(name, undefined);
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("the Calls proxy", () => {
  it.each(paths)("lets an ordinary build render %s", async (path) => {
    expect((await visit(path)).headers.get("x-middleware-next")).toBe("1");
    expect((await visit(path, { rsc: "1" })).headers.get("x-middleware-next")).toBe("1");
  });

  it("isn't switched on by runtime settings alone", async () => {
    vi.stubEnv("CALLS_BUILD_ID", "left-behind");
    vi.stubEnv("CALLS_READER_DATABASE_URL", "postgresql://calls620_reader:pw@example.com:5432/postgres");
    expect((await visit(paths[0])).headers.get("x-middleware-next")).toBe("1");
  });

  it.each(paths)("withholds %s on a prepared build whose settings are missing", async (path) => {
    vi.stubEnv("CALLS_PREPARED", "1");
    const response = await visit(path);
    expect(response.status).toBe(503);
    expect(response.headers.get("cache-control")).toContain("no-store");
    expect(response.headers.get("x-middleware-next")).toBeNull();
  });

  it.each(paths)("answers a visit to %s with a small static page, and navigation with a plain line", async (path) => {
    vi.stubEnv("CALLS_PREPARED", "1");
    const page = await visit(path);
    expect(page.status).toBe(503);
    expect(page.headers.get("content-type")).toBe("text/html; charset=utf-8");
    expect(page.headers.get("cache-control")).toContain("no-store");
    const html = await page.text();
    expect(html).toContain("<h1>Anand's Finance Terminal</h1>");
    expect(html).toContain("This page is being updated. Please try again in a few minutes.");
    expect(html).toContain('<a href="/">Home</a>');
    expect(html).toContain("Informational only, not investment advice.");
    const company = /^\/companies\/([a-z0-9-]+)\/calls/.exec(path)?.[1];
    if (company) expect(html).toContain(`<a href="/companies/${company}">Company overview</a>`);
    else expect(html).not.toContain("Company overview");
    const links = [...html.matchAll(/href="([^"]*)"/g)].map((match) => match[1]);
    expect(links).toEqual(company ? ["/", `/companies/${company}`] : ["/"]);      // no stylesheet, script or other fetch
    expect(html).not.toContain("<script");

    for (const headers of [{ rsc: "1" }, { rsc: "1", "next-router-segment-prefetch": "/_tree" }]) {
      const navigation = await visit(path, headers);
      expect(navigation.status).toBe(503);
      expect(navigation.headers.get("content-type")).toBe("text/plain; charset=utf-8");
      expect(await navigation.text()).toBe("Prepared page temporarily unavailable");
    }
  });

  it("withholds rather than connecting to the wrong project", async () => {
    vi.stubEnv("CALLS_PREPARED", "1");
    vi.stubEnv("CALLS_BUILD_ID", "build");
    vi.stubEnv("VERCEL_ENV", "production");
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://dnfulsczzpedutbmaxao.supabase.co");
    const dsn = new URL("postgresql://calls_reader@db.dnfulsczzpedutbmaxao.supabase.co:5432/postgres");
    dsn.password = "not-for-logs";
    vi.stubEnv("CALLS_READER_DATABASE_URL", dsn.href);
    expect((await visit(paths[0])).status).toBe(503);
    const logged = JSON.stringify(vi.mocked(console.warn).mock.calls);
    expect(logged).toContain("invalid connection");
    expect(logged).not.toContain("not-for-logs");
  });

  it("lets the worker's private renderer through", async () => {
    vi.stubEnv("CALLS_PREPARED", "1");
    vi.stubEnv("CALLS_PRIVATE_RENDERER", "1");
    expect((await visit(paths[0])).headers.get("x-middleware-next")).toBe("1");
  });
});
