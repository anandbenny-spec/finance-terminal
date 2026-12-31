// The front page's row of feature links, under its head (Anand, 31 Dec 2026): Company Research sits below two long
// What Changed panels, so the ways into the other features are named on the first screen. No figures, only links.
// Guidance record and What stopped being reported open the company Company Research picked from the rows; with none
// to open (nothing to show, or a failed read) that link is left out. One column pair on a phone, three from lg.
import Link from "next/link";
import { companyHref } from "@/lib/equity/company";
import type { CompanyResearch } from "@/lib/queries/research";
import { titleCase } from "@/lib/title-case";

type Feature = { title: string; line: string; href: string };

function features({ guidance, dropped }: CompanyResearch): Feature[] {
  const list: (Feature | null)[] = [
    { title: "What changed", line: "The Fed and RBI statements, sentence by sentence.", href: "#front-what-changed" },
    { title: "What's priced in", line: "The growth or return a share price assumes.", href: "/screener?view=priced-in" },
    guidance.kind === "ok"
      ? { title: "Guidance record", line: "Did management do what it said?", href: `${companyHref(guidance.data.company.slug, "calls")}#panel-guidance-record` }
      : null,
    { title: "Sectors on decision days", line: "How sectors moved on RBI rate days.", href: "/screener/rate-decisions" },
    { title: "Earnings calls", line: "The latest call of each Nifty 50 company.", href: "/earnings" },
    dropped.kind === "ok"
      ? {
          title: "What stopped being reported",
          line: "Numbers or segments a company dropped.",
          href: `${companyHref(dropped.data.company.slug, "financials")}#${dropped.data.metrics.length > 0 ? "panel-kpi-changes" : "panel-segment-changes"}`,
        }
      : null,
  ];
  return list.filter((f): f is Feature => f !== null);
}

export function FeatureLinks({ research }: { research: CompanyResearch }) {
  return (
    <nav aria-label="Features" className="mt-4">
      <ul className="grid grid-cols-2 gap-2 lg:grid-cols-3">
        {features(research).map((f) => (
          <li key={f.title} className="flex min-w-0">
            <Link prefetch={false} href={f.href} className="block w-full rounded-md border border-line-strong bg-panel px-3 py-2 hover:bg-raised">
              <span className="block text-data font-semibold text-ink-1">{titleCase(f.title)} →</span>
              <span className="mt-0.5 block text-meta text-ink-2">{f.line}</span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
