-- 0061: the `ipo` schema (IPO-01, night job 13 on #649; Spec 03 §4, with "Handoff - 25 Dec 18:05" items 5 to 7).
-- The nine tables of Spec 03 §4 with their row policies, grants, constraints and comments (`subscription_book`, the T+3
-- dates, the corporate actions' raw file and `bse_first` are §0.4's additions, approved by Anand on 26 Dec 2026, 04:28 IST),
-- the two source rows (`sebi`, `niftyindices`) and the `site.ipo` field policy as hidden. No `api.ipo*` view (IPO-08's `ipo_views`), no task,
-- no page and no Python module. Decision D1 (Spec 03 §0.2, approved 25 Dec 2026, 15:39 IST): the module writes only this
-- schema; `ipo.issue.entity_id` links to a company already in the master and creates none.
-- Conventions as 0019 and 0023: RLS on, the `job_writer_all` policy, explicit grants (never defaults), `delete` for jobs
-- only on the two derived tables. Visitor policies use inline subqueries only (0001 revokes EXECUTE from PUBLIC), and each
-- carries the gate and the source switch itself (Spec 03 §4): `site.ipo` shown or labelled, and the source not suppressed.
-- A missing `site.ipo` row means hidden (CLAUDE.md §3: field policy fails closed).

create schema ipo;

grant usage on schema ipo to anon, authenticated, semantic_owner, job_writer, service_role;

------------------------------------------------------------------ issues
create table ipo.issue (
  id                 bigint generated always as identity primary key,
  slug               text not null unique check (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'),
  company            text not null check (company <> ''),
  symbol             text not null check (symbol ~ '^[A-Z0-9&-]+$'),
  isin               text check (isin ~ '^[A-Z]{2}[A-Z0-9]{9}[0-9]$'),
  entity_id          integer references core.entity(id),
  status             text not null check (status in ('upcoming','open','closed','listed','withdrawn')),
  opened             date not null,
  closed             date not null,
  listed_on          date,
  exchanges          text[] not null default '{}' check (exchanges <@ array['NSE','BSE']::text[]),
  price_low          numeric check (price_low > 0),
  price_high         numeric check (price_high > 0),
  final_price        numeric check (final_price > 0),
  lot_size           integer check (lot_size > 0),
  face_value         numeric check (face_value > 0),
  lead_managers      text,
  registrar          text,
  nse_industry       text,
  size_text          text,
  split_kind         text not null default 'no_text'
                       check (split_kind in ('both','fresh_only','ofs_only','not_stated','no_text')),
  fresh_shares       numeric check (fresh_shares > 0),
  fresh_rupees       numeric check (fresh_rupees > 0),
  ofs_shares         numeric check (ofs_shares > 0),
  ofs_rupees         numeric check (ofs_rupees > 0),
  total_shares       numeric check (total_shares > 0),
  total_rupees       numeric check (total_rupees > 0),
  issue_rupees       numeric check (issue_rupees > 0),
  prospectus_url     text check (prospectus_url ~ '^https://'),
  prospectus_source  text check (prospectus_source in ('nse','sebi')),
  recovered          boolean not null default false,
  listing_note       text,
  bse_first          boolean not null default false,
  now_symbol         text check (now_symbol ~ '^[A-Z0-9&-]+$'),
  last_traded        date,
  allotment_on       date,
  refund_on          date,
  demat_on           date,
  detail_raw_file_id bigint references core.raw_file(id),
  list_raw_file_id   bigint references core.raw_file(id),
  unique (symbol, opened),
  check (closed >= opened),
  check (listed_on is null or listed_on >= closed),
  check (price_low is null or price_high is null or price_low <= price_high),
  check ((status = 'listed') = (listed_on is not null)),
  check (last_traded is null or (listed_on is not null and last_traded >= listed_on)),
  check (now_symbol is null or now_symbol <> symbol),
  check ((prospectus_url is null) = (prospectus_source is null)),
  check (split_kind <> 'no_text' or size_text is null or size_text = ''),
  check (split_kind in ('both','fresh_only') or (fresh_shares is null and fresh_rupees is null)),
  check (split_kind in ('both','ofs_only') or (ofs_shares is null and ofs_rupees is null)),
  constraint bse_first_needs_listing check (not bse_first or listed_on is not null),
  -- SEBI's T+3 timetable (Spec 03 §6): the three dates come together, and only for issues closed on or after 1 Dec 2023.
  constraint timetable_dates_together check (num_nulls(allotment_on, refund_on, demat_on) in (0, 3)),
  constraint timetable_dates_in_order check (allotment_on > closed and refund_on >= allotment_on and demat_on >= allotment_on),
  constraint timetable_from_dec_2023 check (allotment_on is null or closed >= '2023-12-01')
);
create index on ipo.issue (entity_id);
create index on ipo.issue (status);

------------------------------------------------------------------ subscription books
-- One row per book read, so a held or empty book can be told from no book, which has no row (Spec 03 §0.4 item 1). NSE
-- writes "Updated as on null" on most empty books (25 of the 26 in the saved records), so only an ok book must name its time.
create table ipo.subscription_book (
  issue_id    bigint not null references ipo.issue(id),
  book_date   date   not null,
  state       text   not null check (state in ('ok','empty','broken')),
  reason      text,
  as_on       timestamptz,
  raw_file_id bigint not null references core.raw_file(id),
  primary key (issue_id, book_date),
  constraint book_needs_reason check (state = 'ok' or (reason is not null and btrim(reason) <> '')),
  constraint ok_book_has_time check (state <> 'ok' or as_on is not null),
  constraint book_date_is_its_own check (as_on is null or book_date = (as_on at time zone 'Asia/Kolkata')::date)
);

create table ipo.subscription (
  issue_id      bigint  not null references ipo.issue(id),
  book_date     date    not null,
  category      text    not null check (category in ('qib','nii','nii_large','nii_small','retail','employee',
                                                     'shareholder','policyholder','other','total')),
  as_on         timestamptz not null,
  is_final      boolean not null default false,
  sort          integer not null,
  label         text    not null,
  offered       numeric check (offered >= 0),
  bid           numeric check (bid >= 0),
  times         numeric check (times >= 0),
  times_derived boolean not null default false,
  primary key (issue_id, book_date, category),
  constraint subscription_has_its_book foreign key (issue_id, book_date) references ipo.subscription_book (issue_id, book_date),
  -- Approved by Anand on 26 Dec 2026, 17:05 IST (#672 section 5). The date, not the instant: a later book of the same day may
  -- replace the stored one. coalesce, because a null offered would make `offered > 0` null, which a check lets through.
  constraint category_row_dated_as_book check (book_date = (as_on at time zone 'Asia/Kolkata')::date),
  constraint derived_times_need_figures check (not times_derived or (times is not null and coalesce(offered, 0) > 0 and bid is not null))
);

------------------------------------------------------------------ prices (the exchange's figures written once)
create table ipo.price (
  issue_id      bigint  not null references ipo.issue(id),
  trade_date    date    not null,
  series        text    not null,
  open          numeric check (open > 0),
  high          numeric check (high > 0),
  low           numeric check (low > 0),
  close         numeric not null check (close > 0),
  prev_close    numeric check (prev_close > 0),
  volume        bigint  check (volume >= 0),
  is_weekly     boolean not null default false,
  rel           numeric check (rel > 0),
  nifty_ipo_rel numeric check (nifty_ipo_rel > 0),
  nifty_50_rel  numeric check (nifty_50_rel > 0),
  raw_file_id   bigint  not null references core.raw_file(id),
  primary key (issue_id, trade_date)
);
create index on ipo.price (trade_date);

-- Spec 03 §4: the exchange's own figures are written once; the three relative columns are computed and may be filled later.
create function ipo.guard_price() returns trigger language plpgsql
  set search_path = pg_catalog, ipo as $$
begin
  if (new.issue_id, new.trade_date, new.series, new.open, new.high, new.low, new.close, new.prev_close, new.volume,
      new.is_weekly, new.raw_file_id)
     is distinct from
     (old.issue_id, old.trade_date, old.series, old.open, old.high, old.low, old.close, old.prev_close, old.volume,
      old.is_weekly, old.raw_file_id) then
    raise exception 'ipo.price rows are written once: only rel, nifty_ipo_rel and nifty_50_rel may change (issue %, %)',
      old.issue_id, old.trade_date;
  end if;
  return new;
end $$;
create trigger guard_price before update on ipo.price for each row execute function ipo.guard_price();

------------------------------------------------------------------ the Nifty IPO index (its own table: Spec 03 §0.2 D1)
create table ipo.benchmark (
  trade_date      date    primary key,
  close           numeric not null check (close > 0),
  back_calculated boolean not null,
  raw_file_id     bigint  not null references core.raw_file(id)
);

create function ipo.guard_benchmark() returns trigger language plpgsql
  set search_path = pg_catalog, ipo as $$
begin
  if (new.trade_date, new.close, new.back_calculated, new.raw_file_id)
     is distinct from (old.trade_date, old.close, old.back_calculated, old.raw_file_id) then
    raise exception 'ipo.benchmark rows are written once: a changed close or file is refused (%)', old.trade_date;
  end if;
  return new;
end $$;
create trigger guard_benchmark before update on ipo.benchmark for each row execute function ipo.guard_benchmark();

------------------------------------------------------------------ corporate actions and their factors
create table ipo.corporate_action (
  issue_id    bigint not null references ipo.issue(id),
  ex_date     date   not null,
  kind        text   not null check (kind in ('split','bonus','consolidation','dividend','rights',
                                                'demerger','merger','buyback','other')),
  subject     text   not null,
  factor      numeric check (factor > 0),
  status      text   not null check (status in ('applied','held')),
  reason      text,
  raw_file_id bigint not null references core.raw_file(id),
  primary key (issue_id, ex_date, kind, subject),
  check (status = 'held' or factor is not null),
  check (status = 'applied' or reason is not null)
);

------------------------------------------------------------------ derived: returns and statistics
create table ipo.return_value (
  issue_id         bigint not null references ipo.issue(id),
  base             text   not null check (base in ('issue','listing_close')),
  horizon          text   not null check (horizon in ('m1','m3','m6','y1','y2','y3','y4','y5','latest')),
  on_date          date,
  state            text   not null check (state in ('ok','pending','ended','missing','held','no_issue_price')),
  value            numeric,
  nifty_ipo        numeric,
  nifty_50         numeric,
  excess_nifty_ipo numeric,
  excess_nifty_50  numeric,
  primary key (issue_id, base, horizon),
  check ((state = 'ok') = (value is not null)),
  check (state = 'ok' or (nifty_ipo is null and nifty_50 is null and excess_nifty_ipo is null and excess_nifty_50 is null)),
  check ((nifty_ipo is null) = (excess_nifty_ipo is null)),
  check ((nifty_50 is null) = (excess_nifty_50 is null))
);

-- One row per kind, key and years after listing (Spec 03 §5.7): `year` and `bucket` rows have years_after 0; `horizon`
-- rows are "all" or a listing year at 1 to 5 years; `lead` rows are the group at year 1 ("ahead", "behind") at 2 to 5.
create table ipo.statistic (
  kind                text     not null check (kind in ('year','bucket','horizon','lead')),
  key                 text     not null,
  years_after         smallint not null default 0 check (years_after between 0 and 5),
  sort                integer  not null,
  issues              integer  check (issues >= 0),
  money               numeric  check (money > 0),
  money_issues        integer  check (money_issues >= 0),
  n_gain              integer  check (n_gain >= 0),
  median_open         numeric,
  median_close        numeric,
  share_below_open    numeric  check (share_below_open between 0 and 1),
  share_below_close   numeric  check (share_below_close between 0 and 1),
  n                   integer  check (n >= 0),
  ended               integer  check (ended >= 0),
  mean                numeric,
  median              numeric,
  median_nifty_50     numeric,
  median_excess       numeric,
  share_ahead         numeric  check (share_ahead between 0 and 1),
  share_below_listing numeric  check (share_below_listing between 0 and 1),
  share_below_issue   numeric  check (share_below_issue between 0 and 1),
  primary key (kind, key, years_after),
  check (case kind
           when 'year'    then years_after = 0 and key ~ '^[0-9]{4}$'
           when 'bucket'  then years_after = 0 and key in ('lt3','3to10','10to50','ge50','none')
           when 'horizon' then years_after between 1 and 5 and (key = 'all' or key ~ '^[0-9]{4}$')
           when 'lead'    then years_after between 2 and 5 and key in ('ahead','behind')
         end),
  check ((money is null) = (coalesce(money_issues, 0) = 0))
);

------------------------------------------------------------------ SEBI's pipeline
create table ipo.pipeline_row (
  as_on        date    not null,
  section      text    not null check (section in ('under_process','clarification','exchange_approval',
                                                     'other_regulators','abeyance','observations')),
  position     integer not null check (position > 0),
  company      text    not null check (company <> ''),
  lead_manager text    not null check (lead_manager <> ''),
  issue_type   text    not null check (issue_type <> ''),
  received_on  date    not null,
  last_text    text,
  last_on      date,
  pdf_url      text    not null check (pdf_url ~ '^https://'),
  raw_file_id  bigint  not null references core.raw_file(id),
  primary key (as_on, section, position),
  check (last_on is null or last_text is not null)
);

------------------------------------------------------------------ privileges
grant select on all tables in schema ipo to anon, authenticated, semantic_owner, service_role;
grant select, insert, update on all tables in schema ipo to job_writer;
-- Derived rows only; source data (issues, books, prices, the index, actions, the pipeline) is append-only for jobs.
grant delete on ipo.return_value, ipo.statistic to job_writer;
grant usage on all sequences in schema ipo to job_writer;

------------------------------------------------------------------ row-level security
do $$
declare t record;
begin
  for t in select tablename from pg_tables where schemaname = 'ipo' loop
    execute format('alter table ipo.%I enable row level security', t.tablename);
    execute format('create policy job_writer_all on ipo.%I for all to job_writer using (true) with check (true)', t.tablename);
  end loop;
end $$;

-- Every visitor policy repeats the gate: `site.ipo` shown or labelled (a missing row is hidden). An issue is NSE's;
-- a recovered one also rests on BSE's list (Spec 03 §5.2), so either switch hides it. Child rows need a visible issue.
create policy read_published on ipo.issue for select to anon, authenticated, semantic_owner
  using (exists (select 1 from core.field_policy fp where fp.field_key = 'site.ipo' and fp.status in ('shown','labelled'))
     and not exists (select 1 from core.source s where s.is_suppressed
                       and (s.key = 'nse' or (s.key = 'bse' and issue.recovered))));
create policy read_published on ipo.subscription_book for select to anon, authenticated, semantic_owner
  using (exists (select 1 from core.field_policy fp where fp.field_key = 'site.ipo' and fp.status in ('shown','labelled'))
     and not exists (select 1 from core.source s where s.key = 'nse' and s.is_suppressed)
     and exists (select 1 from ipo.issue i where i.id = issue_id));
create policy read_published on ipo.subscription for select to anon, authenticated, semantic_owner
  using (exists (select 1 from core.field_policy fp where fp.field_key = 'site.ipo' and fp.status in ('shown','labelled'))
     and not exists (select 1 from core.source s where s.key = 'nse' and s.is_suppressed)
     and exists (select 1 from ipo.issue i where i.id = issue_id));
create policy read_published on ipo.price for select to anon, authenticated, semantic_owner
  using (exists (select 1 from core.field_policy fp where fp.field_key = 'site.ipo' and fp.status in ('shown','labelled'))
     and not exists (select 1 from core.source s where s.key = 'nse' and s.is_suppressed)
     and exists (select 1 from ipo.issue i where i.id = issue_id));
-- History from Nifty Indices, each later session from NSE's ind_close_all file (Spec 03 §5.1): either switch hides it.
create policy read_published on ipo.benchmark for select to anon, authenticated, semantic_owner
  using (exists (select 1 from core.field_policy fp where fp.field_key = 'site.ipo' and fp.status in ('shown','labelled'))
     and not exists (select 1 from core.source s where s.key in ('niftyindices','nse') and s.is_suppressed));
create policy read_published on ipo.corporate_action for select to anon, authenticated, semantic_owner
  using (exists (select 1 from core.field_policy fp where fp.field_key = 'site.ipo' and fp.status in ('shown','labelled'))
     and not exists (select 1 from core.source s where s.key = 'nse' and s.is_suppressed)
     and exists (select 1 from ipo.issue i where i.id = issue_id));
-- A return is NSE's prices against two indexes. Withholding one index's columns when its own source is suppressed is
-- IPO-08's views' job (hold the field, not the module); the row itself goes with NSE.
create policy read_published on ipo.return_value for select to anon, authenticated, semantic_owner
  using (exists (select 1 from core.field_policy fp where fp.field_key = 'site.ipo' and fp.status in ('shown','labelled'))
     and not exists (select 1 from core.source s where s.key = 'nse' and s.is_suppressed)
     and exists (select 1 from ipo.issue i where i.id = issue_id));
create policy read_published on ipo.statistic for select to anon, authenticated, semantic_owner
  using (exists (select 1 from core.field_policy fp where fp.field_key = 'site.ipo' and fp.status in ('shown','labelled'))
     and not exists (select 1 from core.source s where s.key = 'nse' and s.is_suppressed));
create policy read_published on ipo.pipeline_row for select to anon, authenticated, semantic_owner
  using (exists (select 1 from core.field_policy fp where fp.field_key = 'site.ipo' and fp.status in ('shown','labelled'))
     and not exists (select 1 from core.source s where s.key = 'sebi' and s.is_suppressed));

------------------------------------------------------------------ sources (Spec 03 §2; Data Audit 03)
insert into core.source (key, name, homepage_url, terms_url, attribution, is_official, allow_raw_export, notes) values
  ('sebi', 'Securities and Exchange Board of India', 'https://www.sebi.gov.in', null, 'Source: SEBI', true, false,
   'The weekly processing status of draft offer documents (a PDF) and its RHP list for prospectus links (Spec 03 §5.8; Data Audit 03). Shown only as Data Audit 03 reading 5 allows. The permission email stays on hold (Spec 03 §0.1 decision 4). Fetched weekly from GitHub''s runners, recognised by content, never by HTTP status. No raw-data export.'),
  ('niftyindices', 'NSE Indices Limited (Nifty Indices)', 'https://www.niftyindices.com', null, 'Source: NSE Indices', true, false,
   'The Nifty IPO index''s history, read once; later closes come from NSE''s ind_close_all file (Spec 03 §5.1). Values before 19 Jul 2024 are back-calculated and labelled so (Spec 03 §5.6). Same posture as nse: non-commercial, cached, end-of-day only, no raw-data export, removed at once on objection.');

------------------------------------------------------------------ field policy (fails closed)
insert into core.field_policy (field_key, status, label, reason) values
  ('site.ipo', 'hidden', null, 'The IPO tracker (Spec 03) is held back until IPO-13''s go-live check passes and Anand flips it');

------------------------------------------------------------------ comments
comment on schema ipo is 'Module 3 (IPO tracker): mainboard IPOs since 2016, their subscription books, prices, the Nifty IPO index, corporate actions, returns, statistics and SEBI''s pipeline. Written only by jobs; visitors read it only through the api views, and only while site.ipo is shown or labelled.';
comment on table ipo.issue is 'One row per mainboard equity IPO (NSE EQ or BE, opened on or after 1 Jan 2016, not an FPO): terms as filed, the split of fresh issue and offer for sale, status and dates. entity_id is set only when the company master already holds the ISIN; this module creates no company.';
comment on table ipo.subscription_book is 'One row per issue and book date: whether the book read cleanly (ok), held nothing (empty) or was held back because its figures don''t agree (broken), with the reason and its raw file. No row means there is no book. Figures may be shown only from a book whose state is ok.';
comment on table ipo.subscription is 'One row per issue, book date and investor category: the book as filed for both exchanges together, with times derived only where NSE gave none. The last book of an issue is final.';
comment on table ipo.price is 'One row per issue and trade date: the exchange''s daily figures from the stored bhavcopies, written once (every session for 13 months, then one a week and the six sessions up to each anniversary), with the computed relative lines (100 on the listing day).';
comment on table ipo.benchmark is 'One row per trade date: the Nifty IPO index close, written once; back_calculated is true for values before 19 Jul 2024.';
comment on table ipo.corporate_action is 'One row per issue, ex-date, kind and subject (the exchange''s wording): the price factor that restates earlier prices, applied or held with its reason.';
comment on table ipo.return_value is 'One row per issue, base (issue price or first day''s close) and horizon: the price return as a fraction, the Nifty IPO and Nifty 50 returns over the same dates and the differences, or the state that explains why there is none.';
comment on table ipo.statistic is 'One row per kind (listing year, subscription bucket, horizon, early lead), key and years after listing: the figures of Spec 03 §5.7, null where fewer than 5 (10 for the early lead) issues stand behind them.';
comment on table ipo.pipeline_row is 'One row per row of SEBI''s weekly processing-status PDF: the as-on date, section, position, company, lead manager, issue type, dates and the PDF''s link.';

comment on column ipo.issue.slug is 'The lower-cased symbol, with -<year opened> if it is already taken; a recovered issue uses its real symbol from EQUITY_L.';
comment on column ipo.issue.symbol is 'NSE symbol as listed in the IPO lists (for a recovered issue, its EQUITY_L symbol, never the bond''s).';
comment on column ipo.issue.isin is 'From the detail record, or from the daily files when the record has none.';
comment on column ipo.issue.exchanges is 'Exchanges the issue listed on, of NSE and BSE.';
comment on column ipo.issue.final_price is 'The final issue price in rupees.';
comment on column ipo.issue.size_text is 'The detail record''s issue-size sentence, as filed.';
comment on column ipo.issue.split_kind is 'How the size text splits the issue: both, fresh_only, ofs_only, not_stated, no_text (rule only: Spec 03 §5.3).';
comment on column ipo.issue.issue_rupees is 'Derived: the parts, or the total, with shares valued at the final price ("up to" amounts, not audited proceeds); null if anything needed is missing.';
comment on column ipo.issue.prospectus_source is 'The core.source key the prospectus link comes from: nse or sebi.';
comment on column ipo.issue.recovered is 'True for an issue filed under another type in NSE''s list and recovered by matching BSE''s mainboard listing (Spec 03 §5.2).';
comment on column ipo.issue.listing_note is 'A note shown with the listing, in words, such as "Listed on BSE first". The rule reads bse_first, never this text.';
comment on column ipo.issue.bse_first is 'True where the issue listed on BSE before NSE (the final price and the listing-day previous close differ by more than 0.5%: Spec 03 §5.2), so it has no listing gain and no returns.';
comment on column ipo.issue.allotment_on is 'Allotment date per SEBI''s T+3 timetable, computed by the job from the exchange calendar; null for an issue closed before 1 Dec 2023, as are refund_on and demat_on.';
comment on column ipo.issue.refund_on is 'The date refunds start, per SEBI''s T+3 timetable.';
comment on column ipo.issue.demat_on is 'The date shares are credited to demat accounts, per SEBI''s T+3 timetable.';
comment on column ipo.issue.now_symbol is 'Today''s symbol, only where it changed since the issue.';
comment on column ipo.issue.last_traded is 'The last trading day, only where the company no longer trades on NSE.';
comment on column ipo.subscription_book.book_date is 'The date of the book''s own "Updated as on" time in IST. Where the book names none (as_on is null), the date the job''s rule gives it.';
comment on column ipo.subscription_book.reason is 'Why the book is empty or broken; required for both.';
comment on column ipo.subscription_book.as_on is 'The book''s own "Updated as on" instant (IST), null where an empty or broken book names none.';
comment on column ipo.subscription.as_on is 'The book''s own "Updated as on" instant (IST), not the run''s.';
comment on column ipo.subscription.times_derived is 'True where NSE gave no times and it is bid divided by offered.';
comment on column ipo.price.rel is '100 times the close divided by the listing-day close times the product of price factors since listing.';
comment on column ipo.return_value.value is 'Close at the horizon divided by base times the factors since listing, less one; rounded to 6 places at the end. Only state ok has one.';
comment on column ipo.statistic.years_after is '0 for listing-year and subscription-bucket rows; 1 to 5 for horizon rows; 2 to 5 for early-lead rows.';
