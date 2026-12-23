// The 2-hour clock grace (#620; Anand, 23 Dec 2026) as the worker writes it. ops/calls-delivery/verify.mjs runs the same
// statements against a real database, and supabase/tests/run_tests_0058.sh checks what the reader's login then sees.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CLOCK_GRACE_MS } from "../../lib/calls-delivery/grace.mjs";
import { pendingScopes, publish } from "./queue.mjs";

type Query = { sql: string; values: unknown[] };

function database(answers: (sql: string) => object) {
  const seen: Query[] = [];
  return { seen, query: async (sql: string, values: unknown[] = []) => { seen.push({ sql, values }); return answers(sql); } };
}

const task = { scope: "tcs", revision: "4", shared_revision: "9", list_revision: "2" };
const page = { exists: true, discovery: false, parts: [], validUntil: "2026-12-23 18:30:00+00" };

describe("the clock grace", () => {
  it("is two hours", () => {
    expect(CLOCK_GRACE_MS).toBe(7_200_000);
  });

  it("is added to the stored expiry, while the attempt itself is still held to the real deadline", async () => {
    const db = database((sql) => sql.includes("for share") ? { rows: [{ scope: "tcs", revision: "4" }, { scope: "@shared", revision: "9" }] } : { rows: [], rowCount: 1 });
    expect(await publish(db, "build", task, "7", page)).toBe(true);
    const slot = db.seen.find((q) => q.sql.includes("render_slot"))!;
    expect(slot.sql).toMatch(/\$2::timestamptz > clock_timestamp\(\)/);
    expect(slot.values).toEqual(["7", page.validUntil]);
    const manifest = db.seen.find((q) => q.sql.includes("insert into calls_delivery.manifest"))!;
    expect(manifest.sql).toContain("$8::timestamptz + $9::double precision * interval '1 millisecond'");
    expect(manifest.values.slice(7)).toEqual([page.validUntil, CLOCK_GRACE_MS]);
  });

  it("doesn't hold back the rebuild, which is due at the real deadline", async () => {
    const db = database(() => ({ rows: [] }));
    await pendingScopes(db, "build");
    expect(db.seen[0].sql).toContain("m.valid_until - $2::double precision * interval '1 millisecond' <= statement_timestamp()");
    expect(db.seen[0].values).toEqual(["build", CLOCK_GRACE_MS]);
  });

  it("is the same length as the limit the database puts on ordinary new data (0059)", () => {
    const sql = readFileSync(new URL("../../../supabase/migrations/20261223005900_calls_data_grace.sql", import.meta.url), "utf8");
    const limits = [...sql.matchAll(/changed_at \+ interval '(\d+) hours'/g)].map((m) => Number(m[1]) * 3_600_000);
    expect(limits).toEqual([CLOCK_GRACE_MS, CLOCK_GRACE_MS, CLOCK_GRACE_MS]);
  });

  it("puts pages no visitor can see first, then the ones closest to their limit", async () => {
    const db = database(() => ({ rows: [] }));
    await pendingScopes(db, "build");
    expect(db.seen[0].sql).toContain("left join calls_delivery.page_state m on m.build_id = $1 and m.scope = r.scope");
    expect(db.seen[0].sql).toContain("order by greatest(coalesce(m.serve_until, '-infinity'), statement_timestamp()), r.changed_at, r.scope");
  });

  it("never installs a page whose data moved while it was being prepared", async () => {
    const db = database((sql) => sql.includes("for share") ? { rows: [{ scope: "tcs", revision: "5" }, { scope: "@shared", revision: "9" }] } : { rows: [], rowCount: 1 });
    expect(await publish(db, "build", task, "7", page)).toBe(false);
    expect(db.seen.some((q) => q.sql.includes("insert into"))).toBe(false);
  });
});
