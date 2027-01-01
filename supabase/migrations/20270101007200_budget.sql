-- 0072: the Union Budget analyzer's store (step 2; Anand, 1 Jan 2027: build it on the Budget website's figures). One
-- row per Budget, line and estimate: the headline figures and each ministry's net total, as ft/budget/reader.py reads
-- them from the four papers, with the paper and page. A new source row (its switch hides everything), the table, its
-- change log, one api view and the `site.budget` field policy as hidden: nothing shows until Anand changes that row.

insert into core.source (key, name, homepage_url, terms_url, attribution, is_official, allow_raw_export, notes) values
  ('indiabudget', 'Union Budget (Ministry of Finance)', 'https://www.indiabudget.gov.in', null,
   'Source: Union Budget, Ministry of Finance', true, false,
   'The Budget website says its contents may not be reproduced without the Ministry of Finance''s permission. Anand decided on 1 Jan 2027 to build on its figures: non-commercial, no raw export, no links to the papers, removed if the Ministry objects.');

insert into core.field_policy (field_key, status, label, reason) values
  ('site.budget', 'hidden', null, 'Union Budget analyzer: built hidden. Showing it is Anand''s switch (1 Jan 2027).');

create table policy.budget_figure (
  budget_year  text not null check (budget_year ~ '^20[0-9]{2}-[0-9]{2}$'
                 and right(budget_year, 2) = lpad(((left(budget_year, 4)::int + 1) % 100)::text, 2, '0')),
  kind         text not null check (kind in ('headline', 'ministry')),
  line         text not null check (line <> ''),          -- a headline key, or the ministry as the papers print it
  estimate     text not null check (estimate in ('BE', 'RE')),
  fiscal_year  text not null,
  position     integer not null check (position > 0),     -- the order the page lists lines in
  state        text not null check (state in ('ok', 'held', 'gone')),
  amount       numeric,                                  -- rupees crore
  share_of_gdp numeric,                                  -- percent, only as the paper prints it
  paper        text check (paper in ('Budget at a Glance', 'Receipt Budget', 'Expenditure Profile', 'Expenditure Budget')),
  page         integer check (page > 0),                 -- the PDF's page, from 1
  last_page    integer,
  derived      boolean not null default false,           -- summed from demands and printed nowhere
  held_reason  text,
  raw_file_id  bigint references core.raw_file(id),      -- the file the figure was read from
  task_run_id  bigint not null references ops.task_run(id),
  primary key (budget_year, line, estimate),
  -- BE is the Budget's own year; RE is the year before it.
  check (fiscal_year = case estimate when 'BE' then budget_year
                       else (left(budget_year, 4)::int - 1)::text || '-' || right(left(budget_year, 4), 2) end),
  check (kind <> 'headline' or line in ('total_expenditure', 'revenue_receipts', 'net_tax_revenue', 'non_tax_revenue',
                                        'capital_expenditure', 'interest_payments', 'fiscal_deficit', 'revenue_deficit',
                                        'gross_market_borrowing', 'net_market_borrowing')),
  -- A figure that isn't 'ok' stores no number at all, so a held figure can't be shown by any query.
  constraint budget_held_has_no_figure check (state = 'ok'
    or num_nonnulls(amount, share_of_gdp, paper, page, last_page, raw_file_id) = 0),
  constraint budget_figure_has_its_source check (state <> 'ok'
    or num_nulls(amount, paper, page, last_page, raw_file_id) = 0),
  check ((state = 'ok') = (held_reason is null)),
  check (last_page >= page),
  check (share_of_gdp is null or line in ('fiscal_deficit', 'revenue_deficit')),
  -- Ministry revised estimates are sums of demands, and only they are.
  constraint budget_ministry_re_is_derived check (derived = (state = 'ok' and kind = 'ministry' and estimate = 'RE'))
);

-- Every change to a stored row is kept (CLAUDE.md §3); written only by the trigger.
create table policy.budget_figure_revision (
  budget_year text not null,
  line        text not null,
  estimate    text not null,
  old_row     jsonb not null,
  replaced_at timestamptz not null default clock_timestamp(),
  task_run_id bigint not null,
  primary key (budget_year, line, estimate, replaced_at),
  foreign key (budget_year, line, estimate) references policy.budget_figure
);

create function policy.log_budget_figure_revision() returns trigger
  language plpgsql security definer set search_path = pg_catalog, policy as $$
begin
  if (new.budget_year, new.line, new.estimate) is distinct from (old.budget_year, old.line, old.estimate) then
    raise exception 'budget figure keys are fixed; insert a new row instead';
  end if;
  if to_jsonb(new) - 'task_run_id' <> to_jsonb(old) - 'task_run_id' then
    insert into policy.budget_figure_revision (budget_year, line, estimate, old_row, task_run_id)
    values (old.budget_year, old.line, old.estimate, to_jsonb(old), new.task_run_id);
  end if;
  return new;
end $$;
create trigger budget_figure_revision before update on policy.budget_figure
  for each row execute function policy.log_budget_figure_revision();
revoke all on function policy.log_budget_figure_revision() from public;

comment on table policy.budget_figure is 'Union Budget headline figures and ministry net totals in rupees crore, as the Budget papers print them (a ministry''s revised estimate is summed from its demands).';

alter table policy.budget_figure enable row level security;
alter table policy.budget_figure_revision enable row level security;
grant select on policy.budget_figure to anon, authenticated, service_role;
grant select, insert, update on policy.budget_figure to job_writer;        -- no delete
grant select on policy.budget_figure_revision to job_writer, service_role;
create policy job_writer_all on policy.budget_figure for all to job_writer using (true) with check (true);
create policy job_writer_all on policy.budget_figure_revision for all to job_writer using (true) with check (true);
-- The gate and the source switch, in the row policy itself, as the IPO tables do (0061): no row means hidden.
create policy read_published on policy.budget_figure for select to anon, authenticated
  using (exists (select 1 from core.field_policy fp where fp.field_key = 'site.budget' and fp.status in ('shown', 'labelled'))
     and not exists (select 1 from core.source s where s.key = 'indiabudget' and s.is_suppressed));

-- One row per Budget and line: this year's estimate, last year's revised one and the change between them, worked here
-- so the page computes nothing. A held side is null, and so is the change.
create view api.budget with (security_invoker = true) as
select coalesce(b.budget_year, r.budget_year) as budget_year,
       coalesce(b.kind, r.kind)               as kind,
       coalesce(b.line, r.line)               as line,
       coalesce(b.position, r.position)       as position,
       b.amount                               as be_amount,
       r.amount                               as re_amount,
       b.amount - r.amount                    as change,
       case when r.amount > 0 then round((b.amount - r.amount) / r.amount, 6) end as change_fraction,
       b.share_of_gdp                         as be_share_of_gdp,
       r.share_of_gdp                         as re_share_of_gdp,
       b.paper as be_paper, b.page as be_page, b.last_page as be_last_page,
       r.paper as re_paper, r.page as re_page, r.last_page as re_last_page,
       coalesce(r.derived, false)             as re_derived
  from (select * from policy.budget_figure where estimate = 'BE' and state <> 'gone') b
  full join (select * from policy.budget_figure where estimate = 'RE' and state <> 'gone') r
    on r.budget_year = b.budget_year and r.line = b.line;
grant select on api.budget to anon, authenticated, service_role;
