// The web app manifest (served at /manifest.webmanifest): what lets Chrome on Android install the site as an app.
// Nothing is cached on the phone for offline use, so the installed app can't show saved figures as current (CLAUDE.md §1,
// accuracy rule). The one service worker (public/sw.js) only shows the admin's phone alerts, and only the switch on /admin
// registers it (Anand, 30 Dec 2026); app/manifest.test.ts refuses one that answers page requests or stores anything.
import { readFileSync } from "node:fs";
import path from "node:path";
import type { MetadataRoute } from "next";
import { readOgTokens } from "@/lib/og/tokens";
import { SITE_DESCRIPTION, SITE_NAME } from "@/lib/site";

export default function manifest(): MetadataRoute.Manifest {
  const { canvas } = readOgTokens(readFileSync(path.join(process.cwd(), "app/globals.css"), "utf8"));
  const icons = [192, 512].flatMap((side) =>
    // The same drawing serves both purposes: the half-side square sits inside the maskable safe circle.
    (["any", "maskable"] as const).map((purpose) => ({ src: `/app-icon-${side}.png`, sizes: `${side}x${side}`, type: "image/png", purpose })),
  );
  return {
    id: "/",
    name: SITE_NAME,
    short_name: "Terminal",
    description: SITE_DESCRIPTION,
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: canvas,
    theme_color: canvas,
    icons,
  };
}
