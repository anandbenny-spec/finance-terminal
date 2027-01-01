#!/bin/bash
# Tests for 0073 (the decision-day moves work out the Nifty 50's moves once). The fault only shows with many company rows:
# left inline, the Nifty step read every reaction of a decision again for each company, which no few-row test can see. So
# this seeds 40 decisions x 50 companies x 2 windows (4,000 rows, named r73-*), reads each view and checks that the
# reactions table is not looked up once per company row.
# Also guards what a rebuilt view can silently lose: 0073's first draft copied 0026's text for the semantic view and so
# dropped 0041's India-only limit while every other test passed (0041's checks run on their own database).
H="-h ${PGHOST:-localhost} -p ${PGPORT:-5432} -d ${PGDATABASE:-ft} -X -A -t -q"
as_pg()   { psql $H -U postgres -c "$1" 2>&1; }
as_role() { psql $H -U postgres -c "set role $1; $2" 2>&1 | grep -v '^SET$'; }
as_anon() { as_role anon "$1"; }
pass=0; fail=0
check() { if [[ "$2" =~ $3 ]]; then echo "PASS  $1"; pass=$((pass+1)); else echo "FAIL  $1"; echo "      got: $2"; fail=$((fail+1)); fi; }

NIFTY_WAS=$(as_pg "select is_published from core.series where key = 'yf.^NSEI'")
POLICY_WAS=$(as_pg "select status || ' ' || label from core.field_policy where field_key = 'equity.rate_sensitivity'")

cleanup() {
  as_pg "delete from core.event_reaction where event_id in (select id from core.event where slug like 'r73-%');
         delete from policy.rate_setting where meeting_event_id in (select id from core.event where slug like 'r73-%');
         delete from policy.meeting where event_id in (select id from core.event where slug like 'r73-%');
         delete from core.event where slug like 'r73-%';
         delete from core.document where external_key = 'r73-doc';
         delete from equity.company where entity_id in (select id from core.entity where slug like 'r73-%');
         delete from core.entity where slug like 'r73-%';
         delete from core.observation where task_run_id in (select id from ops.task_run where task_key = 'r73.task');
         delete from ops.task_run where task_key = 'r73.task';
         delete from ops.task where key = 'r73.task';" >/dev/null
  [ -z "$JOB_RUN" ] || as_pg "delete from ops.job_run where id = $JOB_RUN" >/dev/null
}
JOB_RUN=""
cleanup   # a failed earlier run leaves nothing behind

psql $H -U postgres -v ON_ERROR_STOP=1 >/dev/null <<'SQL' || echo "FAIL  setup of the test rows"
update core.series set is_published = true where key = 'yf.^NSEI';
update core.field_policy set status = 'shown' where field_key = 'equity.rate_sensitivity';
insert into ops.task (key, module, description, workflows, min_interval, overdue_after, enabled)
  values ('r73.task', 'test', '0073 test task', '{daily}', '20 hours', '4 days', false);
insert into ops.job_run (workflow, trigger, runner) values ('daily', 'cli', 'local');
insert into ops.task_run (job_run_id, task_key, status) values ((select max(id) from ops.job_run), 'r73.task', 'success');
insert into core.observation (series_id, obs_date, value, task_run_id)
  select (select id from core.series where key = 'yf.^NSEI'), d::date, 15000, (select id from ops.task_run where task_key = 'r73.task')
    from generate_series('2019-01-01'::date, '2022-12-31'::date, '1 day') d
  on conflict do nothing;
insert into core.entity (kind, slug, name, market, currency, is_published)
  select 'company', 'r73-c' || i, 'R73 ' || i, 'IN', 'INR', true from generate_series(1, 50) i;
insert into equity.company (entity_id) select id from core.entity where slug like 'r73-c%';
insert into core.document (doc_type, entity_id, title, source_id, external_key, source_url)
  select (select min(key) from core.doc_type where module = 'policy'), (select id from core.entity where slug = 'fed'),
         'r73 doc', (select id from core.source where key = 'fed'), 'r73-doc', 'https://example.test/r73';
insert into core.event (event_type, entity_id, slug, title, starts_on, occurs_at, status, is_published)
  select 'policy_meeting', (select id from core.entity where slug = 'fed'), 'r73-m' || i, 'r73-m' || i,
         date '2019-02-01' + i * 20, (date '2019-02-01' + i * 20) + time '12:00', 'held', true
    from generate_series(1, 40) i;
insert into policy.meeting (event_id, kind, is_rate_decision)
  select id, 'scheduled', true from core.event where slug like 'r73-%';
insert into policy.rate_setting (meeting_event_id, instrument, value_pct, change_bps, document_id, char_start, char_end)
  select id, 'fed_target_upper', 1, -25, (select id from core.document where external_key = 'r73-doc'), 0, 10
    from core.event where slug like 'r73-%';
insert into core.event_reaction (event_id, series_id, window_key, source_id, pre_date, post_date, pre_value, post_value, change, change_unit, value_basis, task_run_id)
  select e.id, s.id, w, s.source_id, e.starts_on - 1, e.starts_on + 1, 15000, 15000, 1, 'pct', 'observed',
         (select id from ops.task_run where task_key = 'r73.task')
    from core.event e, core.series s, unnest(array['d1','d5']) w where e.slug like 'r73-%' and s.key = 'yf.^NSEI';
insert into core.event_reaction (event_id, entity_id, window_key, source_id, pre_date, post_date, pre_value, post_value, change, change_unit, value_basis, task_run_id)
  select e.id, n.id, w, (select id from core.source where key = 'nse'), e.starts_on - 1, e.starts_on + 1, 100, 100, 2, 'pct', 'adjusted_close',
         (select id from ops.task_run where task_key = 'r73.task')
    from core.event e, core.entity n, unnest(array['d1','d5']) w where e.slug like 'r73-%' and n.slug like 'r73-c%';
-- one published US company that moved on the same 40 decisions
insert into core.entity (kind, slug, name, market, currency, is_published) values ('company', 'r73-us', 'R73 US', 'US', 'USD', true);
insert into core.event_reaction (event_id, entity_id, window_key, source_id, pre_date, post_date, pre_value, post_value, change, change_unit, value_basis, task_run_id)
  select e.id, n.id, 'd1', (select id from core.source where key = 'nse'), e.starts_on - 1, e.starts_on + 1, 100, 100, 3, 'pct', 'adjusted_close',
         (select id from ops.task_run where task_key = 'r73.task')
    from core.event e, core.entity n where e.slug like 'r73-%' and n.slug = 'r73-us';
analyze core.event_reaction; analyze core.event; analyze core.entity; analyze core.series;
analyze policy.meeting; analyze policy.rate_setting; analyze equity.company;
SQL
JOB_RUN=$(as_pg "select job_run_id from ops.task_run where task_key = 'r73.task'")

check "R73-1 a visitor reads all 4,000 seeded moves, each with the Nifty 50's and the excess" \
  "$(as_anon "select count(*), count(nifty_change_pct), count(excess_pct) from api.rate_decision_moves where subject_key like 'r73-c%'")" \
  '^4000\|4000\|4000$'
# The fault itself: going back to core.event_reaction once for every company row. Read from the plan as the most times
# any step that reads that table ran: about once per decision (40) with 0073, once per company row (4,000) without.
# Database pages and rows fetched were tried first and dropped: they depend on which index the planner picks.
loops_check() {  # name, role, view
  local got
  got=$(as_role "$2" "explain (analyze, format json) select * from $3" | python3 -c 'import json, sys
def most(n):
    own = n["Actual Loops"] if n.get("Relation Name") == "event_reaction" else 0
    return max([own] + [most(c) for c in n.get("Plans", [])])
p = json.load(sys.stdin)[0]["Plan"]
rows, loops = int(p["Actual Rows"]), int(most(p))
print("ok" if rows >= 4000 and 0 < loops < rows // 10 else f"loops={loops} rows={rows}")' 2>&1)
  check "$1" "$got" '^ok$'
}
loops_check "R73-2 the api view does not go back to the reactions once per company row" anon api.rate_decision_moves
loops_check "R73-3 the same for the command bar's view" sql_reader semantic.rate_decision_moves

check "R73-4 the command bar's view shows Indian companies only; the api view still holds the US one" \
  "$(as_role sql_reader "select count(*) from semantic.rate_decision_moves where subject_key = 'r73-us'")|$(as_anon "select count(*) from api.rate_decision_moves where subject_key = 'r73-us'")" \
  '^0\|40$'

# Every semantic view's market limit, as the latest migration leaves it. A migration that rebuilds a view from an older
# text, or adds a view, changes this list and fails here. (company_valuations also names 'IN' inside its source check, so
# the two-market filter is looked for first.)
check "R73-5 each semantic view keeps its market limit" \
  "$(as_pg "select string_agg(c.relname || ':' || case when d ~ 'market = ANY \\(ARRAY\\[''IN''::text, ''US''::text\\]\\)' then 'IN+US'
                                                    when d ~ 'market = ''IN''::text' then 'IN' else 'none' end, ' ' order by c.relname)
              from pg_class c join pg_namespace n on n.oid = c.relnamespace, lateral pg_get_viewdef(c.oid) d
             where n.nspname = 'semantic' and c.relkind = 'v'")" \
  '^call_guidance:IN companies:IN\+US company_financials:IN\+US company_valuations:IN\+US earnings_calls:IN market_daily:none policy_meetings:none policy_projections:none policy_votes:none rate_decision_moves:IN value_chain:IN$'

cleanup
as_pg "update core.series set is_published = $NIFTY_WAS where key = 'yf.^NSEI';
       update core.field_policy set status = split_part('$POLICY_WAS', ' ', 1), label = split_part('$POLICY_WAS', ' ', 2)
        where field_key = 'equity.rate_sensitivity';" >/dev/null
echo
echo "passed $pass, failed $fail"
