// web/lib/shell/nav.ts: the sidebar's groups (Design 01 §1.11, §4.1; Spec 01 §4.1). Live pages only: a page joins
// the list when it ships, never as "coming soon". Start here (the front page, #152; the guided tour joins it later), Policy Day (Pass 1b)
// and How it's built (stage 2) join then. About (#86) is live: the data ownership statement and privacy note. The admin group shows only to the logged-in admin (C6 builds the login).
//
// An item may carry section links (`sections`, #147): indented rows under it, no icon, never marked current. A
// section link needs a live target like an item does: RBI and Fed's six are its page's sections
// (lib/policy/sections.ts, so a rename can't break them) and its two "what changed" links are the /latest routes,
// which forward to the newest held meeting. Screener's one is the sector rate-decision page (#575; Anand, 15 Nov 2026,
// 17:18 IST), reached before only from a link in /policy's decision-day moves panel. Later jobs (#90) add their items in
// this shape, after merging main, and update nav.test.ts's lists.
import { POLICY_SECTION_LIST, policySectionHref, policySectionLabel } from "@/lib/policy/sections";

export type NavIcon = "home" | "policy" | "screener" | "about" | "admin" | "health" | "labelling" | "accuracy" | "earnings";

/** A link under an item: a label and a live target, no icon. */
export type NavSubLink = { href: string; label: string };

export type NavItem = { href: string; label: string; icon: NavIcon; sections?: readonly NavSubLink[] };

export type NavGroup = { heading: string; items: NavItem[]; adminOnly?: boolean };

/**
 * Workspace › Policy Day (#90): in NAV since `site.policy_day` was flipped to shown on production (8 Nov 2026, #330).
 * The shell still reads no field policies.
 */
export const POLICY_DAY_GROUP: NavGroup = {
  heading: "Workspace",
  items: [{ href: "/workspace/policy-day", label: "Policy Day", icon: "policy" }],
};

export const NAV: readonly NavGroup[] = [
  { heading: "Overview", items: [{ href: "/", label: "Start here", icon: "home" }] },
  {
    heading: "Macro and policy",
    items: [
      {
        href: "/policy",
        label: "RBI and Fed",
        icon: "policy",
        sections: [
          ...POLICY_SECTION_LIST.map((s) => ({ href: policySectionHref(s), label: policySectionLabel(s) })),
          { href: "/policy/fed/latest?tab=changes", label: "FOMC: what changed" },
          { href: "/policy/rbi/latest?tab=changes", label: "MPC: what changed" },
        ],
      },
    ],
  },
  {
    heading: "Company research",
    items: [
      {
        href: "/screener",
        label: "Screener",
        icon: "screener",
        sections: [{ href: "/screener/rate-decisions", label: "Sectors on decision days" }],
      },
      { href: "/earnings", label: "Earnings calls", icon: "earnings" },
    ],
  },
  POLICY_DAY_GROUP,
  {
    heading: "About",
    items: [
      { href: "/about", label: "About and privacy", icon: "about" },
      { href: "/accuracy", label: "Accuracy", icon: "accuracy" },
    ],
  },
  {
    heading: "Admin",
    adminOnly: true,
    items: [
      { href: "/admin", label: "Admin", icon: "admin" },
      { href: "/admin/health", label: "Health", icon: "health" },
      { href: "/admin/labelling", label: "Labelling", icon: "labelling" },
    ],
  },
];

/** The groups a visitor sees: the admin group only for the admin. */
export function visibleGroups(isAdmin: boolean, nav: readonly NavGroup[] = NAV): NavGroup[] {
  return nav.filter((g) => !g.adminOnly || isAdmin);
}

/**
 * The item a path belongs to: the longest href that is the path or a parent of it, so /policy/fed/2026-10-28
 * marks RBI and Fed, and /admin/health marks Health rather than Admin. Null when none matches. Top-level items only:
 * a section link is never current (no scroll tracking).
 */
export function activeHref(pathname: string | null, nav: readonly NavGroup[] = NAV): string | null {
  if (!pathname) return null;
  let best: string | null = null;
  for (const { href } of nav.flatMap((g) => g.items)) {
    // "/" is every path's parent, so it marks only the front page itself.
    const matches = href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
    if (matches && (!best || href.length > best.length)) best = href;
  }
  return best;
}
