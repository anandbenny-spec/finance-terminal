-- 0068: policy.actual's rules, grants and visibility, on made-up rows. Rolled back.
begin;
create temp table t68 (run bigint) on commit drop;
with j as (insert into ops.job_run (workflow, trigger, runner) values ('daily', 'cli', 'local') returning id),
     r as (insert into ops.task_run (job_run_id, task_key) select id, 'policy.market_series' from j returning id)
insert into t68 select id from r;
grant select on t68 to job_writer, anon;

-- true when the statement is refused
create function pg_temp.refused(stmt text) returns boolean language plpgsql as $$
begin
  execute stmt;
  return false;
exception when others then
  return true;
end $$;
create function pg_temp.ins(series text, p0 text, p1 text, released text, url text default 'https://www.pib.gov.in/x')
  returns text language sql as $$
  select format('insert into policy.actual (series_id, period_start, period_end, value, released_on, release_url, base_year, task_run_id)
                 select id, %L, %L, 3.1, %L, %L, ''2012'', (select run from t68) from core.series where key = %L',
                p0, p1, released, url, series)
$$;

select case when count(*) = 2 and bool_and(not s.is_published and s.market = 'IN' and c.attribution = 'Source: MoSPI, via PIB'
                                           and not c.allow_raw_export)
            then 'PASS ' else 'FAIL ' end || 'two unpublished MoSPI series with their source line'
  from core.series s join core.source c on c.id = s.source_id where c.key = 'mospi';

grant execute on function pg_temp.refused(text), pg_temp.ins(text, text, text, text, text) to job_writer, anon;

set local role job_writer;
do $$ begin
  execute pg_temp.ins('mospi.cpi_yoy', '2025-04-01', '2025-04-30', '2025-05-13');
  execute pg_temp.ins('mospi.gdp_yoy', '2025-04-01', '2025-06-30', '2025-08-29', 'https://mospi.gov.in/x');
end $$;
select case when count(*) = 2 then 'PASS ' else 'FAIL ' end || 'a job stores a month and a quarter' from policy.actual;
select case when bool_and(pg_temp.refused(q)) then 'PASS ' else 'FAIL ' end || 'bad rows are refused'
  from (values
    (pg_temp.ins('mospi.cpi_yoy', '2025-05-01', '2025-05-31', '2025-06-12', 'https://www.rbi.org.in/x')),
    (pg_temp.ins('mospi.cpi_yoy', '2025-05-01', '2025-05-31', '2025-06-12', 'https://pib.gov.in.example.com/x')),
    (pg_temp.ins('mospi.cpi_yoy', '2025-05-01', '2025-07-31', '2025-08-12')),     -- a quarter in the monthly series
    (pg_temp.ins('mospi.gdp_yoy', '2025-07-01', '2025-07-31', '2025-11-28')),     -- a month in the quarterly series
    (pg_temp.ins('mospi.gdp_yoy', '2025-05-01', '2025-07-31', '2025-11-28')),     -- not a calendar quarter
    (pg_temp.ins('mospi.cpi_yoy', '2025-05-01', '2025-05-31', '2025-05-31')),     -- released before the month ended
    (pg_temp.ins('rbi.proj_cpi', '2025-05-01', '2025-05-31', '2025-06-12')),      -- not MoSPI's series
    (pg_temp.ins('mospi.cpi_yoy', '2025-04-01', '2025-04-30', '2025-05-13')),     -- second row for a period
    ('update policy.actual set period_start = ''2025-03-01'', period_end = ''2025-03-31'''),
    ('delete from policy.actual'),
    ('insert into policy.actual_revision (series_id, period_start, old_row, task_run_id)
      select series_id, period_start, ''{}'', task_run_id from policy.actual')
  ) v(q);
update policy.actual set value = 3.16 where period_end = '2025-04-30';
update policy.actual set value = value;
select case when count(*) = 1 and bool_and(old_row ->> 'value' = '3.1') then 'PASS ' else 'FAIL ' end
       || 'a changed value is logged once; an unchanged one is not' from policy.actual_revision;
reset role;

set local role anon;
select case when count(*) = 0 then 'PASS ' else 'FAIL ' end || 'unpublished series: visitors see nothing' from policy.actual;
select case when pg_temp.refused('select 1 from policy.actual_revision') then 'PASS ' else 'FAIL ' end
       || 'visitors cannot read the change log';
reset role;
update core.series set is_published = true where key like 'mospi.%';
set local role anon;
select case when count(*) = 2 then 'PASS ' else 'FAIL ' end || 'published series: visitors read the rows' from policy.actual;
select case when pg_temp.refused('update policy.actual set value = 0') then 'PASS ' else 'FAIL ' end
       || 'visitors cannot write';
reset role;
update core.source set is_suppressed = true where key = 'mospi';
set local role anon;
select case when count(*) = 0 then 'PASS ' else 'FAIL ' end || 'suppressing the source hides every row' from policy.actual;
reset role;
rollback;
