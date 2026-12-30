// A refused database connection is tried again; any other failure isn't. psql is stood in for by a script on PATH.
import { chmodSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RETRY_WAITS_MS, store } from "./store.mjs";

/** A psql that exits with each code in turn, then succeeds, and writes a line per call. */
function fakePsql(codes: number[], said = "") {
  const dir = mkdtempSync(join(tmpdir(), "psql-"));
  const calls = join(dir, "calls");
  writeFileSync(calls, "");
  writeFileSync(join(dir, "psql"), `#!/bin/sh
cat >/dev/null
n=$(wc -l < "${calls}")
echo x >> "${calls}"
set -- ${codes.join(" ")}
if [ "$n" -lt "$#" ]; then shift "$n"; echo "${said}" >&2; exit "$1"; fi
echo '{"handled":[],"devices":[],"alerts":[]}'
`);
  chmodSync(join(dir, "psql"), 0o755);
  vi.stubEnv("PATH", `${dir}:${process.env.PATH}`);
  return () => readFileSync(calls, "utf8").split("\n").length - 1;
}

afterEach(() => vi.unstubAllEnvs());

describe("store", () => {
  it("waits and tries a refused connection again", async () => {
    const calls = fakePsql([2, 2]);
    expect(await store("url", [1, 1, 1]).read()).toEqual({ handled: [], devices: [], alerts: [] });
    expect(calls()).toBe(3);
    expect(RETRY_WAITS_MS.reduce((a, b) => a + b)).toBeLessThan(5 * 60_000);
  });

  it("gives up after the last wait, and never retries a failed statement", async () => {
    const refused = fakePsql([2, 2, 2]);
    await expect(store("url", [1]).read()).rejects.toThrow("read: psql exit 2");
    expect(refused()).toBe(2);
    const broken = fakePsql([3]);
    await expect(store("url", [1]).read()).rejects.toThrow("read: psql exit 3");
    expect(broken()).toBe(1);
  });

  it("names a full database, and passes on none of psql's words", async () => {
    fakePsql([2, 2], "FATAL: too many connections for role job_writer at host secret-host");
    const error = await store("url", [1]).read().catch((e: Error) => e.message);
    expect(error).toBe("read: database busy");
  });
});
