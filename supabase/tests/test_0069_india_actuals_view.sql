-- 0069: api.india_actuals shows policy.actual to visitors, with its source line, and hides it when MoSPI is suppressed.
-- Made-up rows, rolled back.
begin;
create temp table t69 (run bigint) on commit drop;
with j as (insert into ops.job_run (workflow, trigger, runner) values ('daily', 'cli', 'local') returning id),
     r as (insert into ops.task_run (job_run_id, task_key) select id, 'policy.market_series' from j returning id)
insert into t69 select id from r;
insert into policy.actual (variable, period_start, period_end, value, released_on, release_url, base_year, task_run_id)
values ('cpi', '2025-04-01', '2025-04-30', 3.16, '2025-05-13', 'https://www.pib.gov.in/x', '2012', (select run from t69));

select case when bool_and('security_invoker=true' = any(reloptions)) then 'PASS ' else 'FAIL ' end || 'the view runs as its caller'
  from pg_class where oid = 'api.india_actuals'::regclass;

set local role anon;
select case when count(*) = 1 and bool_and(value = 3.16 and attribution = 'Source: MoSPI, via PIB') then 'PASS ' else 'FAIL ' end
       || 'visitors read the figure with its source line' from api.india_actuals;
reset role;

update core.source set is_suppressed = true where key = 'mospi';
set local role anon;
select case when count(*) = 0 then 'PASS ' else 'FAIL ' end || 'a suppressed source shows nothing' from api.india_actuals;
reset role;
rollback;
