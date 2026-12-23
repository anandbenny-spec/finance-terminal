// The Calls rebuild timer (#620): a Cloudflare Worker whose only job is to start the calls-worker workflow on GitHub.
// Anand chose it on 23 Dec 2026 so that pg_net stays off (CLAUDE.md §4). It holds one secret, a GitHub token limited to
// this repository's Actions, and has no route, no database access and no copy of any page.
const url = "https://api.github.com/repos/anandbenny-spec/finance-terminal/actions/workflows/calls-worker.yml/dispatches";

export async function startWorkflow(env, request = fetch) {
  if (!env.GITHUB_ACTIONS_TOKEN) throw Error("GITHUB_ACTIONS_TOKEN is not set");
  const response = await request(url, {
    method: "POST",
    headers: {
      accept: "application/vnd.github+json",
      authorization: `Bearer ${env.GITHUB_ACTIONS_TOKEN}`,
      "content-type": "application/json",
      "user-agent": "finance-terminal-calls-timer",
      "x-github-api-version": "2022-11-28",
    },
    body: JSON.stringify({ ref: "main", inputs: { target: "production" } }),
    signal: AbortSignal.timeout(10_000),
  });
  // The status only: GitHub's answer never needs to reach a log.
  if (!response.ok) throw Error(`GitHub answered ${response.status}`);
}

const timer = {
  // A failed start shows in Cloudflare's log. The next tick tries again, and the workflow's dead-man check emails Anand
  // when no run has emptied the queue in time, whichever part stopped.
  scheduled(_event, env, context) {
    context.waitUntil(startWorkflow(env));
  },
};
export default timer;
