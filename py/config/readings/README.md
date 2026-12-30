# Reading new company calls in a Claude session

For the calls the phone alert says are waiting. No money is spent. Nothing here reaches production until
`../readings.yaml` lists the task (its trial must pass first).

1. **Which calls.** On dev (the read-only Supabase connector), after a dev run that fetched them with AI off:

       select ev.slug, ec.fiscal_label, co.fy_end_month, ec.call_date, d.id as document_id
         from equity.earnings_call ec
         join core.event ev on ev.id = ec.event_id
         join core.document d on d.id = ec.transcript_document_id
         left join equity.company co on co.entity_id = ec.entity_id
        where ev.status = 'stored' and not exists (select 1 from core.ai_output o
                where o.document_id = d.id and o.task = 'guidance_extraction');

2. **The text and its hash** (`:id` is the document):

       select string_agg(body, '' order by chunk_no) as text,
              encode(sha256(convert_to(string_agg(body, '' order by chunk_no), 'UTF8')), 'hex') as text_sha256
         from core.chunk where document_id = :id;

3. **Targets.** Follow `../prompts/guidance_extraction/v1.md` word for word, answering as `schema.json`. The roles it
   speaks of are `select turn_no, role, speaker, char_start, char_end from equity.call_turn where document_id = :id
   order by turn_no;` (offsets count characters from 0).

   **Also, for every item.** These come from the trial of 30 Dec 2026 and override the prompt where they differ.
   - Read the analyst's question whole before recording an answer. If the question or the answer is about a segment,
     region, subsidiary or product line, `scope_text` names it: never record a part as the whole company.
   - Constant-currency, organic or adjusted growth is `metric` `other`, even when those words are elsewhere in the turn.
   - A change in the level of a measure ("$10 per ton higher", "cost up by Rs 130", "a $300 million release of working
     capital") is `kind` `direction` with no figure: `value` is never a difference.
   - What is to be added, built or opened is **not** such a change: keep its figure ("450 beds by FY30", "3.5 GW more this
     year", "100 new stores", "a target of 80,000 a month"). Choose `metric_text` and `quote` so they say it is new or added.
   - A target management raises or cuts keeps the **new figure** ("9.5 GW, now close to 8" is 8). Never `direction` for a
     revision; `direction` says which way the measure itself moves.
   - Total income is not revenue: `other`, or no stated figure. Rupees that aren't crore (per ton, per share) are `unit` `other`.
   - "Next quarter" and "next year" count from the call's date, checked against the rest of the call. "Q3 or Q4" is the
     second half, not the whole year. If the call gives two dates for one aim, `undated`.
   - `comparison`, `growth_basis` and the period are set only when said. A run rate is not a period's total: `undated`.
   - A count, a multiple or a physical quantity (stores, megawatts, vehicles, "2.5x") has `unit` `other`. Without a
     unit the loader drops it.
   - The quote names the measure and gives a figure or a direction. "Momentum" or "in line with X" alone is no target.
   - Spending on plant and equipment is `capex`, not `other`.

4. **Tone.** Follow `../prompts/call_tone/v3.md`. The numbered passages, in order (a chunk wholly inside one
   management turn, 40 words or more):

       select row_number() over (order by c.chunk_no) as p, t.section, t.speaker, c.body
         from core.chunk c join equity.call_turn t on t.document_id = c.document_id and t.role = 'management'
          and t.char_start <= c.char_start and c.char_start + length(rtrim(c.body, E' \n\r\t')) <= t.char_end
        where c.document_id = :id and t.section in ('opening', 'qa', 'closing')
          and array_length(regexp_split_to_array(btrim(c.body, E' \n\r\t'), '\s+'), 1) >= 40
        order by c.chunk_no;

5. **Write and pack.** The shape is at the top of `py/src/ft/ai/readings.py`. Keep the clear file outside the repo
   (it holds transcript text). Copy `quote`, `metric_text`, `period_text` and `scope_text` from the transcript. Then:

       uv run --locked python -m ft.ai.readings pack /tmp/clear.json config/readings/2027-01-05-calls.json

6. **Second check** (before production): a fresh session reads the same calls, checks every item, drops what it
   disputes and adds `checked_by`. It corrects by the rules of step 3, and never removes a figure except under them.

7. Commit the packed file. `equity.calls_ai` loads it on its next run; the run's `session_readings` check names any
   call it left out and why.
