// The price band the IPO pages show. An inverted band is null, so the page can show a dash instead of throwing.
import { describe, expect, it } from "vitest";
import { EN_DASH } from "@/lib/format";
import { priceBandText } from "@/lib/ipo/band";

describe("priceBandText", () => {
  it("joins two prices, shows one when the ends match, and returns null when an end is missing or the low is above the high", () => {
    expect(priceBandText(700, 742, "INR")).toBe(`₹700.00${EN_DASH}₹742.00`);
    expect(priceBandText(100, 100, "INR")).toBe("₹100.00");
    expect(priceBandText(null, 742, "INR")).toBeNull();
    expect(priceBandText(700, null, "INR")).toBeNull();
    expect(priceBandText(undefined, undefined, "INR")).toBeNull();
    expect(priceBandText(800, 700, "INR")).toBeNull();
  });
});
