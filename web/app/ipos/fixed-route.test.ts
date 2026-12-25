// Next matches a static segment before a dynamic one. /ipos/statistics and /ipos/pipeline are fixed pages.
// /ipos/[slug] is the issue page. A company whose slug is one of those two words still loses the request.
import { describe, expect, it } from "vitest";
import { sortPages } from "next/dist/shared/lib/router/utils/sortable-routes";
import { getSortedRoutes } from "next/dist/shared/lib/router/utils/sorted-routes";

const routes = ["/ipos", "/ipos/[slug]", "/ipos/pipeline", "/ipos/statistics"];

describe("IPO route order", () => {
  it("puts the fixed statistics and pipeline routes ahead of the slug route", () => {
    for (const sorted of [sortPages(routes), getSortedRoutes(routes)]) {
      expect(sorted.indexOf("/ipos/statistics")).toBeGreaterThanOrEqual(0);
      expect(sorted.indexOf("/ipos/statistics")).toBeLessThan(sorted.indexOf("/ipos/[slug]"));
      expect(sorted.indexOf("/ipos/pipeline")).toBeLessThan(sorted.indexOf("/ipos/[slug]"));
    }
  });
});
