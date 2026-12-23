// Anand, 23 Dec 2026 (#620): when only the clock has expired a page, keep serving it for at most 2 hours while its
// replacement is prepared. Changed data, a suppressed source and a closed gate move a revision, and the reader's view
// (0058) compares revisions on every request, so those still withdraw a page at once.
//
// The reader's login can't see an expired manifest, so the grace is written by the worker: `valid_until` holds the
// clock deadline plus this, and a page is due for its rebuild from the deadline itself (queue.mjs).
export const CLOCK_GRACE_MS = 2 * 60 * 60 * 1000;
