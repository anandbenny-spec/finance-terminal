-- 0068: India's inflation and growth actuals, to set beside RBI's projections in core.forecast (RBI forecast accuracy,
-- step 1; Anand, 30 Dec 2026). One row per variable and period: the figure as MoSPI first published it (its press release
-- or PIB's copy), never a later revision. A new source row, the table and its change log. Not core.series rows: these
-- hold no core.observation, and every observed series is listed by semantic.market_daily's catalogue. No view, field
-- policy or gate change: no api view reads the table yet, so visitors see nothing.

insert into core.source (key, name, homepage_url, terms_url, attribution, is_official, allow_raw_export, notes) values
  ('mospi', 'MoSPI (via PIB)', 'https://www.mospi.gov.in',
   'https://www.pib.gov.in/content/102_2_Copyright-Policy.aspx?reg=3&lang=1', 'Source: MoSPI, via PIB', true, false,
   'CPI and GDP press releases of the Ministry of Statistics and Programme Implementation. PIB''s copyright policy allows free reproduction with prominent credit, not for third-party material (read 30 Dec 2026). MoSPI''s own site policy was not found.');

create table policy.actual (
  variable     text not null check (variable in ('cpi', 'gdp')),            -- CPI inflation monthly, real GDP quarterly
  period_start date not null,
  period_end   date not null,
  value        numeric not null,                                            -- percent, year on year
  released_on  date not null,
  release_url  text not null check (release_url ~ '^https://([a-z0-9-]+\.)?(pib|mospi)\.gov\.in/'),  -- never RBI's pages
  base_year    text not null check (base_year ~ '^[0-9]{4}(-[0-9]{2})?$'),  -- '2012', '2022-23', as the release says
  task_run_id  bigint not null references ops.task_run(id),
  primary key (variable, period_start),
  check (extract(day from period_start) = 1),
  check (period_end = (period_start + make_interval(months => case variable when 'cpi' then 1 else 3 end))::date - 1),
  check (variable = 'cpi' or extract(month from period_start) in (1, 4, 7, 10)),
  check (released_on > period_end)
);

-- Every change to a stored row is kept (CLAUDE.md §3); written only by the trigger.
create table policy.actual_revision (
  variable     text not null,
  period_start date not null,
  old_row      jsonb not null,
  replaced_at  timestamptz not null default clock_timestamp(),
  task_run_id  bigint not null,
  primary key (variable, period_start, replaced_at),
  foreign key (variable, period_start) references policy.actual
);

create function policy.log_actual_revision() returns trigger
  language plpgsql security definer set search_path = pg_catalog, policy as $$
begin
  if (new.variable, new.period_start) is distinct from (old.variable, old.period_start) then
    raise exception 'actual keys are fixed; insert a new row instead';
  end if;
  if to_jsonb(new) - 'task_run_id' <> to_jsonb(old) - 'task_run_id' then
    insert into policy.actual_revision (variable, period_start, old_row, task_run_id)
    values (old.variable, old.period_start, to_jsonb(old), new.task_run_id);
  end if;
  return new;
end $$;
create trigger actual_revision before update on policy.actual
  for each row execute function policy.log_actual_revision();
revoke all on function policy.log_actual_revision() from public;

comment on table policy.actual is 'India''s CPI inflation (monthly) and real GDP growth (quarterly), year on year in percent, as MoSPI first published each figure; later revisions are not stored here.';
comment on column policy.actual.base_year is 'Base year of the index or estimates the release used. Rates on different bases are never converted.';

alter table policy.actual enable row level security;
alter table policy.actual_revision enable row level security;
grant select on policy.actual to anon, authenticated, semantic_owner, service_role;
grant select, insert, update on policy.actual to job_writer;                -- no delete
grant select on policy.actual_revision to job_writer, service_role;
create policy job_writer_all on policy.actual for all to job_writer using (true) with check (true);
create policy job_writer_all on policy.actual_revision for all to job_writer using (true) with check (true);
create policy read_published on policy.actual for select to anon, authenticated, semantic_owner
  using (not exists (select 1 from core.source s where s.key = 'mospi' and s.is_suppressed));
