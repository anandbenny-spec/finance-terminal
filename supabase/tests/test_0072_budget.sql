-- 0072: policy.budget_figure's rules, grants, change log and hidden gate, and api.budget, on made-up rows. Rolled back.
begin;
create temp table t72 (run bigint, file bigint) on commit drop;
with j as (insert into ops.job_run (workflow, trigger, runner) values ('daily', 'cli', 'local') returning id),
     r as (insert into ops.task_run (job_run_id, task_key) select id, 'policy.market_series' from j returning id),
     f as (insert into core.raw_file (object_key, source_id, source_url, sha256, bytes, media_type, fetched_at, task_run_id)
           select 'test/budget-0072', s.id, 'https://www.indiabudget.gov.in/x.pdf', sha256('budget-0072'::bytea), 1,
                  'application/pdf', now(), r.id from core.source s, r where s.key = 'indiabudget' returning id)
insert into t72 select r.id, f.id from r, f;
grant select on t72 to job_writer, anon;

create function pg_temp.refused(stmt text) returns boolean language plpgsql as $$
begin
  execute stmt;
  return false;
exception when others then
  return true;
end $$;
-- One stored row; `amount` null makes it a held one, with no number and no source.
create function pg_temp.ins(kind text, line text, estimate text, amount numeric, derived boolean default false,
                            fiscal text default null, state text default null) returns text language sql as $$
  select format('insert into policy.budget_figure (budget_year, kind, line, estimate, fiscal_year, position, state, amount,
                   paper, page, last_page, derived, held_reason, raw_file_id, task_run_id)
                 select ''2098-99'', %L, %L, %L, %L, 1, %L, %L::numeric, %L, %L::int, %L::int, %L, %L,
                        case when %L::numeric is not null then file end, run from t72',
                kind, line, estimate, coalesce(fiscal, case estimate when 'BE' then '2098-99' else '2097-98' end),
                coalesce(state, case when amount is null then 'held' else 'ok' end), amount,
                case when amount is not null then 'Budget at a Glance' end, case when amount is not null then 3 end,
                case when amount is not null then 3 end, derived,
                case when coalesce(state, case when amount is null then 'held' else 'ok' end) <> 'ok' then 'does not agree' end,
                amount)
$$;
grant execute on function pg_temp.refused(text), pg_temp.ins(text, text, text, numeric, boolean, text, text) to job_writer, anon;

select case when count(*) = 1 and bool_and(attribution = 'Source: Union Budget, Ministry of Finance' and not allow_raw_export
                                           and not is_suppressed)
            then 'PASS ' else 'FAIL ' end || 'the Budget source and its source line'
  from core.source where key = 'indiabudget';
select case when count(*) = 1 and bool_and(status = 'hidden') then 'PASS ' else 'FAIL ' end || 'the page starts hidden'
  from core.field_policy where field_key = 'site.budget';

set local role job_writer;
do $$ begin
  execute pg_temp.ins('headline', 'total_expenditure', 'BE', 110);
  execute pg_temp.ins('headline', 'total_expenditure', 'RE', 100);
  execute pg_temp.ins('headline', 'fiscal_deficit', 'BE', 40);
  execute pg_temp.ins('headline', 'fiscal_deficit', 'RE', null);
  execute pg_temp.ins('ministry', 'MINISTRY OF ALPHA', 'BE', 30);
  execute pg_temp.ins('ministry', 'MINISTRY OF ALPHA', 'RE', 20, true);
end $$;
select case when count(*) = 6 then 'PASS ' else 'FAIL ' end || 'a job stores figures and a held one' from policy.budget_figure;
select case when bool_and(pg_temp.refused(q)) then 'PASS ' else 'FAIL ' end || 'bad rows are refused'
  from (values
    (pg_temp.ins('headline', 'capital_expenditure', 'BE', 5, false, '2097-98')),        -- the wrong year for BE
    (pg_temp.ins('headline', 'capital_expenditure', 'RE', 5, false, '2098-99')),        -- ... and for RE
    (pg_temp.ins('headline', 'capital_spending', 'BE', 5)),                             -- not a headline line
    (pg_temp.ins('headline', 'capital_expenditure', 'RE', 5, true)),                    -- a printed figure marked derived
    (pg_temp.ins('ministry', 'MINISTRY OF BETA', 'RE', 5)),                             -- a ministry RE not marked derived
    (pg_temp.ins('headline', 'capital_expenditure', 'BE', 5, false, null, 'held')),     -- a held figure with a number
    (pg_temp.ins('headline', 'capital_expenditure', 'BE', null, false, null, 'ok')),    -- an ok figure without one
    (pg_temp.ins('headline', 'total_expenditure', 'BE', 111)),                          -- a second row for a key
    ('update policy.budget_figure set line = ''capital_expenditure'' where line = ''total_expenditure'''),
    ('update policy.budget_figure set state = ''held'', held_reason = ''x'' where line = ''total_expenditure'''),
    ('update policy.budget_figure set page = null, last_page = null where line = ''total_expenditure'''),  -- no page
    ('update policy.budget_figure set raw_file_id = null where line = ''total_expenditure'''),             -- no file
    ('delete from policy.budget_figure'),
    ('insert into policy.budget_figure_revision (budget_year, line, estimate, old_row, task_run_id)
      select budget_year, line, estimate, ''{}'', task_run_id from policy.budget_figure')
  ) v(q);
update policy.budget_figure set amount = amount;
select case when count(*) = 0 then 'PASS ' else 'FAIL ' end || 'an unchanged figure is not logged' from policy.budget_figure_revision;
reset role;

set local role anon;
select case when count(*) = 0 then 'PASS ' else 'FAIL ' end || 'visitors read no stored row while the page is hidden'
  from policy.budget_figure;
select case when count(*) = 0 then 'PASS ' else 'FAIL ' end || 'nor through api.budget' from api.budget;
reset role;

update core.field_policy set status = 'shown' where field_key = 'site.budget';
set local role anon;
select case when count(*) = 3 then 'PASS ' else 'FAIL ' end || 'once shown, one row per line' from api.budget;
select case when be_amount = 110 and re_amount = 100 and change = 10 and change_fraction = 0.1 and not re_derived
            then 'PASS ' else 'FAIL ' end || 'the change is worked in the view'
  from api.budget where line = 'total_expenditure';
select case when be_amount = 40 and re_amount is null and change is null and change_fraction is null and re_page is null
            then 'PASS ' else 'FAIL ' end || 'a held side shows no number and no change'
  from api.budget where line = 'fiscal_deficit';
select case when re_derived then 'PASS ' else 'FAIL ' end || 'a ministry''s revised estimate is marked derived'
  from api.budget where line = 'MINISTRY OF ALPHA';
select case when pg_temp.refused('select 1 from policy.budget_figure_revision') then 'PASS ' else 'FAIL ' end
       || 'visitors cannot read the change log';
select case when pg_temp.refused('update policy.budget_figure set amount = 0') then 'PASS ' else 'FAIL ' end
       || 'visitors cannot write';
reset role;

set local role job_writer;
update policy.budget_figure set state = 'held', held_reason = 'does not agree', amount = null, paper = null, page = null,
       last_page = null, raw_file_id = null where line = 'total_expenditure' and estimate = 'BE';
update policy.budget_figure set state = 'gone', held_reason = 'no longer in the papers', amount = null, paper = null,
       page = null, last_page = null, raw_file_id = null, derived = false where line = 'MINISTRY OF ALPHA';
reset role;
select case when count(*) = 3 and count(*) filter (where old_row ->> 'amount' = '110') = 1 then 'PASS ' else 'FAIL ' end
       || 'a figure that is held or gone keeps its old value in the log' from policy.budget_figure_revision;
set local role anon;
select case when count(*) = 2 and bool_and(line <> 'MINISTRY OF ALPHA') then 'PASS ' else 'FAIL ' end
       || 'a line gone from the papers leaves the view' from api.budget;
select case when be_amount is null and change is null then 'PASS ' else 'FAIL ' end || 'a newly held figure is not shown'
  from api.budget where line = 'total_expenditure';
reset role;

update core.source set is_suppressed = true where key = 'indiabudget';
set local role anon;
select case when count(*) = 0 then 'PASS ' else 'FAIL ' end || 'suppressing the source hides every row' from api.budget;
reset role;
rollback;
