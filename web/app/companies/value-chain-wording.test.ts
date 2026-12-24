// #620: a company that has left the Nifty 50 keeps its value chain page, whose description must not call it a member.
import { expect, it } from "vitest";
import { metadata } from "@/app/companies/[slug]/value-chain/page";

it("describes the value chain page without naming an index", () => {
  expect(metadata.description).toMatch(/^Where a company buys from, how it sells /);
});
