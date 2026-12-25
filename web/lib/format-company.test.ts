// The company-figure formats (module 2; Spec 02A §8): fractions as per cent, multiples, prices and crore, by the figure's market.
import { describe, expect, it } from "vitest";
import {
  EN_DASH,
  formatAmount,
  formatCount,
  formatDollarsAsMillion,
  formatFraction,
  formatFractionChange,
  formatFractionPoints,
  formatMoney,
  formatMultiple,
  formatPercentLevel,
  formatPrice,
  formatPriceRange,
  formatRupeesAsCrore,
  formatRupeesAsCroreFine,
  NOT_AVAILABLE,
} from "@/lib/format";

describe("company figures", () => {
  it("shows a stored fraction as a percentage with a true minus", () => {
    expect(formatFraction(0.1834)).toBe("18.3%");
    expect(formatFraction(-0.05)).toBe("−5.0%");
    expect(formatFraction(0.07)).toBe("7.0%");
    expect(formatFraction(null)).toBe(NOT_AVAILABLE);
  });
  it("signs a market move and a gap, and leaves a zero unsigned", () => {
    expect(formatFractionChange(0.2)).toBe("+20.0%");
    expect(formatFractionChange(-0.0412)).toBe("−4.1%");
    expect(formatFractionChange(0)).toBe("0.0%");
    expect(formatFractionPoints(0.04)).toBe("+4.0 pts");
    expect(formatFractionPoints(-0.035)).toBe("−3.5 pts");
  });
  it("groups multiples by the figure's market, never the viewer's locale", () => {
    expect(formatMultiple(23.456)).toBe("23.5×");
    expect(formatMultiple(1234567.8, "IN")).toBe("12,34,567.8×");
    expect(formatMultiple(1234567.8, "US")).toBe("1,234,567.8×");
    expect(formatMultiple(null)).toBe(NOT_AVAILABLE);
  });
  it("shows a price in its own currency", () => {
    expect(formatPrice(1234.5, "INR")).toBe("₹1,234.50");
    expect(formatPrice(98.1, "USD")).toBe("$98.10");
  });
  it("shows a price band as two prices, one price when the ends match, and a dash when either end is missing", () => {
    expect(formatPriceRange(700, 742, "INR")).toBe(`₹700.00${EN_DASH}₹742.00`);
    expect(formatPriceRange(700, 700, "INR")).toBe("₹700.00");
    expect(formatPriceRange(98.1, 100, "USD")).toBe(`$98.10${EN_DASH}$100.00`);
    expect(formatPriceRange(null, 742, "INR")).toBe(NOT_AVAILABLE);
    expect(formatPriceRange(700, null, "INR")).toBe(NOT_AVAILABLE);
    expect(formatPriceRange(undefined, undefined, "INR")).toBe(NOT_AVAILABLE);
    expect(() => formatPriceRange(742, 700, "INR")).toThrow(RangeError);
  });
  it("shows full rupees as crore with Indian grouping", () => {
    expect(formatRupeesAsCrore(1_234_500_000_000)).toBe("₹1,23,450 cr");
    expect(formatRupeesAsCrore(null)).toBe(NOT_AVAILABLE);
  });
  // VC-06f (#518): a related-party value under ₹1 cr never reads as ₹0 cr (or rounds up to ₹1 cr).
  it("shows a related-party rupee value with two decimals under ₹1 crore", () => {
    expect(formatRupeesAsCroreFine(1_470_900_000)).toBe("₹147 cr");
    expect(formatRupeesAsCroreFine(10_000_000)).toBe("₹1 cr");
    expect(formatRupeesAsCroreFine(4_300_000)).toBe("₹0.43 cr");
    expect(formatRupeesAsCroreFine(6_000_000)).toBe("₹0.60 cr");
    expect(formatRupeesAsCroreFine(9_900_000)).toBe("₹0.99 cr");
    expect(formatRupeesAsCroreFine(40_000)).toBe("less than ₹0.01 cr");
    expect(formatRupeesAsCroreFine(0)).toBe("₹0 cr");
    expect(formatRupeesAsCroreFine(null)).toBe(NOT_AVAILABLE);
  });
  // US-06 (#405): the US twin of crore, so a Dow 30 figure reads like a 10-K's ($ millions), grouped the US way.
  it("shows full dollars as millions with US grouping, a true minus, and no sign on a rounded zero", () => {
    expect(formatDollarsAsMillion(394_328_000_000)).toBe("$394,328 mn");
    expect(formatDollarsAsMillion(3_912_400_000_000)).toBe("$3,912,400 mn");
    expect(formatDollarsAsMillion(-1_234_600_000)).toBe("−$1,235 mn");
    expect(formatDollarsAsMillion(-400_000)).toBe("$0 mn");
    expect(formatDollarsAsMillion(null)).toBe(NOT_AVAILABLE);
  });
  it("puts each amount in its own currency's unit, never the other's", () => {
    expect(formatAmount(1_234_500_000_000, "INR")).toBe("₹1,23,450 cr");
    expect(formatAmount(1_234_500_000_000, "USD")).toBe("$1,234,500 mn");
    expect(formatAmount(null, "USD")).toBe(NOT_AVAILABLE);
    expect(() => formatMoney(100, "INR", { unit: "million" })).toThrow(RangeError);
    expect(() => formatMoney(100, "USD", { unit: "crore" })).toThrow(RangeError);
  });
  it("groups a company's own count by its market", () => {
    expect(formatCount(3_600_000_000, "IN")).toBe("3,60,00,00,000");
    expect(formatCount(3_600_000_000, "US")).toBe("3,600,000,000");
    expect(formatCount(1234)).toBe("1,234");
  });
  it("shows a percentage level that may exceed 100 grouped by its market (the promoter note)", () => {
    expect(formatPercentLevel(6613)).toBe("6,613.00%");
    expect(formatPercentLevel(66.13)).toBe("66.13%");
    expect(formatPercentLevel(1234567, "US", 0)).toBe("1,234,567%");
    expect(formatPercentLevel(null)).toBe(NOT_AVAILABLE);
  });
});
