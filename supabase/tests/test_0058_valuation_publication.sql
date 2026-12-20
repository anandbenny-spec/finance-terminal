-- Synthetic input shapes from the real operating and lender engines; never source data.
begin;
insert into core.entity (kind,slug,name,market,currency,is_published)
values ('company','fq01-test-in','FQ01 synthetic IN','IN','INR',true),
       ('company','fq01-test-us','FQ01 synthetic US','US','USD',true),
       ('company','fq01-test-lender','FQ01 synthetic Lender','IN','INR',true);
insert into equity.company (entity_id,valuation_family,price_exchange)
select id, case when slug = 'fq01-test-lender' then 'lender' else 'operating' end,
       case when market = 'US' then 'NASDAQ' else 'NSE' end
from core.entity where slug like 'fq01-test-%';
insert into equity.valuation_run (entity_id,kind,as_of,status,reason,price,result,inputs,model_version)
select id, 'dcf_default', '2026-12-18', case when market = 'US' then 'not_applicable' else 'solved' end,
       case when market = 'US' then 'Missing historical growth.' end, 100,
       case when market = 'IN' then 123.45 end,
       jsonb_build_object('company', '{"beta":{"value":"1.23","detail":{"unlevered_beta":"0.9"}},"shares":{"value":"10"}}'::jsonb,
         'capital', '{"cost_of_debt":"0.08","cost_of_debt_raw":"0.07","cost_of_debt_bounded":"floor","cost_of_debt_label":"derived","cost_of_equity":"0.10","wacc":"0.09"}'::jsonb,
         'market', jsonb_build_object('risk_free',jsonb_build_object('unit','fraction','value',case when market = 'IN' then '0.05' else '0.04' end,'source',case when market = 'IN' then 'Synthetic India rate' else 'Synthetic US rate' end,'as_of','2026-12-17')),
         'beta','legacy-beta','cost_of_debt','legacy-debt','unknown_private_section','not public'), 'dcf-1'
from core.entity where slug in ('fq01-test-in','fq01-test-us');
insert into equity.valuation_run (entity_id,kind,as_of,status,price,result,inputs,model_version)
select id, 'implied_roe','2026-12-18','solved',100,0.15,
       '{"lender":{"beta":{"value":"1.25"},"pb":{"value":"2"}},"model":{"cost_of_equity":"0.1","terminal_growth":"0.05"}}', 'implied-roe-1'
from core.entity where slug = 'fq01-test-lender';
insert into equity.valuation_scenario (run_id,growth,ebit_margin,wacc,value_per_share)
select r.id,0.10,0.20,0.09,case when e.market = 'IN' then 123.45 else 234.56 end
from equity.valuation_run r join core.entity e on r.entity_id = e.id where e.slug in ('fq01-test-in','fq01-test-us');
update core.field_policy set status = 'labelled', label = 'model-implied' where field_key in ('equity.dcf_scenario','equity.implied_roe');
update core.field_policy set status = 'hidden' where field_key in ('equity.beta','equity.cost_of_debt');
set local role anon;
select case when count(*) = 2 and bool_and(inputs #> '{company,beta}' is null and inputs #> '{capital,cost_of_debt}' is null
 and inputs #> '{capital,cost_of_debt_raw}' is null and inputs #> '{capital,cost_of_debt_label}' is null
 and inputs #> '{capital,cost_of_debt_bounded}' is null and inputs #> '{capital,cost_of_equity}' is null
 and not inputs ? 'beta' and not inputs ? 'cost_of_debt' and not inputs ? 'unknown_private_section'
 and inputs #>> '{company,shares,value}' = '10' and inputs #>> '{capital,wacc}' = '0.09')
 then 'PASS ' else 'FAIL ' end || 'nested and legacy fields hidden; independently permitted inputs retained'
from api.company_valuation where slug in ('fq01-test-in','fq01-test-us');
select case when count(*) = 1 and bool_and(inputs #> '{lender,beta}' is null and inputs #> '{model,cost_of_equity}' is null and inputs #>> '{lender,pb,value}' = '2')
 then 'PASS ' else 'FAIL ' end || 'lender beta and dependent cost of equity hidden'
from api.company_valuation where slug = 'fq01-test-lender';
select case when count(*) = 2 and bool_and(v.revision_key is not null and v.revision_key = s.revision_key and v.currency = s.currency
 and s.terminal_growth_assumption->>'value' = case when s.market = 'US' then '0.04' else '0.05' end
 and s.terminal_growth_assumption->>'source' = case when s.market = 'US' then 'Synthetic US rate' else 'Synthetic India rate' end
 and s.terminal_growth_assumption->>'as_of' = '2026-12-17'
 and s.value_per_share = case when s.market = 'US' then 234.56 else 123.45 end)
 then 'PASS ' else 'FAIL ' end || 'both currencies, parent revision and source, including unavailable baseline'
from api.company_valuation v join api.valuation_scenarios s using (slug) where v.slug in ('fq01-test-in','fq01-test-us');
select revision_key as original_revision from api.company_valuation where slug = 'fq01-test-in' \gset
reset role;
-- An in-place revision changes the baseline and grid without changing price date or the three coordinates.
update equity.valuation_run set result = 155.67, inputs = jsonb_set(inputs,'{company,shares,value}','"8"')
where entity_id = (select id from core.entity where slug = 'fq01-test-in');
update equity.valuation_scenario set value_per_share = 155.67 where run_id = (select r.id from equity.valuation_run r join core.entity e on e.id = r.entity_id where e.slug = 'fq01-test-in');
set local role anon;
select case when count(*) = 1 and bool_and(v.revision_key <> :'original_revision' and v.revision_key = s.revision_key
 and v.as_of = '2026-12-18' and s.growth = 0.10 and s.ebit_margin = 0.20 and s.wacc = 0.09 and v.result = 155.67 and s.value_per_share = 155.67)
 then 'PASS ' else 'FAIL ' end || 'same-date revision changes token and preserves stored precision'
from api.company_valuation v join api.valuation_scenarios s using (slug) where v.slug = 'fq01-test-in';
reset role;
-- Missing policy rows fail closed while the main model gate remains open.
delete from core.field_policy where field_key in ('equity.beta','equity.cost_of_debt');
set local role authenticated;
select case when count(*) = 1 and bool_and(inputs #> '{company,beta}' is null and inputs #> '{capital,cost_of_debt}' is null and result = 155.67)
 then 'PASS ' else 'FAIL ' end || 'missing policies fail closed for authenticated readers'
from api.company_valuation where slug = 'fq01-test-in';
reset role;
insert into core.field_policy (field_key,status,label,reason) values ('equity.beta','labelled','derived','test'),('equity.cost_of_debt','labelled','derived','test');
set local role anon;
select case when count(*) = 1 and bool_and(inputs #>> '{company,beta,value}' = '1.23' and inputs #>> '{capital,cost_of_debt}' = '0.08')
 then 'PASS ' else 'FAIL ' end || 'independent shown inputs still published'
from api.company_valuation where slug = 'fq01-test-in';
reset role;
-- The current family, not the stored run's family, governs eligibility.
update equity.company set valuation_family = 'lender' where entity_id = (select id from core.entity where slug = 'fq01-test-in');
update equity.company set valuation_family = 'insurer' where entity_id = (select id from core.entity where slug = 'fq01-test-us');
set local role anon;
select case when count(*) = 2 and bool_and(v.state = 'not_applicable' and v.result is null and v.inputs is null and v.revision_key is null
 and s.state = 'not_applicable' and s.growth is null and s.wacc is null and s.ebit_margin is null and s.value_per_share is null and s.revision_key is null and s.terminal_growth_assumption is null)
 then 'PASS ' else 'FAIL ' end || 'lender and insurer reclassification hides old baseline and grid'
from api.company_valuation v join api.valuation_scenarios s using (slug) where v.slug in ('fq01-test-in','fq01-test-us');
reset role;
update equity.company set valuation_family = 'mixed' where entity_id = (select id from core.entity where slug = 'fq01-test-in');
set local role anon;
select case when count(*) = 1 and bool_and(v.state = 'not_applicable' and v.result is null and v.inputs is null and s.state = 'not_applicable' and s.value_per_share is null)
 then 'PASS ' else 'FAIL ' end || 'mixed reclassification hides all DCF outputs'
from api.company_valuation v join api.valuation_scenarios s using (slug) where v.slug = 'fq01-test-in';
reset role;
update equity.company set valuation_family = 'operating' where entity_id in (select id from core.entity where slug in ('fq01-test-in','fq01-test-us'));
update core.field_policy set status = 'hidden' where field_key = 'equity.dcf_scenario';
set local role anon;
select case when count(*) = 2 and bool_and(v.state = 'held' and v.result is null and v.inputs is null and v.revision_key is null
 and s.state = 'held' and s.value_per_share is null and s.growth is null and s.revision_key is null and s.terminal_growth_assumption is null)
 then 'PASS ' else 'FAIL ' end || 'model publication gate hides values, axes and added metadata'
from api.company_valuation v join api.valuation_scenarios s using (slug) where v.slug in ('fq01-test-in','fq01-test-us');
reset role;
update core.field_policy set status = 'labelled' where field_key = 'equity.dcf_scenario';
update core.source set is_suppressed = true where key = 'damodaran';
set local role anon;
select case when (select count(*) from api.company_valuation where slug like 'fq01-test-%') = 0
 and (select count(*) from api.valuation_scenarios where slug like 'fq01-test-%') = 0
 then 'PASS ' else 'FAIL ' end || 'existing source suppression still prevents publication';
reset role;
rollback;
