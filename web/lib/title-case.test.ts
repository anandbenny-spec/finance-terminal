import { describe, expect, it } from "vitest";
import { titleCase } from "./title-case";

describe("titleCase (Anand, 29 Dec 2026: every main word)", () => {
  it.each([
    ["Where rates stand", "Where Rates Stand"],
    ["What changed in the latest statements", "What Changed in the Latest Statements"],
    ["How much each statement changed", "How Much Each Statement Changed"],
    ["About and privacy", "About and Privacy"],
    ["Sectors on rate-decision days", "Sectors on Rate-Decision Days"],
    ["What's priced in", "What's Priced In"],
    ["Q2 FY27 call: what was said", "Q2 FY27 Call: What Was Said"],
    ["1 to 5 years after listing", "1 to 5 Years After Listing"],
    ["The year-on-year change", "The Year-on-Year Change"],
    ["Fed vs RBI", "Fed vs RBI"],
    ["A move of 25 bps", "A Move of 25 bps"],
    ["iShares and eClerx", "iShares and eClerx"],
    ["Tata Consultancy Services Ltd.: guidance given on the Q2 FY27 call", "Tata Consultancy Services Ltd.: Guidance Given on the Q2 FY27 Call"],
    ["Members' statements", "Members' Statements"],
  ])("%s", (from, to) => {
    expect(titleCase(from)).toBe(to);
    expect(titleCase(to)).toBe(to);
  });
});
