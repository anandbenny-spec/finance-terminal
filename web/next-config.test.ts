// Security headers (#367, R4; Review 02a F1-05): next.config.ts sends four headers on every route and keeps the favicon
// rewrite. No Content-Security-Policy (it needs nonces; Review 02a I-5, after 18 Nov).
import { afterEach, describe, expect, it, vi } from "vitest";
import nextConfig from "./next.config";

const EXPECTED = {
  "x-frame-options": "DENY",
  "x-content-type-options": "nosniff",
  "referrer-policy": "strict-origin-when-cross-origin",
  "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
};

/** Next's own matcher isn't typed, so this one knows only the catch-all `/:path*` (Next's docs: it matches every path, `/`
 * included) and fails loudly on any other pattern, so a changed rule can't pass by accident. */
function matches(source: string, path: string): boolean {
  if (source !== "/:path*") throw new Error(`This test understands only the catch-all source, not ${source}`);
  return path.startsWith("/");
}

async function headersFor(path: string): Promise<Record<string, string>> {
  const rules = await nextConfig.headers!();
  const found: Record<string, string> = {};
  for (const rule of rules) {
    if (!matches(rule.source, path)) continue;
    for (const h of rule.headers) found[h.key.toLowerCase()] = h.value; // a later rule overrides an earlier one (Next's docs)
  }
  return found;
}

describe("next.config headers()", () => {
  it.each(["/", "/screener", "/admin", "/companies/tcs", "/feed.xml", "/opengraph-image"])("sends the four headers for %s", async (path) => {
    expect(await headersFor(path)).toEqual(EXPECTED);
  });
  it("has one rule for every route, so a new page is covered without an edit", async () => {
    const rules = await nextConfig.headers!();
    expect(rules).toHaveLength(1);
    expect(rules[0].source).toBe("/:path*");
  });
  it("denies framing outright and adds no Content-Security-Policy", async () => {
    const found = await headersFor("/admin");
    expect(found["x-frame-options"]).toBe("DENY");
    expect(Object.keys(found)).not.toContain("content-security-policy");
    expect(Object.keys(found)).not.toContain("content-security-policy-report-only");
  });
  it("keeps the favicon rewrite", async () => {
    expect(await nextConfig.rewrites!()).toEqual([{ source: "/favicon.ico", destination: "/icon" }]);
  });
});

// Policy Day's bank moved from `?bank=` to the path on 12 Nov 2026 so the page can be prerendered
// (lib/policy/policyday.ts). A link shared before then must still reach the bank it named.
describe("next.config redirects()", () => {
  it("sends an old ?bank= link to the bank's own page, temporarily, and nothing else on that path", async () => {
    const policyDay = (await nextConfig.redirects!()).filter((r) => r.source === "/workspace/policy-day");
    expect(policyDay).toEqual([
      { source: "/workspace/policy-day", has: [{ type: "query", key: "bank", value: "fed" }], destination: "/workspace/policy-day/fed", permanent: false },
      { source: "/workspace/policy-day", has: [{ type: "query", key: "bank", value: "rbi" }], destination: "/workspace/policy-day/rbi", permanent: false },
    ]);
  });
  it("lands on the paths the page links to", async () => {
    const { policyDayHref } = await import("./lib/policy/policyday");
    const destinations = (await nextConfig.redirects!()).filter((r) => r.source === "/workspace/policy-day").map((r) => r.destination);
    expect(destinations).toEqual([policyDayHref("Fed"), policyDayHref("RBI")]);
  });
});

// The company page's tab and view moved from `?tab=`, `?basis=`, `?window=` and `?call=` to the path on 12 Nov 2026
// (lib/equity/company.ts `companyHref`; R05-9b). Next's own matcher isn't importable here, so this one knows only the one
// source these rules use (`/companies/:slug`) and the `has` query values as anchored regular expressions with named groups,
// and fails loudly on anything else. The first rule that matches wins, as in Next.
async function companyRedirect(path: string, query: Record<string, string>): Promise<string | null> {
  const slug = path.match(/^\/companies\/([^/]+)$/)?.[1];
  for (const rule of await nextConfig.redirects!()) {
    if (rule.source === "/workspace/policy-day" || rule.source.startsWith("/policy/")) continue;
    if (rule.source !== "/companies/:slug") throw new Error(`This test understands only /companies/:slug, not ${rule.source}`);
    if (!slug) continue;
    const groups: Record<string, string> = { slug };
    let all = true;
    for (const h of rule.has ?? []) {
      if (h.type !== "query" || h.value === undefined) throw new Error("This test understands only query conditions with a value");
      const m = (query[h.key] ?? "").match(new RegExp(`^(?:${h.value})$`));
      if (!m) {
        all = false;
        break;
      }
      Object.assign(groups, m.groups);
    }
    if (all) return rule.destination.replace(/:(\w+)/g, (_, key) => groups[key] ?? `:${key}`);
  }
  return null;
}

describe("next.config redirects() for the company page's old query links", () => {
  it.each([
    ["financials", "/companies/tcs/financials"],
    ["valuation", "/companies/tcs/valuation"],
    ["rate-decisions", "/companies/tcs/rate-decisions"],
    ["calls", "/companies/tcs/calls"],
  ])("sends ?tab=%s to %s", async (tab, to) => {
    expect(await companyRedirect("/companies/tcs", { tab })).toBe(to);
  });
  it("sends each tab's view to the view's path", async () => {
    expect(await companyRedirect("/companies/tcs", { tab: "financials", basis: "standalone" })).toBe("/companies/tcs/financials/standalone");
    expect(await companyRedirect("/companies/tcs", { tab: "rate-decisions", window: "d5" })).toBe("/companies/tcs/rate-decisions/d5");
    expect(await companyRedirect("/companies/tcs", { tab: "calls", call: "q2-fy27" })).toBe("/companies/tcs/calls/q2-fy27");
  });
  it("sends a view's old parameter on another tab, or a value the tab doesn't take, to the plain tab", async () => {
    expect(await companyRedirect("/companies/tcs", { tab: "valuation", basis: "standalone" })).toBe("/companies/tcs/valuation");
    expect(await companyRedirect("/companies/tcs", { tab: "financials", basis: "consolidated" })).toBe("/companies/tcs/financials");
    expect(await companyRedirect("/companies/tcs", { tab: "rate-decisions", window: "d1" })).toBe("/companies/tcs/rate-decisions");
    expect(await companyRedirect("/companies/tcs", { tab: "calls", call: "../x" })).toBe("/companies/tcs/calls");
  });
  it("leaves a link with no tab, `overview` or a tab that isn't one alone: the Overview ignores the query, and a redirect to itself would loop", async () => {
    expect(await companyRedirect("/companies/tcs", {})).toBeNull();
    expect(await companyRedirect("/companies/tcs", { basis: "standalone" })).toBeNull();
    expect(await companyRedirect("/companies/tcs", { tab: "overview" })).toBeNull();
    expect(await companyRedirect("/companies/tcs", { tab: "nonsense" })).toBeNull();
    expect(await companyRedirect("/companies/tcs/valuation", { tab: "valuation" })).toBeNull();
  });
  it("is temporary, and lands on the addresses the page links to", async () => {
    const { companyHref } = await import("./lib/equity/company");
    const rules = (await nextConfig.redirects!()).filter((r) => r.source === "/companies/:slug");
    expect(rules).toHaveLength(4);
    for (const r of rules) expect(r.permanent).toBe(false);
    expect(await companyRedirect("/companies/tcs", { tab: "calls", call: "q1-fy27" })).toBe(companyHref("tcs", "calls", "q1-fy27"));
    expect(await companyRedirect("/companies/tcs", { tab: "financials", basis: "standalone" })).toBe(companyHref("tcs", "financials", "standalone"));
  });
});

// A meeting's tab and the Governor's statement moved from `?tab=` and `?doc=governor` to the path on 12 Nov 2026
// (lib/policy/decisions.ts `meetingTabHref`; R05-9a). This matcher knows only the two source shapes these rules use
// (`/policy/rbi/:date(re)` and `/policy/:bank(fed|rbi)/:date(re)`) and the `has` query values as anchored regular expressions,
// and fails loudly on anything else. The first rule that matches wins, as in Next.
async function meetingRedirect(path: string, query: Record<string, string>): Promise<string | null> {
  for (const rule of await nextConfig.redirects!()) {
    if (!rule.source.startsWith("/policy/")) continue;
    const names: string[] = [];
    const pattern = rule.source.replace(/:(\w+)\(([^)]*(?:\([^)]*\))?[^)]*)\)/g, (_, name: string, re: string) => {
      names.push(name);
      return `(${re.replace(/\\\\/g, "\\")})`;
    });
    if (/:\w/.test(pattern)) throw new Error(`This test understands only named groups with a pattern, not ${rule.source}`);
    const hit = path.match(new RegExp(`^${pattern}$`));
    if (!hit) continue;
    const groups: Record<string, string> = {};
    names.forEach((n, i) => (groups[n] = hit[i + 1]));
    let all = true;
    for (const h of rule.has ?? []) {
      if (h.type !== "query" || h.value === undefined) throw new Error("This test understands only query conditions with a value");
      const m = (query[h.key] ?? "").match(new RegExp(`^(?:${h.value})$`));
      if (!m) {
        all = false;
        break;
      }
      Object.assign(groups, m.groups);
    }
    if (all) return rule.destination.replace(/:(\w+)/g, (_, key) => groups[key] ?? `:${key}`);
  }
  return null;
}

describe("next.config redirects() for a meeting page's old query links", () => {
  it.each(["changes", "statement", "minutes", "press", "reaction"])("sends ?tab=%s on either bank to the tab's path", async (tab) => {
    expect(await meetingRedirect("/policy/fed/2026-10-28", { tab })).toBe(`/policy/fed/2026-10-28/${tab}`);
    expect(await meetingRedirect("/policy/rbi/2026-10-07", { tab })).toBe(`/policy/rbi/2026-10-07/${tab}`);
  });
  it("sends the RBI's ?tab=statement&doc=governor to the Governor's statement, and the Fed's to its plain statement", async () => {
    expect(await meetingRedirect("/policy/rbi/2026-10-07", { tab: "statement", doc: "governor" })).toBe("/policy/rbi/2026-10-07/statement/governor");
    expect(await meetingRedirect("/policy/fed/2026-10-28", { tab: "statement", doc: "governor" })).toBe("/policy/fed/2026-10-28/statement");
    expect(await meetingRedirect("/policy/rbi/2026-10-07", { tab: "statement", doc: "other" })).toBe("/policy/rbi/2026-10-07/statement");
  });
  it("leaves a link with no tab, `overview`, a tab that isn't one, or a path that isn't a meeting date alone", async () => {
    expect(await meetingRedirect("/policy/fed/2026-10-28", {})).toBeNull();
    expect(await meetingRedirect("/policy/fed/2026-10-28", { doc: "governor" })).toBeNull();
    expect(await meetingRedirect("/policy/rbi/2026-10-07", { tab: "overview" })).toBeNull();
    expect(await meetingRedirect("/policy/rbi/2026-10-07", { tab: "nonsense" })).toBeNull();
    expect(await meetingRedirect("/policy/fed/latest", { tab: "changes" })).toBeNull(); // the /latest route sends the reader on
    expect(await meetingRedirect("/policy/fed/2026-10-28/changes", { tab: "changes" })).toBeNull();
  });
  it("is temporary, and lands on the addresses the page links to", async () => {
    const { meetingTabHref } = await import("./lib/policy/decisions");
    const rules = (await nextConfig.redirects!()).filter((r) => r.source.startsWith("/policy/"));
    expect(rules).toHaveLength(2);
    for (const r of rules) expect(r.permanent).toBe(false);
    expect(await meetingRedirect("/policy/fed/2026-10-28", { tab: "minutes" })).toBe(meetingTabHref("Fed", "2026-10-28", "minutes"));
    expect(await meetingRedirect("/policy/rbi/2026-10-07", { tab: "statement", doc: "governor" })).toBe(meetingTabHref("RBI", "2026-10-07", "statement", { doc: "governor" }));
  });
});

describe("prepared Calls builds (#620)", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });
  const commit = "7cc96b3b21cff66ec80f9b83b2c3ea6bd6313618";
  async function build(id: string | undefined, sha: string | undefined) {
    vi.resetModules();
    vi.stubEnv("CALLS_BUILD_ID", id);
    vi.stubEnv("VERCEL_GIT_COMMIT_SHA", sha);
    const { default: config } = await import("./next.config");
    return { prepared: config.env!.CALLS_PREPARED, proxyUrls: config.skipProxyUrlNormalize, id: await config.generateBuildId!() };
  }
  const ordinary = { prepared: "", proxyUrls: false, id: null };

  it("makes an ordinary build when no Calls build is asked for, as every merge does", async () => {
    expect(await build(undefined, commit)).toEqual(ordinary);
  });
  it("ignores a build ID left behind from another commit", async () => {
    expect(await build("calls-0000000000000000000000000000000000000000-1", commit)).toEqual(ordinary);
  });
  it("makes a prepared build for its own commit, on Vercel or off it", async () => {
    const id = `calls-${commit}-1`;
    expect(await build(id, commit)).toEqual({ prepared: "1", proxyUrls: true, id });
    expect(await build(id, undefined)).toEqual({ prepared: "1", proxyUrls: true, id });
  });
});
