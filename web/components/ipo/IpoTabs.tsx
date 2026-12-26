// The four IPO pages. The row is the shared Tabs component. It is not in the site menu: the pages stay hidden
// behind site.ipo, and these links only appear once a page has passed that gate.
import { Tabs, type TabItem } from "@/components/data/Tabs";

export const IPO_TABS: readonly TabItem[] = [
  { id: "ipos", label: "IPOs", href: "/ipos" },
  { id: "years", label: "1 to 5 years", href: "/ipos/years" },
  { id: "statistics", label: "Statistics", href: "/ipos/statistics" },
  { id: "pipeline", label: "Pipeline", href: "/ipos/pipeline" },
];

export function IpoTabs({ current }: { current: (typeof IPO_TABS)[number]["id"] }) {
  return <Tabs label="IPO pages" items={IPO_TABS} current={current} />;
}
