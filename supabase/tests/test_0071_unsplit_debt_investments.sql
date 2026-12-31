-- 0071: the unsplit borrowings and investments reach both company_financials views. Figures are ₹1 crore multiples and
-- the company is made up. Rolled back.
begin;
insert into core.source (key, name, attribution) values ('nse', 'NSE', 'Source: NSE') on conflict (key) do nothing;
insert into core.entity (kind, market, currency, slug, name, is_published)
values ('company', 'IN', 'INR', 'in-t71', 'T71', true);
insert into equity.company (entity_id, isin, nse_symbol, valuation_family)
select id, 'INE000T71001', 'T71', 'mixed' from core.entity where slug = 'in-t71';
insert into core.document (doc_type, entity_id, title, source_id, external_key, source_url, version_no, language)
select 'results_xbrl', e.id, e.slug, s.id, e.slug, 'https://example.test', 1, 'en'
  from core.entity e, core.source s where e.slug = 'in-t71' and s.key = 'nse';
insert into equity.filing (document_id, entity_id, basis, format, period_end, filed_at, source_url, exchange, parse_status,
                           parser_version)
select id, entity_id, 'consolidated', 'nbfc', '2025-03-31', '2025-05-01', 'https://example.test', 'NSE', 'parsed', '3'
  from core.document where external_key = 'in-t71';
insert into equity.financials (document_id, entity_id, basis, period_end, period_kind, currency, borrowings_total,
                               investments_total)
select id, entity_id, 'consolidated', '2025-03-31', 'instant', 'INR', 3e7, 2e7
  from core.document where external_key = 'in-t71';

set local role anon;
select case when count(*) = 1 and bool_and(borrowings_total = 3e7 and investments_total = 2e7
                                           and borrowings_current is null and borrowings_noncurrent is null)
            then 'PASS ' else 'FAIL ' end || 'api: the unsplit borrowings and investments are shown'
  from api.company_financials where slug = 'in-t71';
reset role;

select case when count(*) = 1 and bool_and(borrowings_total = 3e7 and investments_total = 2e7)
            then 'PASS ' else 'FAIL ' end || 'semantic: the same two figures'
  from semantic.company_financials where company = 'T71';
select case when count(*) = 2 then 'PASS ' else 'FAIL ' end || 'semantic: both columns are described'
  from pg_attribute a
 where a.attrelid = 'semantic.company_financials'::regclass and a.attname in ('borrowings_total', 'investments_total')
   and col_description(a.attrelid, a.attnum) is not null;
rollback;
