// TopBar (Design 01 §4.1): 48 px, sticky, layer 20. The labelled Menu button (below lg) · the wordmark (the site's name
// in Plex Mono 500 after an 8 px highlight square) · the command bar's slot, centred, at most 640 px · the notifications
// bell · the theme switch · the admin badge. With the command bar's search button and the bell shown, the wordmark's text
// (about 136 px of Plex Mono) ends 5 px before the search button at 375 px for a visitor, but overlaps it at 360 px, and
// the admin's 28 px badge moves the search button 36 px left. So the visible text is hidden below 375 px, and below 412 px
// when the badge is in the bar (globals.css); the name stays for screen readers. "Anand's " shows from 480 px only (28 Dec 2026). The link keeps a 24 × 24 px target with only the square shown.
// The command bar (K-07, #585; Spec 07 §3) renders in its slot only while `site.command_bar` is published; until then the slot
// stays empty, as it was, and the mobile search button and ⌘K arrive with it (components/cmdbar/).
import Link from "next/link";
import { CommandBarSlot } from "@/components/cmdbar/CommandBarSlot";
import { AdminBadge } from "@/components/shell/admin";
import { MobileNav } from "@/components/shell/MobileNav";
import { NoticesSlot } from "@/components/shell/Notices";
import { ThemeSwitch } from "@/components/shell/ThemeSwitch";
import { SITE_OWNER, SITE_PRODUCT } from "@/lib/site";

export function TopBar() {
  return (
    <header className="sticky top-0 z-20 flex h-(--topbar-h) shrink-0 items-center gap-3 border-b border-line bg-panel px-4 sm:gap-4">
      <MobileNav />
      <Link prefetch={false}
        href="/"
        className="flex min-h-6 min-w-6 items-center gap-2 font-mono text-ui font-medium whitespace-nowrap text-ink-1 no-underline lg:min-w-50"
      >
        <span aria-hidden className="size-2 shrink-0 bg-highlight" />
        <span className="topbar-wordmark-name">
          <span className="topbar-wordmark-owner">{SITE_OWNER} </span>
          {SITE_PRODUCT}
        </span>
      </Link>
      <CommandBarSlot />
      <div className="ml-auto flex items-center justify-end gap-2 md:ml-0 lg:min-w-50">
        <NoticesSlot />
        <ThemeSwitch />
        <AdminBadge />
      </div>
    </header>
  );
}
