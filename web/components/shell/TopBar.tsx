// TopBar (Design 01 §4.1): 48 px, sticky, layer 20. The labelled Menu button (below lg) · the wordmark ("Finance Terminal"
// in Plex Mono 500 after an 8 px highlight square) · the command bar's slot, centred, at most 640 px · the theme switch ·
// the admin badge. Below 390 px the wordmark's visible text is hidden and the name stays for screen readers: with the
// command bar shown, a visitor's 320 px row is Menu 79 + square 8 + search 32 + theme 32 + padding 32 + gaps, and the
// admin's row adds the 28 px badge (icon only below sm). From 390 px the wordmark is drawn in full, as before.
// The command bar (K-07, #585; Spec 07 §3) renders in its slot only while `site.command_bar` is published; until then the slot
// stays empty, as it was, and the mobile search button and ⌘K arrive with it (components/cmdbar/).
import Link from "next/link";
import { CommandBarSlot } from "@/components/cmdbar/CommandBarSlot";
import { AdminBadge } from "@/components/shell/admin";
import { MobileNav } from "@/components/shell/MobileNav";
import { ThemeSwitch } from "@/components/shell/ThemeSwitch";

export function TopBar() {
  return (
    <header className="sticky top-0 z-20 flex h-(--topbar-h) shrink-0 items-center gap-3 border-b border-line bg-panel px-4 sm:gap-4">
      <MobileNav />
      <Link prefetch={false}
        href="/"
        className="flex min-h-6 min-w-0 items-center gap-2 font-mono text-ui font-medium whitespace-nowrap text-ink-1 no-underline lg:min-w-50"
      >
        <span aria-hidden className="size-2 shrink-0 bg-highlight" />
        <span className="topbar-wordmark-name">Finance Terminal</span>
      </Link>
      <CommandBarSlot />
      <div className="ml-auto flex items-center justify-end gap-2 md:ml-0 lg:min-w-50">
        <ThemeSwitch />
        <AdminBadge />
      </div>
    </header>
  );
}
