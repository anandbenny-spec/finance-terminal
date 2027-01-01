-- 0010_public_read_speed: which public reads are close to the visitors' 3 s limit (1 Jan 2027; api.rate_decision_stats was
-- cancelled on the front page while every test passed, because only real row counts show a slow view).
-- Every view anon may read in the api schema, new ones included with no list to keep: the two statements the site's list
-- reads make (the first 1,000 rows, and an exact count), each timed once under explain analyze and ADDED, as the Data API
-- runs both in one request (the slow read this file was written for was under 1 s each and about 1.7 s together). A
-- notice names each view whose two add up to over 1 s, and one notice counts them. DEV ONLY, through the dev-sql workflow; run it after a migration that adds or
-- changes an api view. It reads only and prints view names, times and counts, never a row
-- (each row of the first statement is turned into JSON, as the Data API does, and only counted).
-- Limits: no page filter is applied, so a view that is slow only for one company isn't caught, and first reads after an
-- idle spell are slower than this run shows.
set local role anon;
set local statement_timeout = '8min';
do $$
declare
  v text; s text; j json; total numeric; views int := 0; slow int := 0;
begin
  for v in
    select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
     where n.nspname = 'api' and c.relkind in ('v', 'm') and has_table_privilege(c.oid, 'select')
     order by 1
  loop
    views := views + 1;
    total := 0;
    foreach s in array array[format('select count(to_jsonb(s.x)) from (select page_row as x from api.%I as page_row limit 1000) s', v),
                            format('select count(*) from api.%I', v)]
    loop
      execute 'explain (analyze, format json) ' || s into j;
      total := total + (j -> 0 ->> 'Planning Time')::numeric + (j -> 0 ->> 'Execution Time')::numeric;
    end loop;
    if total > 1000 then
      slow := slow + 1;
      raise notice 'slow: api.% took % ms', v, round(total);
    end if;
  end loop;
  raise notice 'public read speed: % views read, % over 1000 ms', views, slow;
end $$;
