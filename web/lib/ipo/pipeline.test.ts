// Pipeline sections stay in a fixed order. An absent section is still one of the six. Rows follow position.
// The date and the document link are used only when every row agrees.
import { describe, expect, it } from "vitest";
import { PIPELINE_SECTIONS, pipelineAsOn, pipelinePdf, pipelineSource, pipelineSubtitle, sectionRows } from "@/lib/ipo/pipeline";
import type { IpoPipelineRow } from "@/lib/queries/api";

function row(partial: Partial<IpoPipelineRow> & Pick<IpoPipelineRow, "section" | "position" | "company">): IpoPipelineRow {
  return {
    as_on: "2026-10-16",
    lead_manager: "Alpha Capital",
    issue_type: "Fresh issue",
    received_on: "2026-01-15",
    last_text: null,
    last_on: "2026-03-01",
    pdf_url: "https://www.sebi.gov.in/sebi_data/example.pdf",
    ...partial,
  };
}

describe("sectionRows", () => {
  it("keeps every section in order and sorts a section by position, not by company", () => {
    const rows = [
      row({ section: "observations", position: 1, company: "Zee" }),
      row({ section: "under_process", position: 2, company: "Mango" }),
      row({ section: "under_process", position: 1, company: "Beta" }),
      row({ section: "under_process", position: 1, company: "Apple" }),
    ];
    expect(PIPELINE_SECTIONS.map((section) => section.id)).toEqual([
      "under_process",
      "clarification",
      "exchange_approval",
      "other_regulators",
      "abeyance",
      "observations",
    ]);
    expect(sectionRows(rows, "under_process").map((item) => item.company)).toEqual(["Apple", "Beta", "Mango"]);
    expect(sectionRows(rows, "abeyance")).toEqual([]);
    expect(sectionRows(rows, "observations").map((item) => item.company)).toEqual(["Zee"]);
  });
});

describe("pipelineAsOn", () => {
  it("uses the date only when every row agrees", () => {
    const one = [row({ section: "abeyance", position: 1, company: "A" })];
    expect(pipelineAsOn(one)).toBe("2026-10-16");
    expect(pipelineSubtitle(pipelineAsOn(one))).toBe("Draft offer documents at SEBI, as on 16 Oct 2026");
    expect(pipelineSource(pipelineAsOn(one))).toBe("Source: SEBI, processing status as on 16 Oct 2026");

    const mixed = [one[0]!, row({ section: "abeyance", position: 2, company: "B", as_on: "2026-01-02" })];
    expect(pipelineAsOn(mixed)).toBeNull();
    expect(pipelineSubtitle(null)).toBe("Draft offer documents at SEBI.");
    expect(pipelineSource(null)).toBe("Source: SEBI");
    expect(pipelineSubtitle(pipelineAsOn([]))).toBe("Draft offer documents at SEBI.");
  });

  it("writes a different stored date, and does not keep 16 Oct", () => {
    const rows = [row({ section: "abeyance", position: 1, company: "A", as_on: "2026-01-02" })];
    expect(pipelineSubtitle(pipelineAsOn(rows))).toBe("Draft offer documents at SEBI, as on 2 Jan 2026");
    expect(pipelineSource(pipelineAsOn(rows))).toBe("Source: SEBI, processing status as on 2 Jan 2026");
  });
});

describe("pipelinePdf", () => {
  it("returns the address only when every row shares one http(s) link", () => {
    const url = "https://www.sebi.gov.in/sebi_data/example.pdf";
    expect(pipelinePdf([row({ section: "abeyance", position: 1, company: "A" })])).toBe(url);
    const mixed = [
      row({ section: "abeyance", position: 1, company: "A", pdf_url: url }),
      row({ section: "abeyance", position: 2, company: "B", pdf_url: "https://www.sebi.gov.in/other.pdf" }),
    ];
    expect(pipelinePdf(mixed)).toBeNull();
    expect(pipelinePdf([row({ section: "abeyance", position: 1, company: "A", pdf_url: "javascript:alert(1)" })])).toBeNull();
    expect(pipelinePdf([])).toBeNull();
  });
});
