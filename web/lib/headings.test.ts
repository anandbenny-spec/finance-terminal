// Every main word of a heading has a capital (Anand, 29 Dec 2026). The shared heading parts see to that themselves
// (title-case.ts); this refuses the other way round them, a hand-written <h1>–<h4>. Its words must already be
// capitalised, or it must pass them through titleCase. Anything else is listed below with its reason.
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { describe, expect, it } from "vitest";
import { titleCase } from "./title-case";

/** Headings that hold something else, by file and the text between the tags. */
const ALLOWED: Record<string, string> = {
  "app/about/page.tsx {s.name}": "a source's own name",
  "components/company/value-chain/ValueChainFlow.tsx {flow.company}": "a company's own name",
  "components/policy/FrontView.tsx {SITE_TAGLINE}": "a full sentence, written as one",
};

const web = fileURLToPath(new URL("..", import.meta.url));
const files = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const path = join(dir, e.name);
    if (e.isDirectory()) return files(path);
    return /\.tsx$/.test(e.name) && !/\.test\.tsx$/.test(e.name) ? [path] : [];
  });

function problems(): string[] {
  const found: string[] = [];
  for (const path of [join(web, "app"), join(web, "components")].flatMap(files)) {
    const source = ts.createSourceFile(path, readFileSync(path, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    const visit = (node: ts.Node) => {
      if (ts.isJsxElement(node) && /^h[1-4]$/.test(node.openingElement.tagName.getText())) {
        // The first thing inside is what reads as the title: a span of detail may follow it.
        const first = node.children.find((c) => !(ts.isJsxText(c) && c.containsOnlyTriviaWhiteSpaces));
        const inner = first?.getText().trim() ?? "";
        const file = relative(web, path);
        const words = first && ts.isJsxText(first) ? inner.replace(/&apos;/g, "'").replace(/\s+/g, " ") : null;
        const passed = words === null ? inner.includes("titleCase(") : titleCase(words) === words;
        if (!passed && !ALLOWED[`${file} ${inner}`]) found.push(`${file}: ${inner}`);
      }
      ts.forEachChild(node, visit);
    };
    visit(source);
  }
  return found;
}

/** Dropdown options that hold something else, by file and the text between the tags. */
const ALLOWED_OPTIONS: Record<string, string> = {
  "components/company/valuation/ScenarioControls.tsx {o.label}": "a percentage",
  "components/ipo/IpoList.tsx {year}": "a year",
  "components/ipo/IpoYears.tsx {year}": "a year",
  "components/ipo/IpoYears.tsx {option}": "a year",
  "components/policy/VotesOverTime.tsx {m.name}": "a member's own name",
};

/** A dropdown is a menu too: its options and group labels are capitalised like headings. */
function lowOptions(): string[] {
  const found: string[] = [];
  for (const path of [join(web, "app"), join(web, "components")].flatMap(files)) {
    const file = relative(web, path);
    if (file === "components/ui/select.tsx") continue; // the primitive itself
    const source = ts.createSourceFile(path, readFileSync(path, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    const check = (inner: string, literal: boolean) => {
      const passed = literal ? titleCase(inner) === inner : inner.includes("titleCase(");
      if (!passed && !ALLOWED_OPTIONS[`${file} ${inner}`]) found.push(`${file}: ${inner}`);
    };
    const visit = (node: ts.Node) => {
      if (ts.isJsxElement(node) && /^(option|SelectItem)$/.test(node.openingElement.tagName.getText())) {
        const inside = node.children.filter((c) => !(ts.isJsxText(c) && c.containsOnlyTriviaWhiteSpaces));
        check(inside.map((c) => c.getText()).join("").replace(/\s+/g, " ").trim(), inside.every(ts.isJsxText));
      }
      if (ts.isJsxAttribute(node) && node.name.getText() === "label" && node.parent.parent.tagName.getText() === "optgroup") {
        const value = node.initializer;
        if (value && ts.isStringLiteral(value)) check(value.text, true);
        else {
          // A choice between written labels: each one is checked.
          let written = 0;
          const each = (n: ts.Node) => {
            if (ts.isConditionalExpression(n)) {
              for (const side of [n.whenTrue, n.whenFalse]) {
                if (!ts.isStringLiteral(side)) continue;
                written++;
                check(side.text, true);
              }
            }
            ts.forEachChild(n, each);
          };
          if (value) each(value);
          if (written === 0) check(value?.getText() ?? "", false);
        }
      }
      ts.forEachChild(node, visit);
    };
    visit(source);
  }
  return found;
}

describe("dropdown options", () => {
  it("have a capital on every main word, or go through titleCase", () => {
    expect(lowOptions()).toEqual([]);
  });
});

/** A StateNote's message is a sentence, so it ends like one. */
function unfinished(): string[] {
  const found: string[] = [];
  for (const path of [join(web, "app"), join(web, "components")].flatMap(files)) {
    const source = ts.createSourceFile(path, readFileSync(path, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    const visit = (node: ts.Node) => {
      if (ts.isJsxElement(node) && node.openingElement.tagName.getText() === "StateNote" && node.children.every(ts.isJsxText)) {
        const text = node.children.map((c) => c.getText()).join("").replace(/\s+/g, " ").trim();
        // Four words or more is a sentence; "Update delayed" is a status label.
        if (text.split(" ").length >= 4 && !/[.?!…]$/.test(text)) found.push(`${relative(web, path)}: ${text}`);
      }
      ts.forEachChild(node, visit);
    };
    visit(source);
  }
  return found;
}

describe("hand-written messages", () => {
  it("end with a full stop", () => {
    expect(unfinished()).toEqual([]);
  });
});

describe("hand-written headings", () => {
  it("have a capital on every main word, or go through titleCase", () => {
    expect(problems()).toEqual([]);
  });
});
