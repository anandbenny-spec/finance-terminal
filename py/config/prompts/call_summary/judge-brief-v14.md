# Judge brief: call summaries, one blind round ({{ROUND}})

You are the judge for one round. Read this whole brief before you open any call.

## Before you start
1. Say which model you are running on, from your own session details. If it is not a Sonnet model, stop and say so. Judge nothing.
2. Work only from this folder. Do not open any other file, folder, Claude Doc, chat, thread, task, past session or memory note about these summaries. Earlier reviews exist, and this round must not see them.
3. Do not search the web. Judge each summary against its own transcript only.
4. Change no file in calls/. Write only to results/.

## What is in calls/
One folder per call. Each holds:
- request.md: the request the writer got. It holds the writer's rules, this same rubric and the full transcript, with each speaker's role.
- call.json: the same transcript as numbered turns, with roles.
- reply.json: the summary to judge. Each bullet has a list (management, analysts or unknown), its text and its quotes.

Judge one call at a time, in folder order. Finish and save a call's verdicts before you open the next one.

## The rubric
The writer was given this rubric word for word. Judge on it and on nothing else.

{{RUBRIC}}

## How to give verdicts
For each bullet, read its text, find its quotes in the transcript, read the turns around them, then test it against rubric lines 1 to 7.
- PASS: it meets every line.
- BORDERLINE: only where a line names a BORDERLINE band (line 7), or where you can't tell whether it meets a line; name the line.
- FAIL: it breaks a line; name the line's number.
- NOTE: something seems wrong that no rubric line covers. Don't fail the bullet for it. Describe it in one sentence, so the owner can decide whether the rubric needs a new line.

Then give the call one coverage verdict on line 8: PASS or FAIL, naming which of (a), (b) or (c) is missing. Line 9 is checked by code; note it only if a list's count is outside its range.

## What to write
For each call, add to results/judge-results.json, a list with one entry per call:
{"call": "<folder name>", "bullets": [{"n": 1, "verdict": "PASS|BORDERLINE|FAIL", "line": <rubric line number or null>, "reason": "<one sentence>", "note": "<one sentence, or empty>"}], "coverage": "PASS|FAIL", "coverage_reason": "<one sentence, or empty>"}

Number bullets from 1 in reply.json's order. Write every reason in your own words. Quote at most 7 words of the transcript in any reason.

When all calls are done, write results/judge-summary.md with:
- the model you ran on, and the time you finished
- a table: call, bullets, PASS, BORDERLINE, FAIL, NOTE, coverage
- one line per BORDERLINE, FAIL or NOTE: call, bullet number, rubric line, reason
- the totals

A call passes this round only if it has no FAIL bullet and its coverage verdict is PASS. List BORDERLINE bullets and NOTEs without deciding them. That decision is the owner's.

Report the totals and the folder path. Don't say which calls you think were written by whom.
