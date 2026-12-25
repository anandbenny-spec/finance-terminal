// web/lib/ipo/band.ts: the price band the IPO pages show. formatPriceRange throws when the low is above the
// high, and that throw stops the page updating. This check returns null instead, and the page shows the usual
// dash. The formatter itself is unchanged.
import { formatPriceRange, type Currency } from "@/lib/format";

/** The band as text, or null when an end is missing or the low is above the high. */
export function priceBandText(low: number | null | undefined, high: number | null | undefined, currency: Currency): string | null {
  if (low == null || high == null || low > high) return null;
  return formatPriceRange(low, high, currency);
}
