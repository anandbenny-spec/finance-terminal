-- 0070: profit to owners and NCI are held where they don't add up to the profit for the period. Amounts in ₹ are the
-- filed ones of Tech Mahindra (Q4 FY25, Q3 FY26) and Maruti (Q2 FY23), rounded to the crore; the companies are
-- made up. Rolled back.
begin;
insert into core.source (key, name, attribution) values ('nse', 'NSE', 'Source: NSE') on conflict (key) do nothing;
create temp table t70 (tag text, format text, pat numeric, own numeric, nci numeric) on commit drop;
insert into t70 values
  ('oci',      'ind_as', 1142e7, 203e7,  3e7),     -- Tech Mahindra Q4 FY25: the OCI split on the profit lines
  ('labour',   'ind_as', 1119e7, 199e7,  5e7),     -- Tech Mahindra Q3 FY26: the same
  ('typo',     'ind_as', 2112e7, 212e7,  0),       -- Maruti Q2 FY23
  ('zero',     'nbfc',   500e7,  0,      0),
  ('good',     'ind_as', 1610e7, 1586e7, 24e7),
  ('rounding', 'ind_as', 1000e7, 996e7,  0),       -- inside 0.5%
  ('bank',     'bank',   1000e7, 900e7,  0),       -- a bank's profit comes before minority interest
  ('noowner',  'ind_as', 1000e7, null,   null);
insert into core.entity (kind, market, currency, slug, name, is_published)
select 'company', 'IN', 'INR', 'in-t70-' || tag, 'T70 ' || tag, true from t70;
insert into equity.company (entity_id, isin, nse_symbol, valuation_family)
select e.id, 'INE000T70' || lpad(row_number() over (order by e.slug)::text, 3, '0'), 'T70' || upper(right(e.slug, -7)),
       'operating'
  from core.entity e where e.slug like 'in-t70-%';
insert into core.document (doc_type, entity_id, title, source_id, external_key, source_url, version_no, language)
select 'results_xbrl', e.id, e.slug, s.id, e.slug, 'https://example.test', 1, 'en'
  from core.entity e, core.source s where e.slug like 'in-t70-%' and s.key = 'nse';
insert into equity.filing (document_id, entity_id, basis, format, period_end, filed_at, source_url, exchange, parse_status,
                           parser_version)
select d.id, d.entity_id, 'consolidated', t.format, '2025-03-31', '2025-05-01', 'https://example.test', 'NSE', 'parsed', '5'
  from core.document d join t70 t on d.external_key = 'in-t70-' || t.tag;
insert into equity.financials (document_id, entity_id, basis, period_start, period_end, period_kind, currency, pat,
                               pat_owners, pat_nci)
select d.id, d.entity_id, 'consolidated', '2025-01-01', '2025-03-31', 'quarter', 'INR', t.pat, t.own, t.nci
  from core.document d join t70 t on d.external_key = 'in-t70-' || t.tag;

set local role anon;
select case when count(*) = 4 and bool_and(pat_owners is null and pat_nci is null and pat is not null and owners_held)
            then 'PASS ' else 'FAIL ' end || 'api: lines that do not add up are held, the profit stays'
  from api.company_financials where slug in ('in-t70-oci', 'in-t70-labour', 'in-t70-typo', 'in-t70-zero');
select case when count(*) = 3 and bool_and(pat_owners is not null and not owners_held) then 'PASS ' else 'FAIL ' end
       || 'api: matching lines, rounding and banks are shown'
  from api.company_financials where slug in ('in-t70-good', 'in-t70-rounding', 'in-t70-bank');
select case when count(*) = 1 and bool_and(pat_owners is null and pat = 1000e7 and not owners_held) then 'PASS ' else 'FAIL ' end
       || 'api: a row that files no owners line is left as it is'
  from api.company_financials where slug = 'in-t70-noowner';
reset role;

select case when count(*) = 4 and bool_and(pat_owners is null and pat_nci is null and pat is not null)
            then 'PASS ' else 'FAIL ' end || 'semantic: the same rows are held'
  from semantic.company_financials where company in ('T70 oci', 'T70 labour', 'T70 typo', 'T70 zero');
select case when count(*) = 3 and bool_and(pat_owners is not null) then 'PASS ' else 'FAIL ' end
       || 'semantic: the others are shown'
  from semantic.company_financials where company in ('T70 good', 'T70 rounding', 'T70 bank');
rollback;
