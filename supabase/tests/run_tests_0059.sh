#!/bin/bash
# Tests for 0059 (#620; Anand, 23 Dec 2026): ordinary data updates keep the last Calls page for at most 2 hours, and gates,
# suppressions, withdrawn publications and corrections remove it at once. Run after the other scripts on the same fresh
# database. py/tests/test_calls_data_grace.py runs the real daily tasks against the same rule. Each case is its own
# transaction, rolled back.
H="-h ${PGHOST:-localhost} -p ${PGPORT:-5432} -d ${PGDATABASE:-ft} -X -A -t -q"
pass=0; fail=0
check() { if [[ "$2" == "$3" ]]; then echo "PASS  $1"; pass=$((pass+1)); else echo "FAIL  $1"; echo "      got: $2"; fail=$((fail+1)); fi; }

# One company with a published call, its transcript, summary, figure, targets, results filing and price move, and three
# prepared pages: the company's, another company's (which reads the earnings list, as an empty page does) and the list.
SETUP="begin;
insert into core.entity (kind, slug, name, market, currency, is_published) values
  ('company', 't59-co', 'T59 Ltd', 'IN', 'INR', true), ('company', 't59-other', 'T59 Other Ltd', 'IN', 'INR', true);
insert into equity.company (entity_id) select id from core.entity where slug like 't59-%';
insert into core.event (event_type, entity_id, slug, title, starts_on, occurs_at, status, source_id, is_published)
  select v.t, e.id, v.slug, v.slug, '2026-10-20', '2026-10-20 12:00+00', v.status, (select id from core.source where key = 'nse'), v.shown
  from core.entity e, (values ('earnings_call', 't59-call', 'stored', true), ('earnings_call', 't59-next', 'stored', false),
    ('earnings_call', 't59-web', 'on_company_website', true), ('results_filing', 't59-results', 'filed', true),
    ('corporate_action', 't59-dividend', 'announced', true)) v(t, slug, status, shown) where e.slug = 't59-co';
insert into core.event (event_type, entity_id, slug, title, starts_on, status, is_published)
  select 'policy_meeting', id, 't59-meeting', 'Meeting', '2026-12-04', 'scheduled', true from core.entity where kind = 'central_bank' limit 1;
insert into policy.meeting (event_id, kind, is_rate_decision) select id, 'scheduled', true from core.event where slug = 't59-meeting';
insert into core.document (doc_type, entity_id, event_id, title, source_id, external_key, source_url, char_count, text_sha256, is_published)
  select v.t, e.entity_id, e.id, v.k, e.source_id, v.k, 'https://example.com/' || v.k, 60, sha256(v.k::bytea), v.shown
  from (values ('call_transcript', 't59-call', 't59-doc', true), ('call_transcript', 't59-next', 't59-doc-next', false),
    ('results_xbrl', 't59-results', 't59-xbrl', false)) v(t, ev, k, shown) join core.event e on e.slug = v.ev;
insert into core.chunk (document_id, chunk_no, char_start, char_end, body)
  select id, 0, 0, 60, repeat('x', 60) from core.document where external_key in ('t59-doc', 't59-doc-next');
insert into equity.corporate_action (event_id, kind, ex_date, subject, exchange)
  select id, 'dividend', '2026-12-23', 'Dividend', 'NSE' from core.event where slug = 't59-dividend';
insert into equity.filing (document_id, entity_id, event_id, basis, format, period_end, source_url, exchange)
  select d.id, d.entity_id, d.event_id, 'consolidated', 'ind_as', '2026-09-30', d.source_url, 'NSE' from core.document d where external_key = 't59-xbrl';
insert into equity.earnings_call (event_id, entity_id, fiscal_label, period_end, season_key, quarter_source, filed_at, exchange, route, transcript_document_id)
  select e.id, e.entity_id, v.label, v.ends::date, v.season, 'text', now(), 'NSE', v.route, d.id
  from (values ('t59-call', 'Q2 FY27', '2026-09-30', 'q2-fy27', 'exchange_pdf'), ('t59-next', 'Q3 FY27', '2026-12-31', 'q3-fy27', 'exchange_pdf'),
    ('t59-web', 'Q1 FY27', '2026-06-30', 'q1-fy27', 'none')) v(slug, label, ends, season, route)
  join core.event e on e.slug = v.slug left join core.document d on d.event_id = e.id;
insert into core.ai_output (task, document_id, content, body, model, prompt_key, prompt_version, input_sha256, scope)
  select 'guidance_extraction', d.id, '{}', v.b, 'test', 'guidance_extraction', 'v1', sha256('t59'::bytea), v.scope
  from core.document d, (values ('t59-out', ''), ('t59-draft', 'other')) v(b, scope) where d.external_key = 't59-doc';
insert into core.ai_citation (ai_output_id, citation_no, claim_path, kind, document_id, char_start, char_end, verified)
  select id, 1, '/targets/0', 'document_span', document_id, 0, 60, true from core.ai_output where body in ('t59-out', 't59-draft');
update core.ai_output set status = 'published' where body = 't59-out';
insert into equity.guidance (call_event_id, entity_id, ai_output_id, citation_no, document_id, char_start, char_end, metric, metric_label, metric_text, kind, value, unit, period_kind, target_start, target_end, vintage_date, speaker_role)
  select e.id, e.entity_id, o.id, 1, o.document_id, 0, 60, 'revenue_growth', 'Revenue growth', v.m, 'point', 10, 'pct', 'year', '2026-04-01', '2027-03-31', '2026-10-20', 'management'
  from core.event e, core.ai_output o, (values ('t59-pending'), ('t59-scored')) v(m) where e.slug = 't59-call' and o.body = 't59-out';
insert into equity.guidance_outcome (guidance_id, target_key, is_first, revision, outcome, reason, inputs, rule_version, actual)
  select id, metric_text, true, 'first', case metric_text when 't59-pending' then 'pending' else 'delivered' end,
    case metric_text when 't59-pending' then 'period not over' end, '{}', '1', case metric_text when 't59-scored' then 11 end
  from equity.guidance where metric_text like 't59-%';
insert into ops.job_run (workflow, trigger, runner) values ('daily', 'cli', 'local');
insert into ops.task_run (job_run_id, task_key, status) select max(j.id), (select min(key) from ops.task), 'success' from ops.job_run j;
insert into core.raw_file (object_key, source_id, sha256, bytes, media_type, fetched_at, task_run_id)
  select 't59/raw', s.id, sha256('t59'::bytea), 0, 'text/csv', now(), (select max(id) from ops.task_run) from core.source s where s.key = 'nse';
insert into core.observation (series_id, obs_date, value, task_run_id)
  select s.id, v.d::date, 100, (select max(id) from ops.task_run) from core.series s, (values ('2036-01-01'), ('2036-01-02')) v(d) where s.key = 'yf.^NSEI';
insert into equity.price_daily (entity_id, trade_date, exchange, series, close, raw_file_id, task_run_id)
  select e.id, '2036-01-01', 'NSE', 'EQ', 100, (select id from core.raw_file where object_key = 't59/raw'), (select max(id) from ops.task_run) from core.entity e where e.slug = 't59-co';
insert into core.event_reaction (event_id, entity_id, window_key, source_id, pre_date, post_date, pre_value, post_value, change, change_unit, value_basis, task_run_id)
  select ev.id, c.id, 'd1', (select id from core.source where key = 'nse'), '2026-10-20', '2026-10-21', 100, 101, 1, 'pct', 'adjusted_close', (select max(id) from ops.task_run)
  from core.event ev, core.entity c where ev.slug in ('t59-results', 't59-meeting') and c.slug = 't59-co';
insert into core.task_freshness (task_key, label, status, last_checked_at, last_success_at)
  select min(key), 'T59', 'ok', now(), now() from ops.task on conflict (task_key) do update set label = 'T59', status = 'ok';"
# the trigger moves a scope once per transaction, so a case starts by ageing it, as a later transaction would find it
AGE="update calls_delivery.revision set changed_xid = '1'::xid8, withdrawn_xid = '1'::xid8 where scope in ('t59-co', 't59-other', '@shared', '@earnings');"
PAGES="delete from calls_delivery.manifest where build_id = 'b59';
insert into calls_delivery.manifest (build_id, scope, revision, shared_revision, discovery_revision, company_exists, render_token, valid_until)
  select 'b59', r.scope, r.revision, s.revision, case r.scope when 't59-other' then l.revision end, true, 1, now() + interval '9 hours'
  from calls_delivery.revision r, calls_delivery.revision s, calls_delivery.revision l
  where r.scope in ('t59-co', 't59-other', '@earnings') and s.scope = '@shared' and l.scope = '@earnings';"
# a page's state as the reader's login sees it: gone, kept (for how long) or current. @earnings, t59-co, t59-other
STATE="set local role calls_artifact_reader;
select coalesce(string_agg(case when m.scope is null then 'gone' when not m.superseded then 'current' when m.valid_until <= clock_timestamp() + interval '2 hours' then 'kept' else 'too long' end, ' ' order by v.o), '')
  from (values (1, '@earnings'), (2, 't59-co'), (3, 't59-other')) v(o, scope) left join calls_delivery.current_manifest m on m.build_id = 'b59' and m.scope = v.scope;
reset role;"
RUN() { psql $H -U postgres -v ON_ERROR_STOP=1 2>&1 <<<"$SETUP $AGE $PAGES $1 $STATE rollback;" | awk '/ERROR/ { print; found = 1; exit } { last = $0 } END { if (!found) print last }'; }
# how long ago the first change came, as if time had passed: moves the recorded start of every revision back
PASS_TIME() { echo "update calls_delivery.change set changed_at = changed_at - interval '$1' where scope in ('t59-co', 't59-other', '@shared', '@earnings');"; }
T="(select max(id) from ops.task_run)"
# the next membership snapshot of the Nifty 50, without t59-co
LEAVES="insert into equity.index_membership (index_entity_id, snapshot_date, entity_id, raw_file_id) select i.id, '2036-01-03', c.id, (select id from core.raw_file where object_key = 't59/raw') from core.entity i, core.entity c where i.kind = 'index' and i.slug = 'nifty-50' and c.slug = 't59-other';"
CO="(select id from core.entity where slug = 't59-co')"
EV() { echo "(select id from core.event where slug = '$1')"; }
DOC() { echo "(select id from core.document where external_key = '$1')"; }

check "with nothing changed, every page is current" "$(RUN '')" "current current current"

# ---- what a normal weekday load writes: every page stays up
FRESH="update core.task_freshness set last_checked_at = clock_timestamp() + interval '1 minute', last_success_at = clock_timestamp() where label = 'T59';"
OBS="insert into core.observation (series_id, obs_date, value, task_run_id) select id, '2036-01-03', 101, $T from core.series where key = 'yf.^NSEI';"
PRICE="insert into equity.price_daily (entity_id, trade_date, exchange, series, close, raw_file_id, task_run_id) select $CO, '2036-01-02', 'NSE', 'EQ', 101, (select id from core.raw_file where object_key = 't59/raw'), $T;"
ACTION="insert into core.event (event_type, entity_id, slug, title, starts_on, status, is_published) values ('corporate_action', $CO, 't59-new-dividend', 'Dividend', '2026-12-23', 'effective', true);
insert into equity.corporate_action (event_id, kind, ex_date, subject, exchange) values ($(EV t59-new-dividend), 'dividend', '2026-12-23', 'Dividend', 'NSE');"
check "a task's freshness keeps every page" "$(RUN "$FRESH")" "kept kept kept"
check "a task that failed keeps every page too" "$(RUN "update core.task_freshness set status = 'failed' where label = 'T59';")" "kept kept kept"
check "new observations keep every page" "$(RUN "$OBS")" "kept kept kept"
check "a new closing price keeps the company's page and touches no other" "$(RUN "$PRICE")" "current kept current"
check "a new corporate action keeps the company's page" "$(RUN "$ACTION")" "current kept current"
check "an announced action taking effect keeps it" "$(RUN "update core.event set status = 'effective' where slug = 't59-dividend';")" "current kept current"
check "an applied price factor keeps it" "$(RUN "insert into equity.adjustment_factor (event_id, entity_id, ex_date, price_factor, method, status) values ($(EV t59-dividend), $CO, '2026-12-23', 0.5, 'ratio', 'applied');")" "current kept current"
check "a whole weekday load keeps every page" "$(RUN "$OBS $FRESH $PRICE $FRESH $ACTION $FRESH")" "kept kept kept"

# ---- what the weekly load adds
check "a scheduled meeting added or held keeps every page" "$(RUN "update core.event set status = 'held' where slug = 't59-meeting';")" "kept kept kept"
check "a rate decision's move, which Calls doesn't show, keeps the page when it's rewritten or deleted" "$(RUN "update core.event_reaction set change = 2 where event_id = $(EV t59-meeting); $AGE delete from core.event_reaction where event_id = $(EV t59-meeting);")" "current kept current"
check "a filing parsed for the first time keeps the page" "$(RUN "update equity.filing set parse_status = 'parsed', parse_note = 'v1', parser_version = '1' where document_id = $(DOC t59-xbrl);")" "current kept current"
check "a new call published keeps the pages that read it" "$(RUN "update core.document set is_published = true where external_key = 't59-doc-next'; update equity.earnings_call set words = 900, unknown_role_share = 0.1, analysis_version = '1' where event_id = $(EV t59-next); update core.event set is_published = true where slug = 't59-next';")" "kept kept kept"
check "a call that gains its published transcript keeps them" "$(RUN "update core.document set is_published = true where external_key = 't59-doc-next'; update core.event set status = 'stored' where slug = 't59-web'; update equity.earnings_call set route = 'exchange_pdf', words = 900, transcript_document_id = $(DOC t59-doc-next) where event_id = $(EV t59-web);")" "kept kept kept"
check "a company leaving the Nifty 50, which arrives as new membership rows, keeps them" "$(RUN "$LEAVES")" "kept kept kept"
check "a change to only what a score was worked out from keeps the company's page" "$(RUN "update equity.guidance_outcome set inputs = '{\"a\": 2}' where target_key = 't59-scored';")" "current kept current"
check "so does a new market map or rule version, on a scored target and on a pending one" "$(RUN "update equity.guidance_outcome set map_version = 'm2', rule_version = '2' where target_key in ('t59-scored', 't59-pending');")" "current kept current"
check "a new AI output published for the first time keeps them" "$(RUN "update core.ai_output set status = 'published' where body = 't59-draft';")" "kept kept kept"
check "a pending target scored keeps them" "$(RUN "update equity.guidance_outcome set outcome = 'delivered', relation = 'at_or_past', actual = 11, base = 1, reason = null, inputs = '{\"a\": 1}', counted = true where target_key = 't59-pending';")" "current kept current"

# ---- withdrawals: at once, whatever grace is left
check "a gate removes every page" "$(RUN "update core.field_policy set status = case status when 'hidden' then 'labelled' else 'hidden' end where field_key = 'ai.guidance_extraction';")" "gone gone gone"
check "a gate's label removes every page" "$(RUN "update core.field_policy set label = 't59' where field_key = 'ai.guidance_extraction';")" "gone gone gone"
check "a suppressed source removes every page" "$(RUN "update core.source set is_suppressed = not is_suppressed where key = 'nse';")" "gone gone gone"
check "a call unpublished removes its pages" "$(RUN "update core.event set is_published = false where slug = 't59-call';")" "gone gone gone"
check "a transcript unpublished removes them" "$(RUN "update core.document set is_published = false where external_key = 't59-doc';")" "gone gone gone"
check "a company unpublished removes them" "$(RUN "update core.entity set is_published = false where slug = 't59-co';")" "gone gone gone"
check "a rejected AI output removes them" "$(RUN "update core.ai_output set status = 'rejected', status_reason = 'wrong' where body = 't59-out';")" "gone gone gone"
check "a superseded AI output removes them" "$(RUN "update core.ai_output set status = 'superseded', status_reason = 'newer' where body = 't59-out';")" "gone gone gone"
check "a corrected observation removes every page" "$(RUN "update core.observation set value = 99 where obs_date = '2036-01-02';")" "gone gone gone"
check "a corrected price would remove the company's page (the database already refuses one)" \
  "$(psql $H -U postgres -c "select calls_delivery.removes('equity.price_daily', '{\"close\": 100}', '{\"close\": 99}')" 2>&1)" t
# only equity.guidance_outcome may change its inputs, map_version or rule_version and keep the page; a tone rule changed
# is a new score, so widening that exemption to every table fails here (#620 re-check of 0740933, P3 item 3)
check "a call's tone re-made under a new rule version removes its page" \
  "$(psql $H -U postgres -c "select calls_delivery.removes('equity.call_tone', '{\"event_id\": 1, \"rule_version\": \"1\"}', '{\"event_id\": 1, \"rule_version\": \"2\"}')" 2>&1)" t
check "a corporate action withdrawn removes it" "$(RUN "update core.event set status = 'withdrawn' where slug = 't59-dividend';")" "current gone current"
check "a corporate action corrected removes it" "$(RUN "update equity.corporate_action set ex_date = '2026-12-24' where event_id = $(EV t59-dividend);")" "current gone current"
check "a held price factor removes it" "$(RUN "insert into equity.adjustment_factor (event_id, entity_id, ex_date, method, status, reason) values ($(EV t59-dividend), $CO, '2026-12-23', 'reviewed', 'held', 'check');")" "current gone current"
check "a results filing superseded by its revision removes it" "$(RUN "update core.event set status = 'superseded' where slug = 't59-results';")" "current gone current"
check "a results-day move corrected removes it" "$(RUN "update core.event_reaction set change = 2 where event_id = $(EV t59-results);")" "current gone current"
check "a results-day move deleted removes it" "$(RUN "delete from core.event_reaction where event_id = $(EV t59-results);")" "current gone current"
check "a scored target whose evidence changes with its figure removes it" "$(RUN "update equity.guidance_outcome set inputs = '{\"a\": 2}', actual = 12 where target_key = 't59-scored';")" "current gone current"
check "a scored target changed removes it" "$(RUN "update equity.guidance_outcome set outcome = 'missed' where target_key = 't59-scored';")" "current gone current"
check "a pending target held back removes it" "$(RUN "update equity.guidance_outcome set outcome = 'not_scored', reason = 'scope' where target_key = 't59-pending';")" "current gone current"
check "a pending target re-described removes it" "$(RUN "update equity.guidance_outcome set revision = 'cut' where target_key = 't59-pending';")" "current gone current"
check "a target marked as a duplicate, which hides it, removes its pages" "$(RUN "update equity.guidance set duplicate_of = (select id from equity.guidance where metric_text = 't59-scored') where metric_text = 't59-pending';")" "gone gone gone"
check "a call set aside with a reason removes its pages" "$(RUN "update equity.earnings_call set status_reason = 'general_meeting' where event_id = $(EV t59-call);")" "gone gone gone"
check "a call's quarter corrected removes them" "$(RUN "update equity.earnings_call set fiscal_label = 'Q4 FY26' where event_id = $(EV t59-call);")" "gone gone gone"
check "transcript text replaced removes them" "$(RUN "delete from core.chunk where document_id = $(DOC t59-doc); insert into core.chunk (document_id, chunk_no, char_start, char_end, body) select $(DOC t59-doc), 0, 0, 60, repeat('y', 60);")" "gone gone gone"
check "a new version of a published transcript removes them" "$(RUN "insert into core.document (doc_type, entity_id, event_id, title, source_id, external_key, source_url, version_no, supersedes_id, char_count, text_sha256, is_published) select doc_type, entity_id, event_id, title, source_id, external_key, source_url, 2, id, 60, sha256('v2'::bytea), true from core.document where external_key = 't59-doc';")" "gone gone gone"
check "a call linked to a transcript that isn't published removes its pages" "$(RUN "update core.event set status = 'stored' where slug = 't59-web'; update equity.earnings_call set route = 'exchange_pdf', words = 900, transcript_document_id = $(DOC t59-doc-next) where event_id = $(EV t59-web);")" "gone gone gone"
check "so does the link on its own" "$(RUN "update equity.earnings_call set transcript_document_id = $(DOC t59-doc-next) where event_id = $(EV t59-web);")" "gone gone gone"
check "emptying a watched table removes every page" "$(RUN "truncate equity.transcript_page;")" "gone gone gone"
check "a meeting moved or cancelled removes every page" "$(RUN "update core.event set starts_on = '2026-12-05' where slug = 't59-meeting';")" "gone gone gone"

# ---- the two kinds together, and the limit
check "a withdrawal after an ordinary change in the same transaction still acts at once" "$(RUN "$FRESH $OBS update core.observation set value = 99 where obs_date = '2036-01-02';")" "gone gone gone"
check "a withdrawal before one does too" "$(RUN "update core.observation set value = 99 where obs_date = '2036-01-02'; $FRESH")" "gone gone gone"
check "a withdrawal during the 2 hours acts at once" "$(RUN "$FRESH $(PASS_TIME '10 minutes') $AGE update core.source set is_suppressed = not is_suppressed where key = 'nse';")" "gone gone gone"
check "an ordinary change after a withdrawal brings nothing back" "$(RUN "update core.observation set value = 99 where obs_date = '2036-01-02'; $AGE $FRESH")" "gone gone gone"
check "a page is kept for 1 hour 59 minutes" "$(RUN "$FRESH $(PASS_TIME '1 hour 59 minutes')")" "kept kept kept"
check "and not for 2 hours" "$(RUN "$FRESH $(PASS_TIME '2 hours')")" "gone gone gone"
check "repeated updates can't extend it: one every 30 minutes, gone 2 hours after the first" \
  "$(RUN "$FRESH $(for i in 1 2 3; do echo "$(PASS_TIME '30 minutes') $AGE update core.task_freshness set last_checked_at = last_checked_at + interval '1 hour' where label = 'T59';"; done) $(PASS_TIME '30 minutes')")" "gone gone gone"
check "updates of different kinds can't extend it either" \
  "$(RUN "$PRICE $(PASS_TIME '1 hour') $AGE $FRESH $(PASS_TIME '1 hour')")" "kept gone kept"
check "a long run of updates past the pruning age doesn't bring it back" \
  "$(RUN "$FRESH $(PASS_TIME '4 hours') $AGE update core.task_freshness set last_checked_at = last_checked_at + interval '1 hour' where label = 'T59';")" "gone gone gone"
check "a page whose own expiry is sooner still ends then" "$(RUN "update calls_delivery.manifest set valid_until = now() - interval '1 second' where build_id = 'b59'; $FRESH")" "gone gone gone"
check "a page prepared after the change is current again" "$(RUN "$FRESH $PAGES")" "current current current"
check "a load that rolls back leaves every page current" "$(RUN "savepoint s; $FRESH $PRICE rollback to savepoint s;")" "current current current"
check "a page with no record of when it was superseded isn't served" "$(RUN "$FRESH delete from calls_delivery.change where scope = '@shared';")" "gone gone gone"

# ---- anything unrecognised, and who may do what
Q() { psql $H -U postgres -v ON_ERROR_STOP=1 -c "$1" 2>&1 | tail -1; }
check "every watched table has the truncate trigger" \
  "$(Q "select count(*) filter (where tgname = 'calls_revision') - count(*) filter (where tgname = 'calls_truncate') || ' ' || (count(*) filter (where tgname = 'calls_truncate') > 0)::text from pg_trigger where not tgisinternal")" "0 true"
check "a table the rule doesn't name is a withdrawal" "$(Q "select calls_delivery.removes('equity.new_table', null, '{\"id\": 1}')")" t
# every nullable column of every watched table, filled in on a row a visitor can see: the ones that keep the page
FILL="select string_agg(k, ' ' order by k) from (select n.nspname || '.' || c.relname || '.' || a.attname as k, calls_delivery.removes(n.nspname || '.' || c.relname,
    v.b || jsonb_build_object(a.attname, null), v.b || jsonb_build_object(a.attname, '1')) as removes
  from pg_trigger t join pg_class c on c.oid = t.tgrelid join pg_namespace n on n.oid = c.relnamespace
  join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped and not a.attnotnull
  cross join (select '{\"is_published\": true, \"status\": \"published\", \"outcome\": \"delivered\"}'::jsonb as b) v
  where t.tgname = 'calls_revision' and n.nspname || '.' || c.relname <> 'core.task_freshness') x where not removes"
check "only these fields may be filled in without removing the page" "$(Q "$FILL")" "$(tr '\n' ' ' <<'LIST' | sed 's/ $//'
core.ai_output.task_run_id
core.document.chunked_at
core.document.extracted_at
core.document.extractor_version
core.document.published_at
core.entity.short_name
core.event.ends_on
core.event.occurs_at
core.event.source_id
core.event.source_url
equity.company.bse_code
equity.company.cik
equity.company.isin
equity.company.listed_on
equity.company.nse_industry
equity.company.nse_symbol
equity.company.peer_group_key
equity.company.ticker
equity.corporate_action.record_date
equity.earnings_call.analysis_version
equity.earnings_call.call_date
equity.earnings_call.call_date_source
equity.earnings_call.company_url
equity.earnings_call.cover_letter_document_id
equity.earnings_call.filing_key
equity.earnings_call.filing_url
equity.earnings_call.guidance_targets
equity.earnings_call.parser_version
equity.earnings_call.results_event_id
equity.earnings_call.transcript_document_id
equity.earnings_call.unknown_role_share
equity.earnings_call.words
equity.filing.audited
equity.filing.event_id
equity.filing.filed_at
equity.filing.filing_date
equity.filing.fy_end
equity.filing.fy_start
equity.filing.parse_note
equity.filing.parser_version
equity.guidance.forecast_series_id
equity.guidance_outcome.map_version
policy.meeting.has_press_conference
policy.meeting.meeting_no
policy.meeting.minutes_due_on
LIST
)"
check "every table 0058 watches is named by the rule or always a withdrawal" \
  "$(Q "select count(*) from pg_trigger t join pg_class c on c.oid = t.tgrelid join pg_namespace n on n.oid = c.relnamespace where t.tgname = 'calls_revision' and n.nspname || '.' || c.relname not in ('core.field_policy', 'core.source', 'equity.adjustment_factor') and calls_delivery.removes(n.nspname || '.' || c.relname, null, '{\"id\": 1}')")" 0
check "0058's invalidate, called by hand, is a withdrawal" "$(RUN "do \$\$ begin perform calls_delivery.invalidate(array['t59-co']); end \$\$;")" "current gone current"
check "the change table has row-level security" "$(Q "select relrowsecurity from pg_class where oid = 'calls_delivery.change'::regclass")" t
check "no other role can read or write it" \
  "$(Q "select count(*) from unnest(array['anon', 'authenticated', 'job_writer', 'sql_reader', 'calls_artifact_reader', 'calls_artifact_worker']) r, unnest(array['select', 'insert', 'update', 'delete']) p where has_table_privilege(r, 'calls_delivery.change', p)")" 0
check "the reader can't see page_state, the worker can" \
  "$(Q "select has_table_privilege('calls_artifact_reader', 'calls_delivery.page_state', 'select') || ' ' || has_table_privilege('calls_artifact_worker', 'calls_delivery.page_state', 'select')")" "false true"
check "no visitor or job role can call the new functions" \
  "$(Q "select count(*) from unnest(array['anon', 'authenticated', 'job_writer', 'calls_artifact_reader', 'calls_artifact_worker']) r, unnest(array['calls_delivery.invalidate(text[], boolean)', 'calls_delivery.invalidate(text[])', 'calls_delivery.removes(text, jsonb, jsonb)', 'calls_delivery.changed()']) f where has_function_privilege(r, f, 'execute')")" 0
echo "passed $pass, failed $fail"
[ "$fail" -eq 0 ]
