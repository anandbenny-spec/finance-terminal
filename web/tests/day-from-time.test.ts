// The lint rule that refuses a day cut from a time's text (#676, eslint.config.mjs), run on planted examples through the
// project's own config, so a config change that switches it off fails here. The Python and SQL halves are in
// py/tests/test_day_from_time.py.
import { fileURLToPath } from "node:url";
import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

const eslint = new ESLint({ cwd: fileURLToPath(new URL("..", import.meta.url)) });

async function refusals(code: string, filePath: string): Promise<number> {
  const [result] = await eslint.lintText(code, { filePath });
  return result.messages.filter((m) => m.ruleId === "no-restricted-syntax").length;
}

const planted = (call: string) => `export const day = (stamp: string) => ${call};\n`;

describe("a day cut from a time's text", () => {
  it.each([
    "stamp.slice(0, 10)",
    "stamp.substring(0, 10)",
    "stamp.substr(0, 10)",
    "stamp?.slice(0, 10)",
    "new Date(stamp).toISOString().slice(0, 10)",
  ])(
    "is refused: %s",
    async (call) => {
      for (const file of ["lib/planted.ts", "components/company/Planted.tsx", "app/planted/page.tsx"]) {
        expect(await refusals(planted(call), file), file).toBe(1);
      }
    },
    30_000,
  );

  it.each(["stamp.slice(0, 7)", "stamp.slice(4)", "stamp.slice(0, 100)", "stamp.slice(10, 16)"])(
    "leaves other cuts alone: %s",
    async (call) => {
      expect(await refusals(planted(call), "lib/planted.ts")).toBe(0);
    },
    30_000,
  );

  it("leaves tests alone", async () => {
    expect(await refusals(planted("stamp.slice(0, 10)"), "lib/planted.test.ts")).toBe(0);
    expect(await refusals(planted("stamp.slice(0, 10)"), "tests/planted.ts")).toBe(0);
  }, 30_000);
});
