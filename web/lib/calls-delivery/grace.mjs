// Anand, 23 Dec 2026 (#620): when only the clock has expired a page, keep serving it for at most 2 hours while its
// replacement is prepared. A gate, a suppressed source, a withdrawn publication or a correction removes it at once.
//
// The same limit holds when ordinary new data arrives (Anand, 23 Dec 2026). That half is the database's (0059, whose
// `interval '2 hours'` must match this): it counts from the first change the page lacks, so later ones can't lengthen it.
//
// The reader's login can't see an expired manifest, so the grace is written by the worker: `valid_until` holds the
// clock deadline plus this, and a page is due for its rebuild from the deadline itself (queue.mjs).
export const CLOCK_GRACE_MS = 2 * 60 * 60 * 1000;
