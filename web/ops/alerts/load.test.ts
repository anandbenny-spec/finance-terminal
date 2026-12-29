// The sender runs under plain Node, not the site's build: this fails if the code it borrows from the site stops loading there
// (a new import Node can't strip or resolve), which would otherwise show only as silence on the phone.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("the site's code under plain Node", () => {
  it("loads what run.mjs borrows", () => {
    const code = `
      await import("./ops/alerts/load.mjs");
      const n = await import("./lib/queries/notices.ts");
      const p = await import("./lib/supabase/public.ts");
      console.log(typeof n.loadPolicyNotices, typeof n.loadResultsNotices, typeof p.publicClient);`;
    const web = fileURLToPath(new URL("../../", import.meta.url));
    const out = execFileSync(process.execPath, ["--input-type=module", "-e", code], { cwd: web, encoding: "utf8", env: { ...process.env, NODE_OPTIONS: "" } });
    expect(out.trim()).toBe("function function function");
  });
});
