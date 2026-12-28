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

## What code decides
Some parts of the rubric are counted, and code decides them, the same way for every judge and every run. Give no verdict on them, and don't count copied words: the round adds code's verdicts to yours. Only the parts listed here are code's in this round. Where a rubric line's tag names another code check (roles, scope and cause words, future periods, short answers), that check runs on the writer's output, not in this round, so those are yours.
- Line 1: whether every figure's digits, and any label, ordinal or multiple (Q2, FY27, 3rd, 1.5x), are in a quote. Its units, decimals and rounding are yours.
- Line 3: for the words in the quote, whether a listed hedge is kept and none is made firmer or weaker, in a management or unknown bullet, and whether an extent word is kept, in every bullet.
- Line 5: whether the text of a management or unknown bullet names a base for each change it gives with a figure. Whether the quote gives that base is yours.
- Line 6: whether an analysts bullet's quote holds the question or a request.
- Line 7: how many words the text copies in a row. BORDERLINE is code's verdict on that count, so you don't use it. The 40-word limit and plain English are yours.
- Line 9: the counts.
Everything else on these lines is yours: for example any hedge not in line 3's list, every hedge in an analysts bullet, a warning or limit in the passage outside the quote, an analysts bullet's base, or the subject, measure and period of a figure. If a counted part looks wrong to you, say so in a NOTE, and don't fail the bullet for it.

## How to give verdicts
For each bullet, read its text and its quotes, find the quotes in the transcript, and read the passage the rubric defines: the quote's sentences with the sentence just before and just after each, in the same turn. Test the bullet against rubric lines 1 to 7 on that passage alone.
- PASS: it meets every line, on the parts that are yours.
- FAIL: it breaks a line; name the line's number. Where it breaks several, name the lowest-numbered and give the others in the reason.
- Where you can't tell whether a bullet meets a line, use the rubric's rule for doubt and decide PASS or FAIL. Then record a reading (below).
- NOTE: something seems wrong that no rubric line covers. Don't fail the bullet for it. Describe it in one sentence, so the owner can decide whether the rubric needs a new line.

Then give the call one coverage verdict on line 8: PASS or FAIL, naming which of (a), (b) or (c) is missing. Line 9 is checked by code.

## Readings
A reading is any point where the rubric's words didn't settle a verdict and you had to choose what they mean: how far a word reaches, whether a case counts, which of two lines applies. Record every one, each time it decides a verdict, even where you used the rule for doubt. A reading is about the rubric, not about one summary: a summary's fault that no line covers is a NOTE. Readings are how the owner finds the gaps in the rubric, so list them all, including ones that feel obvious.

## What to write
For each call, add to results/judge-results.json, a list with one entry per call:
{"call": "<folder name>", "bullets": [{"n": 1, "verdict": "PASS|FAIL", "line": <rubric line number or null>, "reason": "<one sentence>", "note": "<one sentence, or empty>", "reading": "<one sentence, or empty>"}], "coverage": "PASS|FAIL", "coverage_reason": "<one sentence, or empty>", "coverage_reading": "<one sentence, or empty>"}

Number bullets from 1 in reply.json's order. Write every reason in your own words. Quote at most 7 words of the transcript in any reason.

When all calls are done, write results/judge-summary.md with:
- the model you ran on, and the time you finished
- a table: call, bullets, PASS, FAIL, NOTE, coverage
- one line per FAIL or NOTE: call, bullet number, rubric line, reason
- the totals
- every reading you recorded, grouped by rubric line, each with the calls and bullets it decided

A call passes this round only if it has no FAIL bullet, from you or from code, and its coverage verdict is PASS. A BORDERLINE from code doesn't fail a call; the owner decides it. List NOTEs without deciding them. That decision is the owner's too.

Report the totals and the folder path. Don't say which calls you think were written by whom.
