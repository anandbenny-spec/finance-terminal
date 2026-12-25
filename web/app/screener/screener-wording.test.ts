// #620's P3 follow-ups (review of 0740933): a company that has left the Nifty 50 keeps its rows on the screener, the
// rate-decision groups and the tour's screener stop, so none of these may call what they cover "the Nifty 50" alone.
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { TOUR_STOPS } from "@/lib/tour";

const source = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

it("describes the screener without limiting it to today's Nifty 50", () => {
  const page = source("./page.tsx");
  expect(page).toContain('description: "Filter Indian companies by size,');
  expect(page).not.toContain("Filter the Nifty 50");
});

it("says the rate-decision groups keep companies that have left the index", () => {
  const page = source("./rate-decisions/page.tsx");
  expect(page).toContain("Companies in the Nifty 50, plus any that have since left it.");
  expect(page).not.toMatch(/Nifty 50 members only/);
});

it("describes the tour's screener stop without calling every row a Nifty 50 company", () => {
  const stop = TOUR_STOPS.find((s) => s.id === "screener-table");
  expect(stop?.text).toMatch(/^Indian companies side by side /);
});
