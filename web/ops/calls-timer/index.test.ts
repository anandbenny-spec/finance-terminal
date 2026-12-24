// The Calls rebuild timer (#620): it starts one workflow, for production, and ships switched off.
import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import timer, { startWorkflow } from "./index.mjs";

const env = { GITHUB_ACTIONS_TOKEN: "test-token" };

describe("the Calls timer", () => {
  it("starts calls-worker on main for production, and sends the token nowhere else", async () => {
    const request = vi.fn<typeof fetch>(async () => new Response(null, { status: 204 }));
    await startWorkflow(env, request);
    expect(request).toHaveBeenCalledTimes(1);
    const [url, init] = request.mock.calls[0];
    expect(url).toBe("https://api.github.com/repos/anandbenny-spec/finance-terminal/actions/workflows/calls-worker.yml/dispatches");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({ ref: "main", inputs: { target: "production" } });
    expect(new Headers(init?.headers).get("authorization")).toBe("Bearer test-token");
  });

  it("fails visibly on a refusal, without repeating what GitHub said", async () => {
    await expect(startWorkflow(env, async () => new Response("private detail", { status: 403 }))).rejects.toThrow(/^GitHub answered 403$/);
    await expect(startWorkflow({}, async () => new Response())).rejects.toThrow("GITHUB_ACTIONS_TOKEN is not set");
  });

  it("answers no web request", () => {
    expect(Object.keys(timer)).toEqual(["scheduled"]);
  });

  it("ships off, with no public address and no secret in its settings", () => {
    const settings = readFileSync(new URL("./wrangler.toml", import.meta.url), "utf8");
    expect(settings).toMatch(/^crons = \[\]$/m);
    expect(settings).toMatch(/^workers_dev = false$/m);
    expect(settings).not.toMatch(/^\s*(?:\[vars\]|routes?\s*=|GITHUB_ACTIONS_TOKEN)/m);
  });
});
