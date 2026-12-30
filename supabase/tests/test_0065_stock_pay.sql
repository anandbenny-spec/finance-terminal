-- 0065: api.stock_pay's derived figures and held reasons, on made-up US rows. Rolled back.
begin;
insert into core.source (key, name, attribution) values ('sec', 'SEC EDGAR', 'Source: SEC EDGAR')
  on conflict (key) do nothing;
insert into core.entity (kind, market, currency, slug, name, is_published) values
  ('company', 'US', 'USD', 'us-t65a', 'Test A', true),     -- year-end counts, a buyback count
  ('company', 'US', 'USD', 'us-t65b', 'Test B', true),     -- cover-page counts only, then a split
  ('company', 'US', 'USD', 'us-t65c', 'Test C', true),     -- a fourfold jump with no split on record
  ('company', 'US', 'USD', 'us-t65d', 'Test D', true),     -- year-end and cover counts that move differently (0067)
  ('company', 'US', 'USD', 'us-t65e', 'Test E', true);     -- cover counts only, one out of line at a year end (0067)
insert into core.document (doc_type, entity_id, title, source_id, external_key, source_url, version_no, language)
select 'results_xbrl', e.id, e.slug || ' ' || y, s.id, e.slug || '-' || y, 'https://example.test', 1, 'en'
  from core.entity e, core.source s, generate_series(2022, 2025) y
 where e.slug like 'us-t65%' and s.key = 'sec';
insert into equity.filing (document_id, entity_id, basis, format, period_end, filed_at, source_url, exchange, parse_status,
                           parser_version)
select d.id, d.entity_id, 'consolidated', 'us_gaap', make_date(right(d.external_key, 4)::int, 12, 31),
       make_date(right(d.external_key, 4)::int + 1, 2, 1), 'https://example.test/' || d.external_key, 'SEC', 'parsed', '5'
  from core.document d join core.entity e on e.id = d.entity_id where e.slug like 'us-t65%';
insert into equity.financials (document_id, entity_id, basis, period_start, period_end, period_kind, currency,
                               operating_income, stock_pay, buyback_cash, shares_repurchased)
select f.document_id, f.entity_id, 'consolidated', make_date(extract(year from f.period_end)::int, 1, 1), f.period_end,
       'year', 'USD', 1000, 100, 500, 50
  from equity.filing f join core.entity e on e.id = f.entity_id
 where e.slug like 'us-t65%' and f.period_end > '2023-01-01';
insert into equity.financials (document_id, entity_id, basis, period_end, period_kind, currency, shares_year_end,
                               shares_outstanding)
select f.document_id, f.entity_id, 'consolidated', f.period_end, 'instant', 'USD',
       case when e.slug in ('us-t65a', 'us-t65d') then 1000 - 10 * (extract(year from f.period_end)::int - 2022)
            when e.slug = 'us-t65c' then case when f.period_end < '2025-01-01' then 1000 else 4000 end end,
       case when e.slug = 'us-t65a' then 1000 - 14 * (extract(year from f.period_end)::int - 2022)   -- 0.4% apart
            when e.slug = 'us-t65e' then case when f.period_end = '2023-12-31' then 980 else 1000 end
            when e.slug <> 'us-t65c' then 1000 - 20 * (extract(year from f.period_end)::int - 2022) end  -- D: 1% apart
  from equity.filing f join core.entity e on e.id = f.entity_id where e.slug like 'us-t65%';
-- E's quarters either side of the 2023 year end
insert into core.document (doc_type, entity_id, title, source_id, external_key, source_url, version_no, language)
select 'results_xbrl', e.id, 'E ' || q.d, s.id, 'us-t65e-' || q.d, 'https://example.test', 1, 'en'
  from core.entity e, core.source s, (values ('2023-09-30'), ('2024-03-31')) q(d)
 where e.slug = 'us-t65e' and s.key = 'sec';
insert into equity.filing (document_id, entity_id, basis, format, period_end, filed_at, source_url, exchange, parse_status,
                           parser_version)
select d.id, d.entity_id, 'consolidated', 'us_gaap', right(d.external_key, 10)::date, right(d.external_key, 10)::date + 30,
       'https://example.test/' || d.external_key, 'SEC', 'parsed', '5'
  from core.document d where d.external_key in ('us-t65e-2023-09-30', 'us-t65e-2024-03-31');
insert into equity.financials (document_id, entity_id, basis, period_end, period_kind, currency, shares_outstanding)
select f.document_id, f.entity_id, 'consolidated', f.period_end, 'instant', 'USD', 1000
  from equity.filing f join core.document d on d.id = f.document_id
 where d.external_key in ('us-t65e-2023-09-30', 'us-t65e-2024-03-31');
with ev as (
  insert into core.event (event_type, entity_id, starts_on, title, status, slug, is_published)
  select 'corporate_action', id, '2025-06-02', 'Split', 'effective', 'us-t65b-split', true from core.entity where slug = 'us-t65b'
  returning id
)
insert into equity.corporate_action (event_id, kind, ex_date, subject, exchange) select id, 'split', '2025-06-02', 'Split', 'NYSE' from ev;

set local role anon;
select case when count(*) = 3 and bool_and(before_stock_pay = 1100 and share_change = -10 and share_basis = 'year_end'
                                           and buyback_offset = 0.8)
            then 'PASS ' else 'FAIL ' end || 'year-end counts: profit before stock pay, change and offset'
  from api.stock_pay where slug = 'us-t65a' and period_end > '2023-01-01';
select case when before_stock_pay_3y = 3300 and share_change_3y = -30 and shares_repurchased_3y = 150
             and buyback_offset_3y = 0.8 and buyback_cash_3y = 1500
            then 'PASS ' else 'FAIL ' end || 'three-year totals'
  from api.stock_pay where slug = 'us-t65a' and period_end = '2025-12-31';
select case when before_stock_pay_3y is null and buyback_offset_3y is null
            then 'PASS ' else 'FAIL ' end || 'no total without three years'
  from api.stock_pay where slug = 'us-t65a' and period_end = '2024-12-31';
select case when share_change = -20 and share_basis = 'cover_page' and buyback_offset is null
             and buyback_offset_held_reason like 'Year-end share counts%'
            then 'PASS ' else 'FAIL ' end || 'cover-page counts give a change but no offset'
  from api.stock_pay where slug = 'us-t65b' and period_end = '2024-12-31';
select case when share_change is null and buyback_offset is null and share_change_held_reason like 'A share split%'
             and share_change_3y is null and shares_repurchased is null and shares_repurchased_3y is null
             and stock_pay_3y = 300
            then 'PASS ' else 'FAIL ' end || 'a split holds the change and its total, not the money'
  from api.stock_pay where slug = 'us-t65b' and period_end = '2025-12-31';
select case when share_change is null and shares_repurchased is null and buyback_offset is null
             and shares_repurchased_3y is null and buyback_cash_3y = 1500
            then 'PASS ' else 'FAIL ' end || 'a fourfold jump is held even with no split on record'
  from api.stock_pay where slug = 'us-t65c' and period_end = '2025-12-31';
select case when bool_and(shares_before_later_split) then 'PASS ' else 'FAIL ' end || 'a year before a later split says so'
  from api.stock_pay where slug = 'us-t65b' and period_end = '2023-12-31';
select case when share_change is null and share_basis is null and buyback_offset is null and share_change_3y is null
             and buyback_offset_3y is null and shares_repurchased = 50 and buyback_cash_3y = 1500
             and share_change_held_reason like 'The year-end and cover page%'
             and buyback_offset_held_reason like 'The year-end and cover page%'
            then 'PASS ' else 'FAIL ' end || 'counts that move differently hold the change and offset'
  from api.stock_pay where slug = 'us-t65d' and period_end = '2025-12-31';
select case when count(*) = 2 and bool_and(share_change is null and share_basis is null
                                           and share_change_held_reason like 'A cover page share count%')
            then 'PASS ' else 'FAIL ' end || 'a cover count out of line with its neighbours holds both years it ends or starts'
  from api.stock_pay where slug = 'us-t65e' and period_end in ('2023-12-31', '2024-12-31');
rollback;
