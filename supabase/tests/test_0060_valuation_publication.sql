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
       case when market = 'IN' then 18.48 end,
       jsonb_build_object('company', '{
            "revenue_ttm": {"value": "100", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "ebit_ttm": {"value": "20", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "revenue_3fy": {"value": "300", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "ebit_3fy": {"value": "60", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "tax_3fy": {"value": "15", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "pbt_3fy": {"value": "60", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "opening_capital_3fy": {"value": "150", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "cash_and_investments": {"value": "0", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "debt": {"value": "10", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "nci": {"value": "0", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "shares": {"value": "10", "unit": "shares", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "market_cap": {"value": "90", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "beta": {"value": "1.23", "unit": "beta", "as_of": "2026-12-17", "source": "Synthetic filed input", "detail": {"unlevered_beta": "0.9"}},
            "finance_cost_fy": {"value": "1", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "debt_opening_fy": {"value": "10", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "debt_closing_fy": {"value": "10", "unit": "money", "as_of": "2026-12-17", "source": "Synthetic filed input"},
            "revenue_cagr_3y": {"value": "0.10", "unit": "fraction", "as_of": "2026-12-17", "source": "Synthetic filed input"}
         }'::jsonb || jsonb_build_object('key',slug,'market',market,'currency',currency,'family','operating')
          || case when market='US' then '{"revenue_cagr_3y":{"unit":"fraction","value":null,"held":"Missing historical growth.","source":"Synthetic filings","as_of":null}}'::jsonb else '{}'::jsonb end,
         'drivers', jsonb_build_object('terminal_growth',case when market = 'IN' then '0.05' else '0.04' end,'margin','0.20','wacc','0.11892','tax_effective','0.25','tax_marginal','0.25','sales_to_capital','2','revenue0','100','cash','0','debt','10','nci','0','shares','10'),
         'growth', '{"used":"0.10","revenue_cagr_3y":"0.10","clamped":false}'::jsonb,
         'settings', '{"growth_clamp":["-0.05","0.25"],"kd_spread":"0.06","max_effective_tax":"0.5","grid_growth":["0.10"],"grid_margin_steps":["0"]}'::jsonb
             || jsonb_build_object('grid_wacc_steps',case when market='IN' then '["-0.02892","-0.07892","-0.03892","-0.00892"]'::jsonb else '["-0.01992"]'::jsonb end),
         'capital', '{"cost_of_debt":"0.10","cost_of_debt_raw":"0.10","cost_of_debt_bounded":null,"cost_of_debt_label":"derived","cost_of_equity":"0.1238","wacc":"0.11892","weight_equity":"0.9","weight_debt":"0.1"}'::jsonb,
         'market', '{"erp":{"value":"0.06","unit":"fraction","as_of":"2026-12-17","source":"Synthetic filed input"},"gross_yield":{"value":"0.07","unit":"fraction","as_of":"2026-12-17","source":"Synthetic filed input"},"marginal_tax":{"value":"0.25","unit":"fraction","as_of":"2026-12-17","source":"Synthetic filed input"}}'::jsonb || jsonb_build_object('market',market,'currency',currency,'risk_free',jsonb_build_object('unit','fraction','value',case when market = 'IN' then '0.05' else '0.04' end,'source',case when market = 'IN' then 'Synthetic India rate' else 'Synthetic US rate' end,'as_of','2026-12-17')),
         'beta','legacy-beta','cost_of_debt','legacy-debt','unknown_private_section','not public')
         -- The engine's stored projection; 18.48 and every cell value below are dcf-1's own outputs for these
         -- synthetic operands (computed with ft.equity.valuation.dcf), since the views now replay each published value.
         || case when market = 'IN' then '{"projection":{"per_share":"18.4838098366741503607999394"}}'::jsonb else '{}'::jsonb end, 'dcf-1'
from core.entity where slug in ('fq01-test-in','fq01-test-us');
-- A missing CAGR default run returns only raw company/market/settings, while its independent grid still computes.
update equity.valuation_run set inputs = inputs - 'drivers' - 'capital' - 'growth'
where entity_id=(select id from core.entity where slug='fq01-test-us');
insert into equity.valuation_run (entity_id,kind,as_of,status,price,result,inputs,model_version)
select id, 'implied_roe','2026-12-18','solved',100,0.15,
       '{"lender":{"beta":{"value":"1.25"},"pb":{"value":"2"}},"model":{"cost_of_equity":"0.1","terminal_growth":"0.05"}}', 'implied-roe-1'
from core.entity where slug = 'fq01-test-lender';
insert into equity.valuation_scenario (run_id,growth,ebit_margin,wacc,value_per_share)
select r.id,0.10,0.20,0.09,case when e.market = 'IN' then 26.98 else 26.41 end
from equity.valuation_run r join core.entity e on r.entity_id = e.id where e.slug in ('fq01-test-in','fq01-test-us');
update core.field_policy set status = 'labelled', label = 'model-implied' where field_key in ('equity.dcf_scenario','equity.implied_roe');
update core.field_policy set status = 'hidden' where field_key in ('equity.beta','equity.cost_of_debt');
set local role anon;
select case when count(*) = 2 and bool_and(state='held' and inputs is null and result is null and revision_key is null)
 then 'PASS ' else 'FAIL ' end || 'both closed dependencies hold all operating output and nested evidence'
from api.company_valuation where slug in ('fq01-test-in','fq01-test-us');
select case when count(*) = 2 and bool_and(state='held' and value_per_share is null and growth is null and terminal_growth_assumption is null)
 then 'PASS ' else 'FAIL ' end || 'both closed dependencies hold scenarios and axes'
from api.valuation_scenarios where slug in ('fq01-test-in','fq01-test-us');
select case when count(*) = 1 and bool_and(state='held' and inputs is null and result is null)
 then 'PASS ' else 'FAIL ' end || 'lender beta and dependent cost of equity hidden'
from api.company_valuation where slug = 'fq01-test-lender';
reset role;
update core.field_policy set status='labelled' where field_key='equity.beta';
set local role authenticated;
select case when count(*)=2 and bool_and(state='held' and inputs is null and result is null) then 'PASS ' else 'FAIL ' end || 'debt-cost gate alone holds operating models with unproven zero debt'
from api.company_valuation where slug in ('fq01-test-in','fq01-test-us');
select case when count(*)=1 and bool_and(state='value' and result=0.15) then 'PASS ' else 'FAIL ' end || 'lender remains independent of debt-cost gate'
from api.company_valuation where slug='fq01-test-lender';
reset role;
select inputs as debt_original from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-in' \gset
update equity.valuation_run set inputs=inputs || jsonb_build_object(
  'company',jsonb_set(inputs->'company','{debt,value}','"0"'),
  'drivers',inputs->'drivers' || '{"debt":"0","wacc":"0.1238"}'::jsonb,
  'capital','{"cost_of_equity":"0.1238","wacc":"0.1238","weight_equity":"1","weight_debt":"0","cost_of_debt":null,"cost_of_debt_raw":null,"cost_of_debt_label":"derived","cost_of_debt_bounded":null}'::jsonb,
  'settings',jsonb_set(inputs->'settings','{grid_wacc_steps}','["-0.0338"]'),
  'projection','{"per_share":"18.47585023008096840679977358"}'::jsonb)
where entity_id=(select id from core.entity where slug='fq01-test-in');
update equity.valuation_scenario set value_per_share=27.98 where run_id=(select r.id from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-in');
set local role anon;
select case when count(*)=1 and bool_and(v.state='value' and v.result=18.48 and s.state='value' and s.value_per_share=27.98 and v.inputs #> '{capital,cost_of_debt}' is null
 and v.inputs #> '{capital,cost_of_debt_raw}' is null and v.inputs #> '{capital,cost_of_debt_label}' is null and v.inputs #> '{capital,cost_of_debt_bounded}' is null
 and not v.inputs ? 'cost_of_debt' and not v.inputs ? 'unknown_private_section' and v.inputs #>> '{company,beta,value}'='1.23' and v.inputs #>> '{company,shares,value}'='10')
 then 'PASS ' else 'FAIL ' end || 'debt-free exception retains permitted evidence and redacts nested and legacy debt costs'
from api.company_valuation v join api.valuation_scenarios s using(slug) where v.slug='fq01-test-in';
reset role;
-- FQ-01 re-review (26 Dec 2026), finding 3: with the debt-cost gate closed, a debt-free company's proof runs once, not
-- once for every column that reads it. Two checks read the evidence (the grid's own and the proof), and the planner may run
-- each for every stored default run before it matches the company, so the bound is twice those runs. Repeats made it 10.
-- v::text reads every column, as the page does. A query that reads one column would hide the repeats.
create function pg_temp.calls(fn text) returns bigint language sql as
 $$ select coalesce(sum(calls),0)::bigint from pg_stat_xact_user_functions where schemaname = 'equity' and funcname = fn $$;
set local track_functions = 'pl';
select pg_temp.calls('dcf_evidence') as evidence_before, 2 * count(*) as evidence_bound from equity.valuation_run where kind='dcf_default' \gset
set local role anon;
select count(*) filter (where v.state = 'value' and v::text <> '') as proven_cells from (select * from api.valuation_scenarios where slug='fq01-test-in' offset 0) v \gset
reset role;
select case when :proven_cells = 1 and pg_temp.calls('dcf_evidence') - :evidence_before between 1 and :evidence_bound
 then 'PASS ' else 'FAIL ' end || 'a closed debt-cost gate never repeats the zero-debt proof for each column (' || pg_temp.calls('dcf_evidence') - :evidence_before || ' evidence calls)';
set local track_functions = 'none';
update equity.valuation_run set inputs=:'debt_original'::jsonb where entity_id=(select id from core.entity where slug='fq01-test-in');
update equity.valuation_scenario set value_per_share=26.98 where run_id=(select r.id from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-in');
update core.field_policy set status='labelled' where field_key='equity.cost_of_debt';
update core.field_policy set status='hidden' where field_key='equity.beta';
set local role anon;
select case when count(*)=3 and bool_and(state='held' and result is null and inputs is null) then 'PASS ' else 'FAIL ' end || 'beta gate alone holds both operating and lender models' from api.company_valuation where slug like 'fq01-test-%';
reset role;
update core.field_policy set status='labelled' where field_key='equity.beta';
set local role anon;
select case when count(*) = 2 and bool_and(v.revision_key is not null and v.revision_key = s.revision_key and v.currency = s.currency
 and s.terminal_growth_assumption->>'value' = case when s.market = 'US' then '0.04' else '0.05' end
 and s.terminal_growth_assumption->>'source' = case when s.market = 'US' then 'Synthetic US rate' else 'Synthetic India rate' end
 and s.terminal_growth_assumption->>'as_of' = '2026-12-17'
 and s.scenario_axes->>'model_version'='dcf-1' and s.scenario_axes->'growth'='[0.10]'::jsonb
 and s.value_per_share = case when s.market = 'US' then 26.41 else 26.98 end)
 then 'PASS ' else 'FAIL ' end || 'both currencies, parent revision and source, including unavailable baseline'
from api.company_valuation v join api.valuation_scenarios s using (slug) where v.slug in ('fq01-test-in','fq01-test-us');
select revision_key as original_revision from api.company_valuation where slug = 'fq01-test-in' \gset
reset role;
-- An in-place revision changes the baseline and grid without changing price date or the three coordinates.
update equity.valuation_run set result = 23.10, inputs = jsonb_set(jsonb_set(jsonb_set(inputs,'{company,shares,value}','"8"'),'{drivers,shares}','"8"'),
  '{projection,per_share}','"23.10476229584268795099992425"')
where entity_id = (select id from core.entity where slug = 'fq01-test-in');
update equity.valuation_scenario set value_per_share = 33.72 where run_id = (select r.id from equity.valuation_run r join core.entity e on e.id = r.entity_id where e.slug = 'fq01-test-in');
set local role anon;
select case when count(*) = 1 and bool_and(v.revision_key <> :'original_revision' and v.revision_key = s.revision_key
 and v.as_of = '2026-12-18' and s.growth = 0.10 and s.ebit_margin = 0.20 and s.wacc = 0.09 and v.result = 23.10 and s.value_per_share = 33.72)
 then 'PASS ' else 'FAIL ' end || 'same-date revision changes token and preserves stored precision'
from api.company_valuation v join api.valuation_scenarios s using (slug) where v.slug = 'fq01-test-in';
reset role;
-- Same parent, grid-only correction must invalidate an earlier independently fetched baseline token.
set local role anon;
select revision_key as before_grid_change from api.company_valuation where slug = 'fq01-test-in' \gset
reset role;
-- A tuple revision of the grid alone (same value: a changed value is no longer publishable, since it must replay).
update equity.valuation_scenario set value_per_share = value_per_share where run_id = (select r.id from equity.valuation_run r join core.entity e on e.id = r.entity_id where e.slug = 'fq01-test-in');
set local role anon;
select case when count(*) = 1 and bool_and(v.revision_key <> :'before_grid_change' and v.revision_key = s.revision_key and v.result = 23.10 and s.value_per_share = 33.72)
 then 'PASS ' else 'FAIL ' end || 'grid-only correction invalidates independently read prior token'
from api.company_valuation v join api.valuation_scenarios s using (slug) where v.slug = 'fq01-test-in';
reset role;
-- FQ-01 P1 (25 Dec 2026): a published value must be dcf-1's own output for its operands and coordinates. Each forged
-- value below sits beside the original, complete evidence. The genuine values are restored after each case.
update equity.valuation_run set result=12345.67 where entity_id=(select id from core.entity where slug='fq01-test-in') and kind='dcf_default';
set local role anon;
select case when (select count(*) from api.company_valuation where slug='fq01-test-in' and kind='dcf_default' and result is null and state<>'value')=1
 and (select count(*) from api.valuation_scenarios where slug='fq01-test-in' and value_per_share=33.72)=1
 then 'PASS ' else 'FAIL ' end || 'a baseline replaced alone is held and its grid still publishes';
reset role;
update equity.valuation_run set result=12345.67, inputs=jsonb_set(inputs,'{projection,per_share}','"12345.67"')
where entity_id=(select id from core.entity where slug='fq01-test-in') and kind='dcf_default';
set local role anon;
select case when (select count(*) from api.company_valuation where slug='fq01-test-in' and kind='dcf_default' and result is null)=1
 then 'PASS ' else 'FAIL ' end || 'a baseline replaced with its projection copy is held';
reset role;
update equity.valuation_run set result=23.10, inputs=jsonb_set(inputs,'{projection,per_share}','"23.10476229584268795099992425"')
where entity_id=(select id from core.entity where slug='fq01-test-in') and kind='dcf_default';
update equity.valuation_run set inputs=inputs - 'projection' where entity_id=(select id from core.entity where slug='fq01-test-in') and kind='dcf_default';
set local role anon;
select case when (select count(*) from api.company_valuation where slug='fq01-test-in' and kind='dcf_default' and result is null)=1
 then 'PASS ' else 'FAIL ' end || 'a solved baseline without its stored projection is held';
reset role;
update equity.valuation_run set inputs=inputs || '{"projection":{"per_share":"23.10476229584268795099992425"}}'::jsonb
where entity_id=(select id from core.entity where slug='fq01-test-in') and kind='dcf_default';
update equity.valuation_scenario set value_per_share=54321.09 where run_id=(select r.id from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-in');
update equity.valuation_scenario set value_per_share=99.99 where run_id=(select r.id from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-us');
set local role anon;
select case when (select count(*) from api.valuation_scenarios where slug in ('fq01-test-in','fq01-test-us') and state='not_applicable' and value_per_share is null)=2
 and (select count(*) from api.company_valuation where slug='fq01-test-in' and kind='dcf_default' and result=23.10)=1
 then 'PASS ' else 'FAIL ' end || 'a cell replaced alone is held, under a solved parent and a missing-CAGR parent alike';
reset role;
update equity.valuation_scenario set value_per_share=33.72 where run_id=(select r.id from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-in');
update equity.valuation_scenario set value_per_share=26.41 where run_id=(select r.id from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-us');
-- Stale evidence on a rerun: the operands move (shares 8 to 10) and the old result, projection and cell stay.
select inputs as replay_current from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-in' and r.kind='dcf_default' \gset
update equity.valuation_run set inputs=jsonb_set(jsonb_set(inputs,'{company,shares,value}','"10"'),'{drivers,shares}','"10"')
where entity_id=(select id from core.entity where slug='fq01-test-in') and kind='dcf_default';
set local role anon;
select case when (select count(*) from api.company_valuation where slug='fq01-test-in' and kind='dcf_default' and result is null)=1
 and (select count(*) from api.valuation_scenarios where slug='fq01-test-in' and value_per_share is null)=1
 then 'PASS ' else 'FAIL ' end || 'stale baseline and cell beside a rerun''s new evidence are held';
reset role;
update equity.valuation_run set inputs=:'replay_current'::jsonb where entity_id=(select id from core.entity where slug='fq01-test-in') and kind='dcf_default';
set local role anon;
select case when (select count(*) from api.company_valuation where slug='fq01-test-in' and kind='dcf_default' and result=23.10)=1
 and (select count(*) from api.valuation_scenarios where slug='fq01-test-in' and value_per_share=33.72)=1
 then 'PASS ' else 'FAIL ' end || 'the genuine baseline and cell publish again (control)';
reset role;
-- The FQ-01 re-review (26 Dec 2026), finding 4: the tolerance is a fixed 1e-9 of a half-cent, not a share of the value.
select case when not equity.dcf_cents_match(10000000.01,10000000) and not equity.dcf_cents_match(9999999.99,10000000)
 and not equity.dcf_cents_match(-10000000.01,-10000000) and not equity.dcf_cents_match(1.00,1.00500001)
 then 'PASS ' else 'FAIL ' end || 'a value one cent out does not match, however large the value';
select case when equity.dcf_cents_match(10000000,10000000) and equity.dcf_cents_match(10000000.00,10000000.005)
 and equity.dcf_cents_match(10000000.01,10000000.005) and equity.dcf_cents_match(1.00,1.0050000005) and equity.dcf_cents_match(1.01,1.0050000005)
 then 'PASS ' else 'FAIL ' end || 'both neighbouring cents still match at a half-cent, at any size (control)';
-- Finding 3: a cell's model replay runs once, not once for every column that reads it.
insert into equity.valuation_scenario (run_id,growth,ebit_margin,wacc,value_per_share)
select r.id, 0.10, 0.20, x.wacc, 1 from equity.valuation_run r join core.entity e on e.id = r.entity_id
cross join (values (0.08::numeric),(0.11)) x(wacc) where e.slug = 'fq01-test-in';
set local track_functions = 'pl';
select pg_temp.calls('dcf_replay') as replays_before \gset
set local role anon;
select count(*) filter (where v.state = 'value' and v::text <> '') as published_cells from (select * from api.valuation_scenarios where slug='fq01-test-in' offset 0) v \gset
reset role;
select case when :published_cells = 1 and pg_temp.calls('dcf_replay') - :replays_before = 3
 then 'PASS ' else 'FAIL ' end || 'three cells replay the model three times (' || pg_temp.calls('dcf_replay') - :replays_before || ')';
set local track_functions = 'none';
delete from equity.valuation_scenario where run_id=(select r.id from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-in') and wacc<>0.09;
-- Invalid economics, malformed dates and nonfinite numbers never publish a cell.
insert into equity.valuation_scenario (run_id,growth,ebit_margin,wacc,value_per_share)
select r.id, 0.10, 0.20, x.wacc, x.result from equity.valuation_run r join core.entity e on e.id = r.entity_id
cross join (values (0.04::numeric,777::numeric),(0.08,'Infinity'::numeric),(0.11,'NaN'::numeric)) x(wacc,result) where e.slug = 'fq01-test-in';
set local role authenticated;
select case when count(*) = 3 and bool_and(state='not_applicable' and value_per_share is null) then 'PASS ' else 'FAIL ' end || 'invalid WACC or nonfinite grid values withheld'
from api.valuation_scenarios where slug='fq01-test-in' and wacc in (0.04,0.08,0.11);
reset role;
update equity.valuation_run set inputs=jsonb_set(inputs,'{market,risk_free,as_of}','"2026-02-30"') where entity_id=(select id from core.entity where slug='fq01-test-us');
set local role anon;
select case when count(*)=1 and bool_and(value_per_share is null and terminal_growth_assumption is null) then 'PASS ' else 'FAIL ' end || 'impossible observation date holds terminal evidence and cell'
from api.valuation_scenarios where slug='fq01-test-us';
reset role;
update equity.valuation_run set inputs=jsonb_set(inputs,'{market,risk_free,as_of}','"2026-12-17"') where entity_id=(select id from core.entity where slug='fq01-test-us');
update equity.valuation_run set inputs=jsonb_set(inputs,'{company,currency}','"USD"') where entity_id=(select id from core.entity where slug='fq01-test-in');
set local role anon;
select case when count(*)=1 and bool_and(result is null and state='not_applicable' and inputs is null) then 'PASS ' else 'FAIL ' end || 'mislabeled company currency withholds baseline'
from api.company_valuation where slug='fq01-test-in';
select case when count(*)=4 and bool_and(value_per_share is null and terminal_growth_assumption is null) then 'PASS ' else 'FAIL ' end || 'mislabeled company currency withholds grid'
from api.valuation_scenarios where slug='fq01-test-in';
reset role;
update equity.valuation_run set inputs=jsonb_set(inputs,'{company,currency}','"INR"') where entity_id=(select id from core.entity where slug='fq01-test-in');
delete from equity.valuation_scenario where run_id=(select r.id from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-in') and wacc<>0.09;
-- Missing policy rows fail closed while the main model gate remains open.
delete from core.field_policy where field_key in ('equity.beta','equity.cost_of_debt');
set local role authenticated;
select case when count(*) = 1 and bool_and(inputs is null and result is null and state='held')
 then 'PASS ' else 'FAIL ' end || 'missing policies fail closed for authenticated readers'
from api.company_valuation where slug = 'fq01-test-in';
reset role;
insert into core.field_policy (field_key,status,label,reason) values ('equity.beta','labelled','derived','test'),('equity.cost_of_debt','labelled','derived','test');
set local role anon;
select case when count(*) = 1 and bool_and(inputs #>> '{company,beta,value}' = '1.23' and inputs #>> '{capital,cost_of_debt}' = '0.10')
 then 'PASS ' else 'FAIL ' end || 'independent shown inputs still published'
from api.company_valuation where slug = 'fq01-test-in';
reset role;
-- The current family, not the stored run's family, governs eligibility.
update equity.company set valuation_family = 'lender' where entity_id = (select id from core.entity where slug = 'fq01-test-in');
update equity.company set valuation_family = 'insurer' where entity_id = (select id from core.entity where slug = 'fq01-test-us');
set local role anon;
select case when count(*) = 2 and bool_and(v.state = 'not_applicable' and v.result is null and v.inputs is null and v.revision_key is null
 and s.state = 'not_applicable' and s.growth is null and s.wacc is null and s.ebit_margin is null and s.value_per_share is null and s.revision_key is null and s.terminal_growth_assumption is null and s.scenario_axes is null)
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
 and s.state = 'held' and s.value_per_share is null and s.growth is null and s.revision_key is null and s.terminal_growth_assumption is null and s.scenario_axes is null)
 then 'PASS ' else 'FAIL ' end || 'model publication gate hides values, axes and added metadata'
from api.company_valuation v join api.valuation_scenarios s using (slug) where v.slug in ('fq01-test-in','fq01-test-us');
reset role;
update core.field_policy set status = 'labelled' where field_key = 'equity.dcf_scenario';
-- Each bad payload has a valid entity and otherwise ordinary numeric result. Validate the stored evidence as data.
insert into core.entity(kind,slug,name,market,currency,is_published)
select 'company','fq01-bad-'||x.key,'FQ01 malformed evidence','IN','INR',true from (values
 ('rate'),('unit'),('date'),('source'),('drivers'),('version'),('result'),('empty'),('shares'),('missing-input'),('wrong-unit')) x(key);
insert into equity.company(entity_id,valuation_family,price_exchange)
select id,'operating','NSE' from core.entity where slug like 'fq01-bad-%';
insert into equity.valuation_run(entity_id,kind,as_of,status,result,inputs,model_version)
select e.id,'dcf_default','2026-12-18','solved',case when e.slug='fq01-bad-result' then 'NaN'::numeric else 23.10 end,
  case e.slug
    when 'fq01-bad-rate' then jsonb_set(r.inputs,'{market,risk_free,value}','"Infinity"')
    when 'fq01-bad-unit' then jsonb_set(r.inputs,'{market,risk_free,unit}','"money"')
    when 'fq01-bad-date' then r.inputs #- '{market,risk_free,as_of}'
    when 'fq01-bad-source' then jsonb_set(r.inputs,'{market,risk_free,source}','[]')
    when 'fq01-bad-drivers' then jsonb_set(r.inputs,'{drivers,terminal_growth}','"0.06"')
    when 'fq01-bad-empty' then '{}'::jsonb
    when 'fq01-bad-shares' then jsonb_set(r.inputs,'{company,shares,value}','"999"')
    when 'fq01-bad-missing-input' then r.inputs #- '{company,ebit_ttm}'
    when 'fq01-bad-wrong-unit' then jsonb_set(r.inputs,'{company,cash_and_investments,unit}','"fraction"')
    else r.inputs end,
  case when e.slug='fq01-bad-version' then 'dcf-2' else 'dcf-1' end
from core.entity e cross join equity.valuation_run r join core.entity parent on parent.id=r.entity_id
where e.slug like 'fq01-bad-%' and parent.slug='fq01-test-in';
update equity.valuation_run r set inputs=jsonb_set(inputs,'{company,key}',to_jsonb(e.slug))
from core.entity e where e.id=r.entity_id and e.slug like 'fq01-bad-%' and inputs ? 'company';
insert into equity.valuation_scenario(run_id,growth,ebit_margin,wacc,value_per_share)
select r.id,0.10,0.20,0.09,33.72 from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug like 'fq01-bad-%';
set local role authenticated;
select case when count(*)=11 and bool_and(result is null and state='not_applicable') then 'PASS ' else 'FAIL ' end || 'malformed solved baselines cannot publish a result'
from api.company_valuation where slug like 'fq01-bad-%';
select case when count(*)=10 and bool_and(value_per_share is null and terminal_growth_assumption is null) then 'PASS ' else 'FAIL ' end || 'malformed independent grid terminal evidence cannot publish a result'
from api.valuation_scenarios where slug like 'fq01-bad-%' and slug<>'fq01-bad-result';
select case when count(*)=1 and bool_and(state='value' and value_per_share=33.72) then 'PASS ' else 'FAIL ' end || 'independent valid grid survives a nonfinite baseline result'
from api.valuation_scenarios where slug='fq01-bad-result';
reset role;
-- The current DCF expression divides by WACC, even if risk-free growth is negative.
update equity.valuation_run set inputs=jsonb_set(jsonb_set(inputs,'{market,risk_free,value}','"-0.01"'),'{settings,grid_wacc_steps}','["-0.06492","-0.06992"]')
where entity_id=(select id from core.entity where slug='fq01-test-us');
insert into equity.valuation_scenario (run_id,growth,ebit_margin,wacc,value_per_share)
select r.id,0.10,0.20,w.wacc,80 from equity.valuation_run r join core.entity e on e.id=r.entity_id cross join (values (0::numeric),(-0.005::numeric)) w(wacc) where e.slug='fq01-test-us';
set local role anon;
select case when count(*)=2 and bool_and(state='not_applicable' and value_per_share is null and terminal_growth_assumption->>'value'='-0.01') then 'PASS ' else 'FAIL ' end || 'nonpositive WACC withheld even above negative terminal growth'
from api.valuation_scenarios where slug='fq01-test-us' and wacc<=0;
reset role;
delete from equity.valuation_scenario where run_id=(select r.id from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-us') and wacc<0;
select case when count(*)=2 and bool_and('security_invoker=true'=any(reloptions)
 and has_table_privilege('anon',oid,'select') and has_table_privilege('authenticated',oid,'select') and has_table_privilege('service_role',oid,'select')
 and not has_table_privilege('sql_reader',oid,'select') and not has_table_privilege('job_writer',oid,'select')) then 'PASS ' else 'FAIL ' end || 'API views retain invoker security and existing reader grants'
from pg_class where oid in ('api.company_valuation'::regclass,'api.valuation_scenarios'::regclass);
select case when count(*)=5 and bool_and(not prosecdef and provolatile='i' and not has_function_privilege('sql_reader',oid,'execute')
 and not has_function_privilege('job_writer',oid,'execute') and has_function_privilege('anon',oid,'execute'))
 then 'PASS ' else 'FAIL ' end || 'invoker validators preserve sql_reader and job_writer restrictions'
from pg_proc where pronamespace='equity'::regnamespace and proname in ('dcf_decimal','dcf_observed_value','dcf_grid_evidence','dcf_close','dcf_evidence');
select case when count(*)=1 and bool_and(prosecdef and provolatile='i' and pg_get_userbyid(proowner)='semantic_owner'
  and has_function_privilege('sql_reader',oid,'execute') and not has_schema_privilege('sql_reader','equity','usage')
  and not has_function_privilege('job_writer',oid,'execute')) then 'PASS ' else 'FAIL ' end || 'pure debt-proof wrapper has narrow semantic-owner access'
from pg_proc where pronamespace='equity'::regnamespace and proname='dcf_debt_free';
select case when not has_schema_privilege('semantic_owner','equity','create') then 'PASS ' else 'FAIL ' end || 'the hand-over leaves semantic_owner no CREATE on schema equity';
-- The same dependent model results are available through priced-in tables and stored screener snapshots.
update core.field_policy set status='labelled',label='model-implied' where field_key='equity.implied_growth';
insert into equity.valuation_run(entity_id,kind,as_of,status,result,delivered,inputs,model_version)
select r.entity_id,'reverse_dcf',r.as_of,'solved',0.13,0.10,
  jsonb_set(r.inputs,'{company,debt}','{"unit":"money","value":"10","source":"Synthetic debt","as_of":"2026-12-17"}'), 'dcf-1'
from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-in' and r.kind='dcf_default';
insert into equity.screener_snapshot(entity_id,snapshot_date,price_date,valuation_family,implied_growth,delivered_growth,implied_roe,delivered_roe,pe_ttm,notes)
select id,'2026-12-19','2026-12-18',case when slug='fq01-test-lender' then 'lender' else 'operating' end,
  case when slug='fq01-test-in' then 0.13 end,case when slug='fq01-test-in' then 0.10 end,
  case when slug='fq01-test-lender' then 0.15 end,case when slug='fq01-test-lender' then 0.10 end,12,
  '{"implied_growth":{"value":"0.13"},"implied_roe":{"value":"0.15"}}'
from core.entity where slug in ('fq01-test-in','fq01-test-lender');
update core.field_policy set status='hidden' where field_key='equity.cost_of_debt';
set local role anon;
select case when (select count(*) from api.priced_in_operating where slug='fq01-test-in' and state='held' and implied is null and gap_rank is null)=1
 and (select count(*) from api.screener where slug='fq01-test-in' and implied_growth is null and growth_gap is null and not notes ? 'implied_growth' and pe_ttm=12 and delivered_growth=0.10)=1
 and (select count(*) from api.priced_in_lenders where slug='fq01-test-lender' and state='value' and implied=0.15)=1
 then 'PASS ' else 'FAIL ' end || 'dependent priced-in and screener growth held while independent lender and financial fields remain';
reset role;
set local role sql_reader;
select case when (select count(*) from semantic.company_valuations where company='FQ01 synthetic IN' and implied_growth is null and growth_gap is null and pe_ttm=12)=1
 and (select count(*) from semantic.company_valuations where company='FQ01 synthetic Lender' and implied_roe=0.15)=1
 then 'PASS ' else 'FAIL ' end || 'command-bar valuations apply the same debt-dependent policy';
reset role;
update equity.valuation_run set inputs=inputs || jsonb_build_object(
  'company',jsonb_set(inputs->'company','{debt,value}','".0"'),
  'drivers',inputs->'drivers' || '{"debt":"0.","wacc":"0.1238"}'::jsonb,
  'capital','{"cost_of_equity":"0.1238","wacc":"0.1238","weight_equity":"1","weight_debt":"0E-2","cost_of_debt":null,"cost_of_debt_raw":null,"cost_of_debt_bounded":null}'::jsonb)
where entity_id=(select id from core.entity where slug='fq01-test-in') and kind='reverse_dcf';
set local role anon;
select case when (select count(*) from api.priced_in_operating where slug='fq01-test-in' and state='value' and implied=0.13)=1
 and (select count(*) from api.screener where slug='fq01-test-in' and implied_growth=0.13 and growth_gap=0.03)=1
 then 'PASS ' else 'FAIL ' end || 'confirmed debt-free reverse run restores its matching screener and priced-in fields';
reset role;
set local role sql_reader;
select case when (select count(*) from semantic.company_valuations where company='FQ01 synthetic IN' and implied_growth=0.13 and growth_gap=0.03)=1 then 'PASS ' else 'FAIL ' end || 'semantic debt-free proof accepts the same finite decimal representations';
reset role;
update core.field_policy set status='hidden' where field_key='equity.beta';
set local role authenticated;
select case when (select count(*) from api.priced_in_operating where slug='fq01-test-in' and state='held' and implied is null)=1
 and (select count(*) from api.priced_in_lenders where slug='fq01-test-lender' and state='held' and implied is null)=1
 and (select count(*) from api.screener where slug in ('fq01-test-in','fq01-test-lender') and implied_growth is null and implied_roe is null and growth_gap is null and roe_gap is null and not notes ? 'implied_growth' and not notes ? 'implied_roe')=2
 then 'PASS ' else 'FAIL ' end || 'beta gate prevents reconstruction through other public model outputs';
reset role;
update core.field_policy set status='labelled' where field_key in ('equity.beta','equity.cost_of_debt');
-- Own-market suppression: India uses NSE filings and its price exchange; US uses SEC and Yahoo; both use Damodaran.
insert into core.entity(kind,slug,name,market,currency,is_published) values ('company','fq01-bse','FQ01 BSE-priced','IN','INR',true);
insert into equity.company(entity_id,valuation_family,price_exchange) select id,'operating','BSE' from core.entity where slug='fq01-bse';
insert into equity.valuation_run(entity_id,kind,as_of,status,result,inputs,model_version)
select e.id,'dcf_default',r.as_of,'solved',r.result,jsonb_set(r.inputs,'{company,key}',to_jsonb(e.slug)),r.model_version
from core.entity e cross join equity.valuation_run r join core.entity source on source.id=r.entity_id
where e.slug='fq01-bse' and source.slug='fq01-test-in' and r.kind='dcf_default';
insert into equity.valuation_scenario(run_id,growth,ebit_margin,wacc,value_per_share)
select r.id,0.10,0.20,0.09,33.72 from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-bse';
update core.source set is_suppressed=true where key='sec';
set local role anon;
select case when (select count(*) from api.company_valuation where slug='fq01-test-us')=0
 and (select count(*) from api.valuation_scenarios where slug='fq01-test-us')=0
 and (select count(*) from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-us')=0
 and (select count(*) from api.valuation_scenarios where slug in ('fq01-test-in','fq01-bse'))=2
 then 'PASS ' else 'FAIL ' end || 'SEC suppression hides US valuations including base RLS and retains India';
reset role;
set local role service_role;
select case when (select count(*) from api.valuation_scenarios where slug='fq01-test-us')=0
 and (select count(*) from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug='fq01-test-us')=1
 then 'PASS ' else 'FAIL ' end || 'privileged raw access remains but service API respects source suppression';
reset role;
update core.source set is_suppressed=false where key='sec';
update core.source set is_suppressed=true where key='yfinance';
set local role authenticated;
select case when (select count(*) from api.company_valuation where slug='fq01-test-us')=0 and (select count(*) from api.valuation_scenarios where slug='fq01-test-us')=0
 and (select count(*) from api.valuation_scenarios where slug='fq01-test-in')=1
 then 'PASS ' else 'FAIL ' end || 'Yahoo suppression hides US valuations for authenticated readers and retains India';
reset role;
update core.source set is_suppressed=false where key='yfinance';
update core.source set is_suppressed=true where key='nse';
set local role anon;
select case when (select count(*) from api.valuation_scenarios where slug in ('fq01-test-in','fq01-bse'))=0
 and (select count(*) from api.company_valuation where slug='fq01-test-us')=1
 and (select count(*) from api.valuation_scenarios where slug='fq01-test-us')=2
 then 'PASS ' else 'FAIL ' end || 'NSE suppression hides both Indian valuation paths and retains unrelated US';
reset role;
update core.source set is_suppressed=false where key='nse';
update core.source set is_suppressed=true where key='bse';
set local role authenticated;
select case when (select count(*) from api.valuation_scenarios where slug='fq01-bse')=0
 and (select count(*) from api.valuation_scenarios where slug='fq01-test-in')=1
 and (select count(*) from api.valuation_scenarios where slug='fq01-test-us')=2
 then 'PASS ' else 'FAIL ' end || 'BSE suppression hides the BSE-priced valuation and retains unrelated NSE and US';
reset role;
update core.source set is_suppressed=false where key='bse';
-- FQ-01 P1 (25 Dec): every valuation model takes its risk-free rate (and the debt-cost floor) from FRED: the US
-- 10-year Treasury, and India's 10-year less Damodaran's spread. Suppressing FRED alone withholds every model output
-- in both markets, the lender's included, for every reader, and keeps the rest of the screener row.
select count(*) as fred_screener_rows from api.screener where slug in ('fq01-test-in','fq01-test-lender') and price is not distinct from price \gset
update core.source set is_suppressed=true where key='fred';
set local role anon;
select case when (select count(*) from api.company_valuation where slug like 'fq01-%')=0
 and (select count(*) from api.valuation_scenarios where slug like 'fq01-%')=0
 and (select count(*) from equity.valuation_run r join core.entity e on e.id=r.entity_id where e.slug like 'fq01-%')=0
 and (select count(*) from api.priced_in_operating where slug like 'fq01-%' and implied is not null)=0
 and (select count(*) from api.priced_in_lenders where slug like 'fq01-%' and implied is not null)=0
 then 'PASS ' else 'FAIL ' end || 'FRED suppression hides every valuation model output and its base rows for anon';
select case when (select count(*) from api.screener where slug in ('fq01-test-in','fq01-test-lender'))=:fred_screener_rows
 and :fred_screener_rows = 2
 and (select count(*) from api.screener where slug in ('fq01-test-in','fq01-test-lender')
      and implied_growth is null and growth_gap is null and implied_roe is null and roe_gap is null
      and not coalesce(notes ? 'implied_growth' or notes ? 'implied_roe', false))=2
 then 'PASS ' else 'FAIL ' end || 'FRED suppression withholds screener model columns and keeps the rest of each row';
reset role;
set local role authenticated;
select case when (select count(*) from api.company_valuation where slug like 'fq01-%')=0
 and (select count(*) from api.valuation_scenarios where slug like 'fq01-%')=0
 and (select count(*) from api.screener where slug='fq01-test-in' and implied_growth is null)=1
 then 'PASS ' else 'FAIL ' end || 'FRED suppression hides valuation outputs for authenticated readers';
reset role;
set local role service_role;
select case when (select count(*) from api.company_valuation where slug like 'fq01-%')=0
 and (select count(*) from api.valuation_scenarios where slug like 'fq01-%')=0
 then 'PASS ' else 'FAIL ' end || 'FRED suppression is respected by the service API';
reset role;
set local role sql_reader;
select case when (select count(*) from semantic.company_valuations where company='FQ01 synthetic IN')=1
 and (select count(*) from semantic.company_valuations where company in ('FQ01 synthetic IN','FQ01 synthetic Lender')
      and (implied_growth is not null or growth_gap is not null or implied_roe is not null or roe_gap is not null))=0
 then 'PASS ' else 'FAIL ' end || 'FRED suppression withholds the semantic model columns and keeps the row';
reset role;
update core.source set is_suppressed=false where key='fred';
set local role anon;
select case when (select count(*) from api.screener where slug='fq01-test-in' and implied_growth=0.13)=1
 and (select count(*) from api.company_valuation where slug='fq01-test-lender' and state='value')=1
 then 'PASS ' else 'FAIL ' end || 'lifting FRED suppression restores the same outputs (control)';
reset role;
update core.source set is_suppressed = true where key = 'damodaran';
set local role anon;
select case when (select count(*) from api.company_valuation where slug like 'fq01-test-%') = 0
 and (select count(*) from api.valuation_scenarios where slug like 'fq01-test-%') = 0
 then 'PASS ' else 'FAIL ' end || 'existing source suppression still prevents publication';
reset role;
rollback;
