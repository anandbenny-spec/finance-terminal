// Whether this build serves prepared Calls pages (#620). next.config.ts fixes the answer when the build is made, so a
// build made for prepared pages can't fall back to live renders because a runtime setting went missing.
//
// Off (every ordinary merge; Anand, 23 Dec 2026): Calls and /earnings render as they did before #620, so a build with no
// prepared pages can't answer 503. On: only prepared pages are served, and the renderer is the worker's private process.
export const servesPrepared = (): boolean => process.env.CALLS_PREPARED === "1";

/** True where a Calls page must not render: a prepared build's public server. */
export const rendersWithheld = (): boolean => servesPrepared() && process.env.CALLS_PRIVATE_RENDERER !== "1";
