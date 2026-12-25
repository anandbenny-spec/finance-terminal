import type { NextConfig } from "next";
import path from "node:path";

// Prepared Calls pages (#620) are on only for a build made for them: one given a CALLS_BUILD_ID that names its commit.
// Vercel's own Git builds know their commit, so an ID left behind as a project variable can't switch a later merge on
// and answer 503 for pages nobody prepared. Such a build is an ordinary one (lib/calls-delivery/mode.ts).
const commit = process.env.VERCEL_GIT_COMMIT_SHA;
const preparedBuild = process.env.CALLS_BUILD_ID && (!commit || process.env.CALLS_BUILD_ID.includes(commit)) ? process.env.CALLS_BUILD_ID : null;

const nextConfig: NextConfig = {
  env: { CALLS_PREPARED: preparedBuild ? "1" : "" },
  // Flight headers and .rsc/segment paths must reach the prepared response reader.
  skipProxyUrlNormalize: preparedBuild !== null,
  generateBuildId: async () => preparedBuild,
  ...(process.env.CALLS_PRIVATE_RENDERER === "1" ? {
    cacheHandler: path.resolve("ops/calls-delivery/capture.cjs"),
    cacheHandlers: { default: path.resolve("ops/calls-delivery/fresh-cache.cjs") },
  } : {}),
  cacheComponents: true,
  partialPrefetching: true,
  // Cache profiles for every `'use cache'` read (#263, 3 Nov 2026). They refresh like the built-in `minutes` and `hours`
  // profiles (a request after `revalidate` is served the cached copy while a fresh one is built), but `expire` is a
  // year, not an hour or a day. On Vercel a page whose cached copy has expired is served from the build output of the
  // last deploy instead, so after a quiet hour the first visitor saw data as old as that deploy (days, once). The
  // route's expiry is the shortest of the reads it uses, so every read uses one of these; lib/queries/cache-profiles.test.ts
  // fails on a read that doesn't.
  //
  // `failedRead` is for a read that failed (#499, 13 Nov 2026), called in the failure branch after the read's own profile:
  // Next keeps the smallest `stale`, `revalidate` and `expire` of the calls a cached function makes, and a route keeps the
  // smallest of the reads it used. A failure is cached as a value (`{ ok: false }`, a held part), so on a no-expiry profile
  // it was served for a minute or an hour, and again to the next visitor however much later. With this one, the first
  // request 5 s after the failure starts a fresh render, and an unvisited failure is dropped after five minutes. 300 s is
  // the floor for both `stale` and `expire`: below it Next leaves the read out of the prerendered page or its shell
  // (node_modules/next/dist/docs/01-app/03-api-reference/04-functions/cacheLife.md, "Prerendering behavior"), which
  // would need a Suspense boundary. A build with no Data API keeps its read's own profile (re-reading can't heal it).
  cacheLife: {
    minutesNoExpire: { stale: 300, revalidate: 60, expire: 31_536_000 },
    hoursNoExpire: { stale: 300, revalidate: 3600, expire: 31_536_000 },
    failedRead: { stale: 300, revalidate: 5, expire: 300 },
  },
  // /favicon.ico answered 404; the icon route (app/icon.tsx) is the site's icon (1 Nov 2026, #228).
  async rewrites() {
    return [{ source: "/favicon.ico", destination: "/icon" }];
  },
  // Policy Day's bank moved from `?bank=` to the path on 12 Nov 2026 (lib/policy/policyday.ts), so the page can be
  // prerendered. Links shared before then still work: they are sent on to the bank's own page. Temporary (307), so a
  // browser never remembers it. The query string rides along, unused. web/next-config.test.ts covers this.
  //
  // The company page's tab and view moved from `?tab=`, `?basis=`, `?window=` and `?call=` to the path the same day
  // (lib/equity/company.ts `companyHref`; R05-9b). The first rule that matches wins, so the views come before the plain tab.
  // A `tab` that isn't one, or `overview`, needs no rule: /companies/:slug ignores its query and shows the Overview, and a
  // redirect to itself would loop. A named group in a `has` value is used in the destination (`:tab`, `:call`) and then
  // dropped from the query.
  //
  // A meeting's tab and the Governor's statement moved from `?tab=` and `?doc=governor` to the path the same day
  // (lib/policy/decisions.ts `meetingTabHref`; R05-9a). The date is matched as a date so /policy/fed/latest?tab=changes still
  // reaches its own route, which sends the reader on. The Governor's statement comes first (RBI only); `overview` and a `tab`
  // that isn't one need no rule: the bare date ignores its query and shows the Overview, and a redirect to itself would loop.
  async redirects() {
    const policyDay = ["fed", "rbi"].map((bank) => ({
      source: "/workspace/policy-day",
      has: [{ type: "query" as const, key: "bank", value: bank }],
      destination: `/workspace/policy-day/${bank}`,
      permanent: false,
    }));
    const company = (has: { key: string; value: string }[], destination: string) => ({
      source: "/companies/:slug",
      has: has.map((h) => ({ type: "query" as const, ...h })),
      destination,
      permanent: false,
    });
    const meetingDate = ":date(\\d{4}-\\d{2}-\\d{2})";
    const meeting = (source: string, has: { key: string; value: string }[], destination: string) => ({
      source,
      has: has.map((h) => ({ type: "query" as const, ...h })),
      destination,
      permanent: false,
    });
    return [
      ...policyDay,
      meeting(`/policy/rbi/${meetingDate}`, [{ key: "tab", value: "statement" }, { key: "doc", value: "governor" }], "/policy/rbi/:date/statement/governor"),
      meeting(`/policy/:bank(fed|rbi)/${meetingDate}`, [{ key: "tab", value: "(?<tab>changes|statement|minutes|press|reaction)" }], "/policy/:bank/:date/:tab"),
      company([{ key: "tab", value: "financials" }, { key: "basis", value: "standalone" }], "/companies/:slug/financials/standalone"),
      company([{ key: "tab", value: "rate-decisions" }, { key: "window", value: "d5" }], "/companies/:slug/rate-decisions/d5"),
      company([{ key: "tab", value: "calls" }, { key: "call", value: "(?<call>[a-z0-9-]{1,40})" }], "/companies/:slug/calls/:call"),
      company([{ key: "tab", value: "(?<tab>financials|valuation|rate-decisions|calls)" }], "/companies/:slug/:tab"),
    ];
  },
  // Security headers on every route (#367, R4; Review 02a F1-05). `DENY` and not `SAMEORIGIN`: nothing on the site frames
  // its own pages, and the admin page's session is kept in the browser, so framing it is the realistic gap. There is no
  // Content-Security-Policy on purpose: a real one needs nonces for Next's inline scripts and ships report-only first
  // (Review 02a I-5, after 18 Nov). Vercel adds Strict-Transport-Security by itself. web/next-config.test.ts covers this.
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()" },
        ],
      },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
