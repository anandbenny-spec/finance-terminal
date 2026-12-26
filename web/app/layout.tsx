import type { Metadata } from "next";
import { AppShell } from "@/components/shell/AppShell";
import { SITE_DESCRIPTION, SITE_NAME, siteOrigin } from "@/lib/site";
import { THEME_BOOT_SCRIPT, THEME_CHROME_SCRIPT } from "@/lib/theme";
import { plexMono, plexSans } from "./fonts";
import "./globals.css";

// The preview card (#86; Brief §10): title, description and image (app/opengraph-image.tsx and twitter-image.tsx, which
// Next adds to the head). `metadataBase` makes the image URL absolute from Vercel's environment (lib/site.ts).
export const metadata: Metadata = {
  metadataBase: siteOrigin(),
  title: SITE_NAME,
  description: SITE_DESCRIPTION,
  openGraph: { type: "website", siteName: SITE_NAME, title: SITE_NAME, description: SITE_DESCRIPTION },
  twitter: { card: "summary_large_image", title: SITE_NAME, description: SITE_DESCRIPTION },
  alternates: { types: { "application/rss+xml": [{ url: "/feed.xml", title: SITE_NAME }] } },
};

// The phone's address-bar colour is not a Next viewport field: THEME_CHROME_SCRIPT writes one
// theme-color and one color-scheme tag from --canvas after the boot script, and React would add a
// second copy if it owned those tags. Pages stay prerendered: this layout never reads cookies or headers.

// Fonts: Design 01 §2.7 (fonts.ts). `dark` is the default: globals.css keeps shadcn's class-based `dark:`
// variant so its primitives look the same whatever the viewer's OS setting (see globals.css, part 1).
// The boot script reads the stored choice and may switch to light before first paint. suppressHydrationWarning
// lets that class change stand. Pages stay prerendered: this layout never reads cookies or headers.
// Every page renders inside the shell (C2: Design 01 §4.1, §5.1).
export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${plexSans.variable} ${plexMono.variable} dark h-full`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT_SCRIPT }} />
      </head>
      <body className="min-h-full">
        <script dangerouslySetInnerHTML={{ __html: THEME_CHROME_SCRIPT }} />
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
