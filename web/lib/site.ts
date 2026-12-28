// web/lib/site.ts: what the site says about itself in a link's preview card (Brief §10, the stage 1 launch
// checklist; #86), and the origin those absolute URLs hang off.

import { titleCase } from "./title-case";

/** The name in two parts: the top bar drops the owner's part on narrow screens, where the full name doesn't fit. */
export const SITE_OWNER = "Anand's";
export const SITE_PRODUCT = "Finance Terminal";
/** Renamed from "Finance Terminal" (Anand, 28 Dec 2026). The only place the name is typed (lib/site.test.ts). */
export const SITE_NAME = `${SITE_OWNER} ${SITE_PRODUCT}`;

/** A page's tab title, such as "Screener · " and the name. */
export function pageTitle(page: string): string {
  return `${titleCase(page)} · ${SITE_NAME}`;
}

/**
 * The one-line positioning (Brief §12, decided by Anand on 28 Oct 2026, 08:49 IST), reworded when the US slice (the Dow
 * 30) went live (Anand, 11 Nov 2026, about 17:52 IST: Plan 05 §0.4 item 3; US-09, #408).
 */
export const SITE_TAGLINE = "An AI research terminal for Indian and US markets and the Fed–RBI policy cycle.";
export const SITE_DESCRIPTION = `${SITE_TAGLINE} Informational only, not investment advice.`;

/** The line under the name on the preview image: what this link shows today (module 1). */
export const SITE_CARD_SUBTITLE = "RBI and Fed policy tracker";

type Env = Record<string, string | undefined>;

/**
 * The origin that absolute URLs in the page head (the preview image) are built from. Read from Vercel's system
 * environment variables, never typed: the production domain on a production build, the deployment's own host on a
 * preview, and localhost when neither is set (local `next dev`). Vercel's values carry no scheme.
 */
export function siteOrigin(env: Env = process.env): URL {
  const host =
    env.VERCEL_ENV === "production" ? env.VERCEL_PROJECT_PRODUCTION_URL || env.VERCEL_URL : env.VERCEL_URL || env.VERCEL_PROJECT_PRODUCTION_URL;
  if (host) return new URL(`https://${host.replace(/^https?:\/\//, "").replace(/\/+$/, "")}`);
  return new URL(`http://localhost:${env.PORT || "3000"}`);
}
