-- 0058 (provisional local number; confirm tracker #30 before release): FQ-01 publication and provenance.
-- Anand approved a view-only migration and SQL tests on 20 Dec 2026. No table, policy, grant or formula changes.
-- The valuation loader updates a same-price-date row in place and replaces its grid in the same transaction.
-- A hash of its identity and PostgreSQL tuple version distinguishes snapshots, including in-place revisions,
-- without returning a raw run id or hashing private financial inputs. It is a comparison token, not a durable ID.
-- The grid gets terminal growth from ITS parent run's stored risk-free input (dcf-1 uses exactly that rate,
-- even when default_run has no historical CAGR). No lookup of the current market rate or a separate run.

create or replace view api.company_valuation with (security_invoker = true) as
with g as (
  select coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.cost_of_debt'), false) as cod,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.beta'), false) as beta,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.implied_growth'), false) as ig,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.implied_roe'), false) as iroe,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.dcf_scenario'), false) as dcf,
         max(label) filter (where field_key = 'equity.implied_growth' and status in ('shown','labelled')) as ig_label,
         max(label) filter (where field_key = 'equity.implied_roe' and status in ('shown','labelled')) as iroe_label,
         max(label) filter (where field_key = 'equity.dcf_scenario' and status in ('shown','labelled')) as dcf_label
  from core.field_policy where field_key like 'equity.%'
),
r as (select distinct on (v.entity_id, v.kind) v.*, v.xmin::text || ':' || v.ctid::text as tuple_version
      from equity.valuation_run v order by v.entity_id, v.kind, v.as_of desc, v.id desc)
select e.slug, e.name, e.market, e.currency, c.valuation_family, r.kind, r.as_of,
       case when not k.shown then null when not k.eligible then 'not_applicable' else r.status end as status,
       case when not k.shown then 'held' when not k.eligible then 'not_applicable'
            when r.status = 'solved' then 'value' when r.status = 'not_applicable' then 'not_applicable' else 'held' end as state,
       case when not k.shown then 'Held back until its checks pass.'
            when not k.eligible then case when r.kind = 'reverse_dcf' and r.status = 'not_applicable'
                         and r.inputs #>> '{company,family}' = c.valuation_family then regexp_replace(r.reason, '^N/A: ', '')
                 when r.kind = 'implied_roe' then 'Implied return on equity is not applicable to this valuation family.'
                 else 'Operating DCF is not applicable to this valuation family.' end
            else regexp_replace(r.reason, '^N/A: ', '') end as reason,
       case when k.shown and k.eligible then r.price end as price,
       case when k.shown and k.eligible then r.result end as result,
       case when k.shown and k.eligible then k.label end as result_label,
       case when k.shown and k.eligible then r.delivered end as delivered,
       case when k.shown and k.eligible then r.delivered_reason end as delivered_reason,
       case when k.shown and k.eligible then sanitized.inputs end as inputs,
       case when k.shown and k.eligible then r.model_version end as model_version,
       case when e.market = 'US' then 'sec' else 'nse' end as source_key,
       case when k.shown and k.eligible and r.kind = 'dcf_default'
            then encode(sha256(convert_to(r.id::text || ':' || r.tuple_version, 'UTF8')), 'hex') end as revision_key
from r
join core.entity e on e.id = r.entity_id
join equity.company c on c.entity_id = r.entity_id
cross join g
cross join lateral (select case r.kind when 'reverse_dcf' then g.ig when 'implied_roe' then g.iroe else g.dcf end as shown,
                           case r.kind when 'reverse_dcf' then g.ig_label when 'implied_roe' then g.iroe_label else g.dcf_label end as label,
                           case r.kind when 'implied_roe' then c.valuation_family = 'lender' else c.valuation_family = 'operating' end as eligible) k
-- The old view removed only flat keys. Remove entire stored beta objects (including provenance/detail),
-- and the bounded, raw and label/bound debt costs. Ke directly encodes beta and is also withheld with it.
-- Restrict the permitted input shapes when either independent gate is closed: new/unknown sections and
-- fields in the sensitive containers must not accidentally become a publication path. Retain other known
-- engine inputs and the legacy flat test shape. A malformed nested container is omitted, not passed through.
cross join lateral (
  select case when jsonb_typeof(r.inputs) <> 'object' then null
              when g.beta and g.cod then r.inputs
              else coalesce((select jsonb_object_agg(j.key, case
                    when j.key in ('company','lender','capital','model') then
                      (select coalesce(jsonb_object_agg(n.key, n.value), '{}'::jsonb)
                       from jsonb_each(case when jsonb_typeof(j.value) = 'object' then j.value else '{}'::jsonb end) n
                       where case j.key
                         when 'company' then n.key in ('key','market','currency','family','revenue_ttm','ebit_ttm','revenue_3fy','ebit_3fy','tax_3fy','pbt_3fy','opening_capital_3fy','revenue_cagr_3y','finance_cost_fy','debt_opening_fy','debt_closing_fy','debt','cash_and_investments','nci','shares','market_cap','held') or (g.beta and n.key = 'beta')
                         when 'lender' then n.key in ('key','market','currency','family','pb','delivered_roe','price') or (g.beta and n.key = 'beta')
                         when 'capital' then n.key in ('weight_equity','weight_debt','wacc') or (g.beta and n.key = 'cost_of_equity') or (g.cod and n.key in ('cost_of_debt','cost_of_debt_raw','cost_of_debt_label','cost_of_debt_bounded'))
                         when 'model' then n.key in ('terminal_growth','pb','implied_roe','formula') or (g.beta and n.key = 'cost_of_equity')
                       end)
                    else j.value end)
                  from jsonb_each(r.inputs) j
                  where j.key in ('company','lender','capital','model','market','settings','price','delivered','delivered_years','drivers','notes','growth','projection','reverse','outcome','gap','wacc')
                     or (g.beta and j.key in ('beta','cost_of_equity'))
                     or (g.cod and j.key in ('cost_of_debt','cost_of_debt_raw','cost_of_debt_label','cost_of_debt_bounded'))), '{}'::jsonb)
         end as inputs
) sanitized;

create or replace view api.valuation_scenarios with (security_invoker = true) as
with g as (
  select coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.dcf_scenario'), false) as dcf,
         max(label) filter (where field_key = 'equity.dcf_scenario' and status in ('shown','labelled')) as dcf_label,
         not exists (select 1 from core.source s where s.key = 'damodaran' and s.is_suppressed) as dam
  from core.field_policy where field_key like 'equity.%'
),
r as (select distinct on (v.entity_id) v.*, v.xmin::text || ':' || v.ctid::text as tuple_version
      from equity.valuation_run v where v.kind = 'dcf_default' order by v.entity_id, v.as_of desc, v.id desc)
select e.slug, e.name, e.market, e.currency, r.as_of,
       case when g.dcf and g.dam and k.eligible then sc.growth end as growth,
       case when g.dcf and g.dam and k.eligible then sc.ebit_margin end as ebit_margin,
       case when g.dcf and g.dam and k.eligible then sc.wacc end as wacc,
       case when g.dcf and g.dam and k.eligible then sc.value_per_share end as value_per_share,
       case when not (g.dcf and g.dam) then 'held' when not k.eligible or sc.value_per_share is null then 'not_applicable' else 'value' end as state,
       case when not (g.dcf and g.dam) then 'Held back until its checks pass.'
            when not k.eligible then 'Operating DCF is not applicable to this valuation family.'
            when sc.value_per_share is null then 'No value exists at these assumptions.' end as reason,
       g.dcf_label as label,
       case when g.dcf and g.dam and k.eligible
            then encode(sha256(convert_to(r.id::text || ':' || r.tuple_version, 'UTF8')), 'hex') end as revision_key,
       case when g.dcf and g.dam and k.eligible and r.model_version = 'dcf-1'
                 and jsonb_typeof(r.inputs #> '{market,risk_free}') = 'object'
                 and r.inputs #>> '{market,risk_free,unit}' = 'fraction'
                 and r.inputs #>> '{market,risk_free,held}' is null
                 and r.inputs #>> '{market,risk_free,value}' is not null
                 and (r.inputs #>> '{drivers,terminal_growth}' is null
                      or r.inputs #>> '{drivers,terminal_growth}' = r.inputs #>> '{market,risk_free,value}')
            then jsonb_build_object('value', r.inputs #> '{market,risk_free,value}',
                                    'unit', 'fraction', 'as_of', r.inputs #> '{market,risk_free,as_of}',
                                    'source', r.inputs #> '{market,risk_free,source}') end as terminal_growth_assumption
from r
join equity.valuation_scenario sc on sc.run_id = r.id
join core.entity e on e.id = r.entity_id
join equity.company c on c.entity_id = r.entity_id
cross join g
cross join lateral (select c.valuation_family = 'operating' as eligible) k;

comment on column api.company_valuation.revision_key is 'Opaque snapshot comparison token for a published, eligible default DCF row; changes on an in-place revision. Not a durable identifier.';
comment on column api.valuation_scenarios.revision_key is 'Same snapshot comparison token as the grid parent default DCF row; null while held or ineligible.';
comment on column api.valuation_scenarios.terminal_growth_assumption is 'The grid parent dcf-1 run''s stored risk-free input (terminal growth), with its own value, unit, observation date and source; null when unavailable or held.';
