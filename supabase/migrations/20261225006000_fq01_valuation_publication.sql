-- 0060 (claimed on tracker #30, 25 Dec 2026; renumbered from FQ-01's draft 0058, which is #620's): FQ-01 publication and provenance.
-- Initial view-only FQ-01 migration; remediation expands publication gates and source RLS with Anand's approval.
-- The valuation loader updates a same-price-date row in place and replaces its grid in the same transaction.
-- A hash of the parent and ordered grid PostgreSQL tuple versions distinguishes snapshots, including grid-only revisions,
-- without returning a raw run id or hashing private financial inputs. It is a comparison token, not a durable ID.
-- The grid gets terminal growth from ITS parent run's stored risk-free input (dcf-1 uses exactly that rate,
-- even when default_run has no historical CAGR). No lookup of the current market rate or a separate run.

-- The Indian filings task reads NSE; a BSE-priced company also depends on BSE. US inputs use SEC and Yahoo.
-- Damodaran and FRED are required by both valuation markets: every model's risk-free rate (and the debt-cost floor)
-- is FRED's 10-year yield (the US Treasury; India's OECD series less Damodaran's spread). Scenario visibility inherits
-- its parent's policy. Beta alone depends on Damodaran only, so the screener's beta keeps its own gate.
alter policy read_published on equity.valuation_run using (
  exists (select 1 from core.entity e join equity.company c on c.entity_id = e.id
          where e.id = valuation_run.entity_id and not exists (select 1 from core.source s where s.is_suppressed and (
    s.key in ('damodaran','fred') or (e.market = 'US' and s.key in ('sec','yfinance'))
    or (e.market = 'IN' and (s.key = 'nse' or (c.price_exchange = 'BSE' and s.key = 'bse')))))));
-- Keep other screener figures available when only Damodaran is suppressed; the model columns have their own gate.
alter policy read_published on equity.screener_snapshot using (
  exists (select 1 from core.entity e join equity.company c on c.entity_id = e.id
          where e.id = screener_snapshot.entity_id and not exists (select 1 from core.source s where s.is_suppressed and (
    (e.market = 'US' and s.key in ('sec','yfinance'))
    or (e.market = 'IN' and (s.key = 'nse' or (c.price_exchange = 'BSE' and s.key = 'bse')))))));

-- Pure input validators. Accept only finite decimal text with a bounded representation before any cast.
-- They read no tables, run as the caller, and have no access beyond the supplied JSON.
create or replace function equity.dcf_decimal(raw text) returns numeric
language sql immutable returns null on null input set search_path = pg_catalog as $$
  select case when length(raw) <= 128 and raw ~ '^[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]{1,2})?$'
              then raw::numeric end
$$;

create or replace function equity.dcf_observed_value(input jsonb, expected_unit text) returns numeric
language sql immutable returns null on null input set search_path = pg_catalog as $$
  select case when jsonb_typeof(input) = 'object' and input->>'unit' = expected_unit
        and input->>'held' is null and jsonb_typeof(input->'source') = 'string' and trim(input->>'source') <> ''
        and case when input->>'as_of' ~ '^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'
                      and left(input->>'as_of',4) <> '0000'
                 then substring(input->>'as_of',9,2)::int <= extract(day from
                      make_date(left(input->>'as_of',4)::int, substring(input->>'as_of',6,2)::int,1) + interval '1 month - 1 day')
                 else false end
        then equity.dcf_decimal(input->>'value') end
$$;

-- A standalone grid needs every fixed operating input used by prepare(), except historical CAGR.
-- Debt-cost operands are required only when the company's debt is positive.
create or replace function equity.dcf_grid_evidence(inputs jsonb, market text, currency text) returns boolean
language sql immutable set search_path = pg_catalog as $$
  select coalesce(inputs #>> '{company,market}' = market and inputs #>> '{company,currency}' = currency
    and inputs #>> '{company,family}' = 'operating'
    and inputs #>> '{market,market}' = market and inputs #>> '{market,currency}' = currency
    and coalesce(inputs #> '{company,held}', '[]'::jsonb) = '[]'::jsonb
    and (inputs->'drivers' is null or jsonb_typeof(inputs->'drivers') = 'object')
    and not exists (
      select 1 from (values
        (inputs #> '{company,revenue_ttm}','money',true), (inputs #> '{company,ebit_ttm}','money',true),
        (inputs #> '{company,revenue_3fy}','money',true), (inputs #> '{company,ebit_3fy}','money',true),
        (inputs #> '{company,tax_3fy}','money',false), (inputs #> '{company,pbt_3fy}','money',false),
        (inputs #> '{company,opening_capital_3fy}','money',true), (inputs #> '{company,cash_and_investments}','money',false),
        (inputs #> '{company,debt}','money',false), (inputs #> '{company,nci}','money',false),
        (inputs #> '{company,shares}','shares',true), (inputs #> '{company,market_cap}','money',true),
        (inputs #> '{company,beta}','beta',false), (inputs #> '{market,risk_free}','fraction',false),
        (inputs #> '{market,erp}','fraction',false), (inputs #> '{market,marginal_tax}','fraction',false)
      ) required(input,unit,positive)
      cross join lateral (select equity.dcf_observed_value(required.input, required.unit) as value) parsed
      where parsed.value is null or (required.positive and parsed.value <= 0)
    )
    and equity.dcf_observed_value(inputs #> '{company,debt}', 'money') >= 0
    and (equity.dcf_observed_value(inputs #> '{company,debt}', 'money') = 0 or (
      equity.dcf_observed_value(inputs #> '{company,finance_cost_fy}', 'money') is not null
      and equity.dcf_observed_value(inputs #> '{company,debt_opening_fy}', 'money')
        + equity.dcf_observed_value(inputs #> '{company,debt_closing_fy}', 'money') > 0
      and equity.dcf_observed_value(inputs #> '{market,gross_yield}', 'fraction') is not null))
    and (inputs #>> '{drivers,terminal_growth}' is null or equity.dcf_decimal(inputs #>> '{drivers,terminal_growth}')
      = equity.dcf_observed_value(inputs #> '{market,risk_free}', 'fraction'))
    -- Fixed driver copies must agree with their sources when present. Missing-CAGR runs may have no drivers.
    and not exists (
      select 1 from (values
        (inputs #> '{company,revenue_ttm}', 'money', inputs #>> '{drivers,revenue0}'),
        (inputs #> '{company,cash_and_investments}', 'money', inputs #>> '{drivers,cash}'),
        (inputs #> '{company,debt}', 'money', inputs #>> '{drivers,debt}'),
        (inputs #> '{company,nci}', 'money', inputs #>> '{drivers,nci}'),
        (inputs #> '{company,shares}', 'shares', inputs #>> '{drivers,shares}'),
        (inputs #> '{market,marginal_tax}', 'fraction', inputs #>> '{drivers,tax_marginal}')
      ) copied(input,unit,driver)
      where copied.driver is not null and equity.dcf_observed_value(copied.input,copied.unit) is distinct from equity.dcf_decimal(copied.driver)
    ), false)
$$;

-- The engine serializes Decimal values at 28-digit precision. Allow only arithmetic rounding,
-- including division and cancellation, when comparing derived fractions/ratios to their operands.
create or replace function equity.dcf_close(actual numeric, expected numeric) returns boolean
language sql immutable returns null on null input set search_path = pg_catalog as $$
  select abs(actual - expected) <= greatest(1e-15::numeric, abs(expected) * 1e-12::numeric)
$$;

-- FQ-01 P1 (25 Dec 2026): a published value is the model's own output, not just a finite number beside valid evidence.
-- dcf_replay is dcf-1's value per share (dcf.py per_share and project: years 1-5 at g, years 6-10 fading linearly to
-- terminal growth, effective tax moving to marginal, Damodaran's terminal value, end-of-year discounting), unrounded,
-- from drivers reconstructed out of the stored operands. Intermediates keep 40 decimal places, so it agrees with the
-- engine's 28-digit Decimal far below a cent. Null where the model has no value (WACC not above terminal growth or
-- not positive) or a driver is missing.
create or replace function equity.dcf_replay(drivers jsonb, g numeric, margin numeric, wacc numeric) returns numeric
language plpgsql immutable set search_path = pg_catalog as $$
declare
  revenue numeric := equity.dcf_decimal(drivers->>'revenue0');
  te numeric := equity.dcf_decimal(drivers->>'tax_effective');
  tm numeric := equity.dcf_decimal(drivers->>'tax_marginal');
  stc numeric := equity.dcf_decimal(drivers->>'sales_to_capital');
  gt numeric := equity.dcf_decimal(drivers->>'terminal_growth');
  cash numeric := equity.dcf_decimal(drivers->>'cash');
  debt numeric := equity.dcf_decimal(drivers->>'debt');
  nci numeric := equity.dcf_decimal(drivers->>'nci');
  shares numeric := equity.dcf_decimal(drivers->>'shares');
  total numeric := 0; df numeric := 1; gr numeric; tax numeric; next_revenue numeric; fcff numeric; nopat11 numeric;
begin
  if jsonb_typeof(drivers) is distinct from 'object' or g is null or margin is null or wacc is null
      or revenue is null or te is null or tm is null or stc is null or gt is null or cash is null or debt is null
      or nci is null or shares is null or stc = 0 or shares = 0 or wacc <= gt or wacc <= 0 then return null; end if;
  for t in 1..10 loop
    gr := case when t <= 5 then g else round(g + (gt - g) * (t - 5) / 5.0, 40) end;
    tax := case when t <= 5 then te else round(te + (tm - te) * (t - 5) / 5.0, 40) end;
    next_revenue := round(revenue * (1 + gr), 40);
    fcff := round(next_revenue * margin * (1 - tax) - round((next_revenue - revenue) / stc, 40), 40);
    df := round(df / (1 + wacc), 40);
    total := round(total + fcff * df, 40);
    revenue := next_revenue;
  end loop;
  nopat11 := round(revenue * (1 + gt) * margin * (1 - tm), 40);
  total := round(total + round(nopat11 * (1 - round(gt / wacc, 40)) / (wacc - gt), 40) * df, 40);
  return round((total + cash - debt - nci) / shares, 40);
end
$$;

-- A stored value matches its replay when it is that replay rounded half-up to cents (dcf.py cents). Within 1e-9 of a
-- half-cent the two neighbouring cents are both accepted, since the engine's Decimal and this numeric replay may round
-- that boundary differently; any other stored value, and a value with more than two decimals, does not match. The 1e-9 is
-- fixed, whatever the size of the value: both sides carry at least 28 digits, so they agree far more closely than that.
create or replace function equity.dcf_cents_match(stored numeric, replay numeric) returns boolean
language sql immutable set search_path = pg_catalog as $$
  select coalesce(stored::text not in ('NaN','Infinity','-Infinity') and replay::text not in ('NaN','Infinity','-Infinity')
    and stored = round(stored, 2)
    and (stored = round(replay, 2) or abs(stored - replay) <= 0.005 + 1e-9), false)
$$;

-- Reconstruct only the assumptions (never the published valuation) from the stored operands and settings.
-- Missing-CAGR parents can omit both derived sections; solved runs must supply and substantiate both.
create or replace function equity.dcf_evidence(inputs jsonb, market text, currency text, slug text,
    require_derived boolean) returns jsonb
language plpgsql immutable set search_path = pg_catalog as $$
declare
  c jsonb := inputs->'company';
  m jsonb := inputs->'market';
  settings jsonb := inputs->'settings';
  drivers jsonb := inputs->'drivers';
  capital jsonb := inputs->'capital';
  rf numeric; marginal numeric; debt numeric; equity_value numeric; rev numeric; margin numeric;
  pbt numeric; effective numeric; tax_cap numeric; spread numeric; ke numeric; kd numeric; kd_raw numeric;
  floor_rate numeric; average_debt numeric; bound text; we numeric; wd numeric; wacc numeric; sales_to_capital numeric;
  low numeric; high numeric; axis text; step numeric; steps numeric[]; axes jsonb := '{}'::jsonb;
  -- PostgreSQL numeric division otherwise chooses a scale that may be below Decimal precision.
  precision_factor constant numeric := 1.00000000000000000000000000000000;
  expected_drivers jsonb; expected_capital jsonb; item record;
begin
  if not equity.dcf_grid_evidence(inputs, market, currency) or jsonb_typeof(c->'key') is distinct from 'string' or c->>'key' is distinct from slug
      or jsonb_typeof(settings) is distinct from 'object' then return null; end if;
  rf := equity.dcf_observed_value(m->'risk_free','fraction');
  marginal := equity.dcf_observed_value(m->'marginal_tax','fraction');
  debt := equity.dcf_observed_value(c->'debt','money');
  equity_value := equity.dcf_observed_value(c->'market_cap','money');
  rev := equity.dcf_observed_value(c->'revenue_3fy','money');
  margin := (equity.dcf_observed_value(c->'ebit_3fy','money') * precision_factor) / rev;
  sales_to_capital := (rev * precision_factor) / equity.dcf_observed_value(c->'opening_capital_3fy','money');
  pbt := equity.dcf_observed_value(c->'pbt_3fy','money');
  tax_cap := equity.dcf_decimal(settings->>'max_effective_tax');
  spread := equity.dcf_decimal(settings->>'kd_spread');
  low := equity.dcf_decimal(settings #>> '{growth_clamp,0}');
  high := equity.dcf_decimal(settings #>> '{growth_clamp,1}');
  if jsonb_typeof(settings->'growth_clamp') is distinct from 'array' then return null; end if;
  if not coalesce(jsonb_array_length(settings->'growth_clamp') = 2 and low > -1 and low < high
      and rf > -1 and marginal between 0 and 1 and tax_cap > 0 and tax_cap < 1 and spread > 0, false)
      then return null; end if;
  effective := case when pbt > 0 then (equity.dcf_observed_value(c->'tax_3fy','money') * precision_factor) / pbt end;
  if effective is null or effective < 0 or effective > tax_cap then effective := marginal; end if;
  ke := rf + equity.dcf_observed_value(c->'beta','beta') * equity.dcf_observed_value(m->'erp','fraction');
  we := (equity_value * precision_factor) / (equity_value + debt);
  wd := (debt * precision_factor) / (equity_value + debt);
  wacc := ke;
  if debt > 0 then
    average_debt := (equity.dcf_observed_value(c->'debt_opening_fy','money') + equity.dcf_observed_value(c->'debt_closing_fy','money')) / 2;
    if average_debt is null or average_debt <= 0 then return null; end if;
    kd_raw := (equity.dcf_observed_value(c->'finance_cost_fy','money') * precision_factor) / average_debt;
    floor_rate := equity.dcf_observed_value(m->'gross_yield','fraction');
    kd := least(greatest(kd_raw, floor_rate), floor_rate + spread);
    bound := case when kd_raw < floor_rate then 'floor' when kd_raw > floor_rate + spread then 'cap' end;
    wacc := we * ke + wd * kd * (1 - marginal);
  end if;
  if require_derived and (wacc <= 0 or wacc <= rf) then return null; end if;
  expected_drivers := jsonb_build_object('revenue0',equity.dcf_observed_value(c->'revenue_ttm','money'),
    'margin',margin,'tax_effective',effective,'tax_marginal',marginal,'sales_to_capital',sales_to_capital,
    'wacc',wacc,'terminal_growth',rf,'cash',equity.dcf_observed_value(c->'cash_and_investments','money'),
    'debt',debt,'nci',equity.dcf_observed_value(c->'nci','money'),'shares',equity.dcf_observed_value(c->'shares','shares'));
  expected_capital := jsonb_build_object('cost_of_equity',ke,'weight_equity',we,'weight_debt',wd,'wacc',wacc,
    'cost_of_debt',kd,'cost_of_debt_raw',kd_raw);
  if require_derived or drivers is not null or capital is not null then
    if jsonb_typeof(drivers) is distinct from 'object' or jsonb_typeof(capital) is distinct from 'object'
        or not coalesce(equity.dcf_decimal(capital->>'weight_equity') > 0 and equity.dcf_decimal(capital->>'weight_equity') <= 1
          and equity.dcf_decimal(capital->>'weight_debt') between 0 and 1
          and (debt = 0 or equity.dcf_decimal(capital->>'weight_debt') > 0)
          and equity.dcf_close(equity.dcf_decimal(capital->>'weight_equity') + equity.dcf_decimal(capital->>'weight_debt'),1), false)
        or (debt = 0 and (equity.dcf_decimal(capital->>'weight_equity') is distinct from 1
          or equity.dcf_decimal(capital->>'weight_debt') is distinct from 0))
        or not coalesce(equity.dcf_decimal(drivers->>'margin') > 0 and equity.dcf_decimal(drivers->>'sales_to_capital') > 0, false)
        or capital->>'cost_of_debt_bounded' is distinct from bound then return null; end if;
    for item in select key, value from jsonb_each_text(expected_drivers) loop
      if not coalesce(equity.dcf_close(equity.dcf_decimal(drivers->>item.key), item.value::numeric), false)
          then return null; end if;
    end loop;
    for item in select key, value from jsonb_each_text(expected_capital) loop
      if item.value is null then
        if capital->>item.key is not null then return null; end if;
      elsif not coalesce(equity.dcf_close(equity.dcf_decimal(capital->>item.key), item.value::numeric), false)
          then return null;
      end if;
    end loop;
  end if;
  -- Every scenario coordinate comes from a stored setting and the reconstructed centre.
  foreach axis in array array['grid_growth','grid_margin_steps','grid_wacc_steps'] loop
    if jsonb_typeof(settings->axis) is distinct from 'array' then return null; end if;
    steps := array[]::numeric[];
    for step in select equity.dcf_decimal(value) from jsonb_array_elements_text(settings->axis) loop
      if step is null or (axis = 'grid_growth' and step <= -1) or step = any(steps) then return null; end if;
      steps := array_append(steps,step);
    end loop;
    if cardinality(steps) = 0 then return null; end if;
    axes := axes || jsonb_build_object(
      case axis when 'grid_growth' then 'growth' when 'grid_margin_steps' then 'margin' else 'wacc' end,
      (select jsonb_agg(value + case axis when 'grid_growth' then 0 when 'grid_margin_steps' then margin else wacc end order by ord)
       from unnest(steps) with ordinality x(value,ord)));
  end loop;
  return axes || jsonb_build_object('model_version','dcf-1', 'drivers', expected_drivers);
end
$$;

-- The same proof serves all public readers. sql_reader has no equity schema usage: this pure
-- wrapper runs as the existing restricted semantic owner so it can call the invoker validators.
-- It reads no tables and returns only a boolean about the supplied JSON.
create or replace function equity.dcf_debt_free(inputs jsonb, market text, currency text, slug text,
    version text, require_derived boolean) returns boolean
language sql immutable security definer set search_path = pg_catalog as $$
  select coalesce(version = 'dcf-1' and equity.dcf_observed_value(inputs #> '{company,debt}','money') = 0
    and equity.dcf_evidence(inputs,market,currency,slug,require_derived) is not null
    and (not require_derived or equity.dcf_decimal(inputs #>> '{drivers,wacc}') > greatest(0, equity.dcf_observed_value(inputs #> '{market,risk_free}','fraction'))), false)
$$;
-- ALTER ... OWNER needs the new owner to hold CREATE on the schema (postgres isn't a superuser on Supabase): granted for
-- the hand-over only, as in 0023.
grant create on schema equity to semantic_owner;
alter function equity.dcf_debt_free(jsonb,text,text,text,text,boolean) owner to semantic_owner;
revoke create on schema equity from semantic_owner;

revoke all on function equity.dcf_replay(jsonb,numeric,numeric,numeric), equity.dcf_cents_match(numeric,numeric) from public;
grant execute on function equity.dcf_replay(jsonb,numeric,numeric,numeric), equity.dcf_cents_match(numeric,numeric)
  to anon, authenticated, service_role, semantic_owner;
revoke all on function equity.dcf_decimal(text), equity.dcf_observed_value(jsonb,text),
  equity.dcf_grid_evidence(jsonb,text,text), equity.dcf_close(numeric,numeric),
  equity.dcf_evidence(jsonb,text,text,text,boolean), equity.dcf_debt_free(jsonb,text,text,text,text,boolean) from public;
grant execute on function equity.dcf_decimal(text), equity.dcf_observed_value(jsonb,text),
  equity.dcf_grid_evidence(jsonb,text,text), equity.dcf_close(numeric,numeric),
  equity.dcf_evidence(jsonb,text,text,text,boolean), equity.dcf_debt_free(jsonb,text,text,text,text,boolean)
  to anon, authenticated, service_role, semantic_owner;
grant execute on function equity.dcf_debt_free(jsonb,text,text,text,text,boolean) to sql_reader;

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
       case when not k.shown then null when not k.eligible or not k.valid then 'not_applicable' else r.status end as status,
       case when not k.shown then 'held' when not k.eligible then 'not_applicable'
            when not k.valid then 'not_applicable' when r.status = 'solved' then 'value' when r.status = 'not_applicable' then 'not_applicable' else 'held' end as state,
       case when not k.shown then 'Held back until its checks pass.'
            when not k.eligible then case when r.kind = 'reverse_dcf' and r.status = 'not_applicable'
                         and r.inputs #>> '{company,family}' = c.valuation_family then regexp_replace(r.reason, '^N/A: ', '')
                 when r.kind = 'implied_roe' then 'Implied return on equity is not applicable to this valuation family.'
                 else 'Operating DCF is not applicable to this valuation family.' end
            when not k.valid then 'Stored baseline evidence is unavailable or inconsistent.'
            else regexp_replace(r.reason, '^N/A: ', '') end as reason,
       case when k.shown and k.eligible and k.valid then r.price end as price,
       case when k.shown and k.eligible and k.valid then r.result end as result,
       case when k.shown and k.eligible and k.valid then k.label end as result_label,
       case when k.shown and k.eligible and k.valid then r.delivered end as delivered,
       case when k.shown and k.eligible and k.valid then r.delivered_reason end as delivered_reason,
       case when k.shown and k.eligible and k.valid then sanitized.inputs end as inputs,
       case when k.shown and k.eligible and k.valid then r.model_version end as model_version,
       case when e.market = 'US' then 'sec' else 'nse' end as source_key,
       case when k.shown and k.eligible and r.kind = 'dcf_default'
            then revision.key end as revision_key
from r
join core.entity e on e.id = r.entity_id
join equity.company c on c.entity_id = r.entity_id
-- Include every grid tuple, including null cells. Both endpoints compute the same token in their own MVCC snapshot.
left join lateral (
  select encode(sha256(convert_to(r.id::text || ':' || r.tuple_version || ':' ||
    coalesce(string_agg(s.xmin::text || ':' || s.ctid::text, ',' order by s.growth, s.ebit_margin, s.wacc), ''), 'UTF8')), 'hex') as key
  from equity.valuation_scenario s where s.run_id = r.id
) revision on r.kind = 'dcf_default'
cross join g
cross join lateral (select equity.dcf_observed_value(r.inputs #> '{market,risk_free}', 'fraction') as rate) parsed
cross join lateral (select equity.dcf_evidence(r.inputs,e.market,e.currency,e.slug,r.status = 'solved') as data offset 0) parameters
cross join lateral (select r.model_version = 'dcf-1' and parameters.data is not null as valid) evidence
-- The solved baseline is the replay of dcf-1 at the growth used, from the reconstructed drivers, rounded to cents, and
-- its stored projection rounds to the same cents (FQ-01 P1, 25 Dec 2026). Replayed only for a solved default run.
cross join lateral (select case when r.kind = 'dcf_default' and r.status = 'solved' and evidence.valid
    then equity.dcf_replay(parameters.data->'drivers', equity.dcf_decimal(r.inputs #>> '{growth,used}'),
      equity.dcf_decimal(parameters.data #>> '{drivers,margin}'), equity.dcf_decimal(parameters.data #>> '{drivers,wacc}')) end as value) replay
cross join lateral (
  select coalesce(evidence.valid and r.result::text not in ('NaN','Infinity','-Infinity')
    and equity.dcf_cents_match(r.result, replay.value)
    and equity.dcf_decimal(r.inputs #>> '{projection,per_share}') is not null
    and r.result = round(equity.dcf_decimal(r.inputs #>> '{projection,per_share}'), 2)
    and equity.dcf_close(equity.dcf_decimal(r.inputs #>> '{projection,per_share}'), replay.value)
    and equity.dcf_decimal(r.inputs #>> '{drivers,terminal_growth}') = parsed.rate
    and equity.dcf_observed_value(r.inputs #> '{company,revenue_cagr_3y}','fraction') is not null
    and equity.dcf_decimal(r.inputs #>> '{growth,revenue_cagr_3y}') = equity.dcf_observed_value(r.inputs #> '{company,revenue_cagr_3y}','fraction')
    and equity.dcf_decimal(r.inputs #>> '{settings,growth_clamp,0}') < equity.dcf_decimal(r.inputs #>> '{settings,growth_clamp,1}')
    and equity.dcf_decimal(r.inputs #>> '{growth,used}') = least(greatest(equity.dcf_decimal(r.inputs #>> '{growth,revenue_cagr_3y}'),
             equity.dcf_decimal(r.inputs #>> '{settings,growth_clamp,0}')),equity.dcf_decimal(r.inputs #>> '{settings,growth_clamp,1}'))
    and (r.inputs #> '{growth,clamped}') = to_jsonb(equity.dcf_decimal(r.inputs #>> '{growth,used}') <> equity.dcf_decimal(r.inputs #>> '{growth,revenue_cagr_3y}'))
    and not exists (
      select 1 from (values
        (r.inputs #>> '{growth,used}', false), (r.inputs #>> '{drivers,margin}', true),
        (r.inputs #>> '{drivers,wacc}', true), (r.inputs #>> '{drivers,tax_effective}', false),
        (r.inputs #>> '{drivers,tax_marginal}', false), (r.inputs #>> '{drivers,sales_to_capital}', true),
        (r.inputs #>> '{drivers,revenue0}', true), (r.inputs #>> '{drivers,cash}', false),
        (r.inputs #>> '{drivers,debt}', false), (r.inputs #>> '{drivers,nci}', false), (r.inputs #>> '{drivers,shares}', true)
      ) required(value,positive)
      cross join lateral (select equity.dcf_decimal(required.value) as value) parsed_driver
      where parsed_driver.value is null or (required.positive and parsed_driver.value <= 0)
    )
    and equity.dcf_decimal(r.inputs #>> '{drivers,wacc}') > parsed.rate
    and equity.dcf_decimal(r.inputs #>> '{drivers,wacc}') = equity.dcf_decimal(r.inputs #>> '{capital,wacc}'), false) as valid
) baseline
cross join lateral (select equity.dcf_debt_free(r.inputs,e.market,e.currency,e.slug,r.model_version,r.status = 'solved') as debt_free) dependency
cross join lateral (select (case r.kind when 'reverse_dcf' then g.ig when 'implied_roe' then g.iroe else g.dcf end)
                           and (case r.kind when 'implied_roe' then c.valuation_family <> 'lender' or g.beta
                                 else c.valuation_family <> 'operating' or (g.beta and (g.cod or dependency.debt_free)) end) as shown,
                           case r.kind when 'reverse_dcf' then g.ig_label when 'implied_roe' then g.iroe_label else g.dcf_label end as label,
                           case r.kind when 'implied_roe' then c.valuation_family = 'lender' else c.valuation_family = 'operating' end as eligible,
                           (r.kind <> 'dcf_default' or r.status <> 'solved' or baseline.valid) as valid) k
-- The old view removed only flat keys. Remove entire stored beta objects (including provenance/detail),
-- and the bounded, raw and label/bound debt costs. Ke directly encodes beta and is also withheld with it.
-- Restrict the permitted input shapes when either independent gate is closed: new/unknown sections and
-- fields in the sensitive containers must not accidentally become a publication path. Retain other known
-- engine inputs and the legacy flat test shape. A malformed nested container is omitted, not passed through.
cross join lateral (
  select case when jsonb_typeof(r.inputs) <> 'object' then null
              when g.beta and g.cod then case when r.kind = 'reverse_dcf' and not evidence.valid
                -- A reverse result with both dependency gates open retains its existing publication policy.
                -- Omit the paired derived weights if their evidence cannot substantiate them.
                then case when jsonb_typeof(r.inputs->'capital')='object'
                     then r.inputs #- '{capital,weight_equity}' #- '{capital,weight_debt}' else r.inputs - 'capital' end
                else r.inputs end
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
) sanitized
where not exists (select 1 from core.source s where s.is_suppressed and (
    s.key in ('damodaran','fred') or (e.market = 'US' and s.key in ('sec','yfinance'))
    or (e.market = 'IN' and (s.key = 'nse' or (c.price_exchange = 'BSE' and s.key = 'bse')))));

create or replace view api.valuation_scenarios with (security_invoker = true) as
with g as (
  select coalesce(bool_or(status in ('shown','labelled')) filter (where field_key='equity.beta'),false) as beta,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key='equity.cost_of_debt'),false) as cod,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.dcf_scenario'), false) as dcf,
         max(label) filter (where field_key = 'equity.dcf_scenario' and status in ('shown','labelled')) as dcf_label,
         not exists (select 1 from core.source s where s.key = 'damodaran' and s.is_suppressed) as dam
  from core.field_policy where field_key like 'equity.%'
),
r as (select distinct on (v.entity_id) v.*, v.xmin::text || ':' || v.ctid::text as tuple_version
      from equity.valuation_run v where v.kind = 'dcf_default' order by v.entity_id, v.as_of desc, v.id desc)
select e.slug, e.name, e.market, e.currency, r.as_of,
       case when g.dcf and g.dam and dependency.shown and k.eligible and k.valid_axes then sc.growth end as growth,
       case when g.dcf and g.dam and dependency.shown and k.eligible and k.valid_axes then sc.ebit_margin end as ebit_margin,
       case when g.dcf and g.dam and dependency.shown and k.eligible and k.valid_axes then sc.wacc end as wacc,
       case when g.dcf and g.dam and dependency.shown and k.eligible and cell.valid_cell then sc.value_per_share end as value_per_share,
       case when not (g.dcf and g.dam and dependency.shown) then 'held' when not k.eligible or cell.valid_cell is not true then 'not_applicable' else 'value' end as state,
       case when not (g.dcf and g.dam and dependency.shown) then 'Held back until its checks pass.'
            when not k.eligible then 'Operating DCF is not applicable to this valuation family.'
            when not evidence.valid then 'Stored model evidence is unavailable or inconsistent.'
            when cell.valid_cell is not true then 'No value exists at these assumptions.' end as reason,
       g.dcf_label as label,
       case when g.dcf and g.dam and dependency.shown and k.eligible
            then revision.key end as revision_key,
       case when g.dcf and g.dam and dependency.shown and k.eligible and evidence.valid
            then jsonb_build_object('value', r.inputs #> '{market,risk_free,value}',
                                    'unit', 'fraction', 'as_of', r.inputs #> '{market,risk_free,as_of}',
                                    'source', r.inputs #> '{market,risk_free,source}') end as terminal_growth_assumption,
       case when g.dcf and g.dam and dependency.shown and k.eligible and evidence.valid
            then parameters.data - 'drivers' end as scenario_axes
from r
join equity.valuation_scenario sc on sc.run_id = r.id
join core.entity e on e.id = r.entity_id
join equity.company c on c.entity_id = r.entity_id
-- Include every grid tuple, including null cells. Both endpoints compute the same token in their own MVCC snapshot.
left join lateral (
  select encode(sha256(convert_to(r.id::text || ':' || r.tuple_version || ':' ||
    coalesce(string_agg(s.xmin::text || ':' || s.ctid::text, ',' order by s.growth, s.ebit_margin, s.wacc), ''), 'UTF8')), 'hex') as key
  from equity.valuation_scenario s where s.run_id = r.id
) revision on r.kind = 'dcf_default'
cross join g
cross join lateral (select equity.dcf_observed_value(r.inputs #> '{market,risk_free}', 'fraction') as rate) parsed
cross join lateral (select equity.dcf_evidence(r.inputs,e.market,e.currency,e.slug,r.status = 'solved') as data offset 0) parameters
cross join lateral (select r.model_version = 'dcf-1' and parameters.data is not null as valid) evidence
-- offset 0 keeps the three checks below as subqueries. Flattened into the select list, each would run again for every
-- column that reads it: a cell's check replays the whole model, and the zero-debt proof (read only while the debt-cost
-- gate is closed) rebuilds the evidence (FQ-01 re-review, 26 Dec 2026).
cross join lateral (select g.beta and (g.cod or equity.dcf_debt_free(r.inputs,e.market,e.currency,e.slug,r.model_version,r.status = 'solved')) as shown offset 0) dependency
cross join lateral (select c.valuation_family = 'operating' as eligible,
    evidence.valid and sc.growth::text not in ('NaN','Infinity','-Infinity')
    and sc.ebit_margin::text not in ('NaN','Infinity','-Infinity') and sc.wacc::text not in ('NaN','Infinity','-Infinity')
    and sc.growth > -1 and sc.ebit_margin > 0
    and exists (select 1 from jsonb_array_elements_text(parameters.data->'growth') x(value) where x.value::numeric = sc.growth)
    and exists (select 1 from jsonb_array_elements_text(parameters.data->'margin') x(value) where x.value::numeric > 0 and equity.dcf_close(sc.ebit_margin,x.value::numeric))
    and exists (select 1 from jsonb_array_elements_text(parameters.data->'wacc') x(value) where equity.dcf_close(sc.wacc,x.value::numeric)) as valid_axes offset 0) k
cross join lateral (select k.valid_axes and sc.wacc > parsed.rate and sc.wacc > 0
    and exists (select 1 from jsonb_array_elements_text(parameters.data->'wacc') x(value)
      where x.value::numeric > 0 and x.value::numeric > parsed.rate and equity.dcf_close(sc.wacc,x.value::numeric))
    and sc.value_per_share::text not in ('NaN','Infinity','-Infinity')
    -- The cell's value is the replay of dcf-1 at its own stored coordinates (FQ-01 P1, 25 Dec 2026).
    and equity.dcf_cents_match(sc.value_per_share, equity.dcf_replay(parameters.data->'drivers', sc.growth, sc.ebit_margin, sc.wacc)) as valid_cell offset 0) cell
where not exists (select 1 from core.source s where s.is_suppressed and (
    s.key in ('damodaran','fred') or (e.market = 'US' and s.key in ('sec','yfinance'))
    or (e.market = 'IN' and (s.key = 'nse' or (c.price_exchange = 'BSE' and s.key = 'bse')))));

comment on column api.company_valuation.revision_key is 'Opaque snapshot comparison token for a published, eligible default DCF row; changes on a parent or grid tuple revision. Not a durable identifier.';
comment on column api.valuation_scenarios.revision_key is 'Same snapshot comparison token as the grid parent default DCF row; null while held or ineligible.';
comment on column api.valuation_scenarios.scenario_axes is 'Supported parent model and scenario coordinates derived from its stored settings and fixed evidence, withheld with the grid.';
comment on column api.valuation_scenarios.terminal_growth_assumption is 'The grid parent dcf-1 run''s stored risk-free input (terminal growth), with its own value, unit, observation date and source; null when unavailable or held.';

create or replace view api.priced_in_operating with (security_invoker = true) as
with s as (
  select v.slug, v.name, e.short_name, c.nse_symbol, v.market, v.currency, c.peer_group_key,
         v.valuation_family, v.as_of, v.state, v.reason, v.result as implied, v.delivered,
         case when v.result is not null and v.delivered is not null then v.result - v.delivered end as gap,
         case when v.inputs ->> 'delivered_years' ~ '^[0-9]+$' then (v.inputs ->> 'delivered_years')::integer end as delivered_years,
         v.delivered_reason, v.result_label as label, c.ticker
  from api.company_valuation v
  join core.entity e on e.slug = v.slug
  join equity.company c on c.entity_id = e.id
  where v.kind = 'reverse_dcf' and c.valuation_family in ('operating','insurer','mixed')
)
select s.slug, s.name, s.short_name, s.nse_symbol, s.market, s.currency, s.peer_group_key, s.valuation_family, s.as_of,
       s.state, s.reason, s.implied, s.delivered, s.gap, s.delivered_years, s.delivered_reason, s.label,
       case when s.state = 'value' and s.gap is not null
            then rank() over (partition by s.market, (s.state = 'value' and s.gap is not null) order by s.gap desc)
       end as gap_rank,
       case when s.market = 'US' then 'sec' else 'nse' end as source_key,
       s.ticker
from s;


create or replace view api.priced_in_lenders with (security_invoker = true) as
with s as (
  select v.slug, v.name, e.short_name, c.nse_symbol, v.market, v.currency, c.peer_group_key,
         v.valuation_family, v.as_of, v.state, v.reason, v.result as implied, v.delivered,
         case when v.result is not null and v.delivered is not null then v.result - v.delivered end as gap,
         case when v.inputs ->> 'delivered_years' ~ '^[0-9]+$' then (v.inputs ->> 'delivered_years')::integer end as delivered_years,
         v.delivered_reason, v.result_label as label, c.ticker
  from api.company_valuation v
  join core.entity e on e.slug = v.slug
  join equity.company c on c.entity_id = e.id
  where v.kind = 'implied_roe' and c.valuation_family = 'lender'
)
select s.slug, s.name, s.short_name, s.nse_symbol, s.market, s.currency, s.peer_group_key, s.valuation_family, s.as_of,
       s.state, s.reason, s.implied, s.delivered, s.gap, s.delivered_years, s.delivered_reason, s.label,
       case when s.state = 'value' and s.gap is not null
            then rank() over (partition by s.market, (s.state = 'value' and s.gap is not null) order by s.gap desc)
       end as gap_rank,
       case when s.market = 'US' then 'sec' else 'nse' end as source_key,
       s.ticker
from s;


create or replace view api.screener with (security_invoker = true) as
with g as (   -- field policy, read once per query; a missing row is hidden (fails closed, Arch 01 §1.4)
  select coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.ebit_derived'), false) as ebit,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.roa'), false) as roa,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.nim_proxy'), false) as nim,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.peer_group'), false) as peer,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.cost_of_debt'), false) as cod,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.beta'), false) as beta,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.implied_growth'), false) as ig,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.implied_roe'), false) as iroe,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.dcf_scenario'), false) as dcf,
         max(label) filter (where field_key = 'equity.ebit_derived' and status in ('shown','labelled')) as ebit_label,
         max(label) filter (where field_key = 'equity.roa' and status in ('shown','labelled')) as roa_label,
         max(label) filter (where field_key = 'equity.nim_proxy' and status in ('shown','labelled')) as nim_label,
         max(label) filter (where field_key = 'equity.peer_group' and status in ('shown','labelled')) as peer_label,
         max(label) filter (where field_key = 'equity.cost_of_debt' and status in ('shown','labelled')) as cod_label,
         max(label) filter (where field_key = 'equity.beta' and status in ('shown','labelled')) as beta_label,
         max(label) filter (where field_key = 'equity.implied_growth' and status in ('shown','labelled')) as ig_label,
         max(label) filter (where field_key = 'equity.implied_roe' and status in ('shown','labelled')) as iroe_label,
         max(label) filter (where field_key = 'equity.dcf_scenario' and status in ('shown','labelled')) as dcf_label,
         not exists (select 1 from core.source s where s.key = 'damodaran' and s.is_suppressed) as dam
  from core.field_policy where field_key like 'equity.%'
),
latest as (select distinct on (s.entity_id) s.* from equity.screener_snapshot s
                order by s.entity_id, s.snapshot_date desc)
select e.slug, e.name, e.short_name, c.nse_symbol, e.market, e.currency, c.peer_group_key,
       case when g.peer then pg.label end as peer_group_label,
       l.snapshot_date, l.price, l.price_date, l.market_cap, l.shares, l.pe_ttm, l.pb, l.ev,
       case when g.ebit then l.ev_ebit end as ev_ebit, l.ev_sales, l.dividend_yield, l.roe,
       case when g.ebit then l.ebit_margin end as ebit_margin, l.revenue_cagr_3y, l.revenue_cagr_5y,
       l.debt_to_equity, l.promoter_pct,
       case when g.beta and g.dam then l.beta end as beta, l.return_1y, l.traded_value_median_3m,
       case when (g.ig and g.dam and g.beta and dependency.operating) then l.implied_growth end as implied_growth,
       case when g.ig then l.delivered_growth end as delivered_growth,
       case when (g.ig and g.dam and g.beta and dependency.operating) and l.implied_growth is not null and l.delivered_growth is not null
            then l.implied_growth - l.delivered_growth end as growth_gap,
       case when (g.iroe and g.dam and g.beta and dependency.sources) then l.implied_roe end as implied_roe,
       case when g.iroe then l.delivered_roe end as delivered_roe,
       case when (g.iroe and g.dam and g.beta and dependency.sources) and l.implied_roe is not null and l.delivered_roe is not null
            then l.implied_roe - l.delivered_roe end as roe_gap,
       l.valuation_family,
       case when l.notes is null then null else l.notes - array_remove(array[
         case when not g.ebit then 'ev_ebit' end, case when not g.ebit then 'ebit_margin' end,
         case when not (g.beta and g.dam) then 'beta' end,
         case when not ((g.ig and g.dam and g.beta and dependency.operating)) then 'implied_growth' end, case when not g.ig then 'delivered_growth' end,
         case when not ((g.iroe and g.dam and g.beta and dependency.sources)) then 'implied_roe' end, case when not g.iroe then 'delivered_roe' end],
         null) end as notes,
       case when e.market = 'US' and g.ebit then 'operating income as filed' else g.ebit_label end as ebit_label,
       g.beta_label as beta_label, g.ig_label as implied_growth_label,
       g.iroe_label as implied_roe_label,
       (select array_agg(i.slug order by i.slug) from equity.index_membership m
          join core.entity i on i.id = m.index_entity_id
         where m.entity_id = c.entity_id
           and m.snapshot_date = (select max(x.snapshot_date) from equity.index_membership x where x.index_entity_id = m.index_entity_id)) as index_slugs,
       case when e.market = 'US' then 'sec' else 'nse' end as source_key,
       c.ticker
from latest l
join equity.company c on c.entity_id = l.entity_id
join core.entity e on e.id = l.entity_id
cross join g
cross join lateral (select not exists (select 1 from core.source s where s.is_suppressed and (
    s.key in ('damodaran','fred') or (e.market = 'US' and s.key in ('sec','yfinance'))
    or (e.market = 'IN' and (s.key = 'nse' or (c.price_exchange = 'BSE' and s.key = 'bse'))))) as sources) source_check
cross join lateral (select source_check.sources as sources,
  source_check.sources and (g.cod or exists (
    select 1 from equity.valuation_run r
    where r.entity_id = l.entity_id and r.kind = 'reverse_dcf' and r.as_of = l.price_date
      and r.status = 'solved' and r.result = l.implied_growth and c.valuation_family = 'operating'
      and l.valuation_family = 'operating' and equity.dcf_debt_free(r.inputs,e.market,e.currency,e.slug,r.model_version,true)
      and r.id = (select v.id from equity.valuation_run v where v.entity_id=r.entity_id and v.kind=r.kind and v.as_of=r.as_of order by v.id desc limit 1)
  )) as operating) dependency
left join equity.peer_group pg on pg.key = c.peer_group_key;


-- The pure zero-debt wrapper is the only validator executable by sql_reader.
create or replace view semantic.company_valuations with (security_barrier = true) as
with g as (   -- field policy, read once per query; a missing row is hidden (fails closed, Arch 01 §1.4)
  select coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.ebit_derived'), false) as ebit,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.roa'), false) as roa,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.nim_proxy'), false) as nim,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.peer_group'), false) as peer,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.cost_of_debt'), false) as cod,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.beta'), false) as beta,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.implied_growth'), false) as ig,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.implied_roe'), false) as iroe,
         coalesce(bool_or(status in ('shown','labelled')) filter (where field_key = 'equity.dcf_scenario'), false) as dcf,
         max(label) filter (where field_key = 'equity.ebit_derived' and status in ('shown','labelled')) as ebit_label,
         max(label) filter (where field_key = 'equity.roa' and status in ('shown','labelled')) as roa_label,
         max(label) filter (where field_key = 'equity.nim_proxy' and status in ('shown','labelled')) as nim_label,
         max(label) filter (where field_key = 'equity.peer_group' and status in ('shown','labelled')) as peer_label,
         max(label) filter (where field_key = 'equity.cost_of_debt' and status in ('shown','labelled')) as cod_label,
         max(label) filter (where field_key = 'equity.beta' and status in ('shown','labelled')) as beta_label,
         max(label) filter (where field_key = 'equity.implied_growth' and status in ('shown','labelled')) as ig_label,
         max(label) filter (where field_key = 'equity.implied_roe' and status in ('shown','labelled')) as iroe_label,
         max(label) filter (where field_key = 'equity.dcf_scenario' and status in ('shown','labelled')) as dcf_label,
         not exists (select 1 from core.source s where s.key = 'damodaran' and s.is_suppressed) as dam
  from core.field_policy where field_key like 'equity.%'
),
latest as (select distinct on (s.entity_id) s.* from equity.screener_snapshot s
                order by s.entity_id, s.snapshot_date desc)
select e.name as company, c.nse_symbol, e.market, e.currency,
       l.snapshot_date, l.price, l.price_date, l.market_cap, l.shares, l.pe_ttm, l.pb, l.ev,
       case when g.ebit then l.ev_ebit end as ev_ebit, l.ev_sales, l.dividend_yield, l.roe,
       case when g.ebit then l.ebit_margin end as ebit_margin, l.revenue_cagr_3y, l.revenue_cagr_5y,
       l.debt_to_equity, l.promoter_pct,
       case when g.beta and g.dam then l.beta end as beta, l.return_1y, l.traded_value_median_3m,
       case when (g.ig and g.dam and g.beta and dependency.operating) then l.implied_growth end as implied_growth,
       case when g.ig then l.delivered_growth end as delivered_growth,
       case when (g.ig and g.dam and g.beta and dependency.operating) and l.implied_growth is not null and l.delivered_growth is not null
            then l.implied_growth - l.delivered_growth end as growth_gap,
       case when (g.iroe and g.dam and g.beta and dependency.sources) then l.implied_roe end as implied_roe,
       case when g.iroe then l.delivered_roe end as delivered_roe,
       case when (g.iroe and g.dam and g.beta and dependency.sources) and l.implied_roe is not null and l.delivered_roe is not null
            then l.implied_roe - l.delivered_roe end as roe_gap,
       l.valuation_family,
       c.ticker
from latest l
join equity.company c on c.entity_id = l.entity_id
join core.entity e on e.id = l.entity_id
cross join g
cross join lateral (select not exists (select 1 from core.source s where s.is_suppressed and (
    s.key in ('damodaran','fred') or (e.market = 'US' and s.key in ('sec','yfinance'))
    or (e.market = 'IN' and (s.key = 'nse' or (c.price_exchange = 'BSE' and s.key = 'bse'))))) as sources) source_check
cross join lateral (select source_check.sources as sources,
  source_check.sources and (g.cod or exists (
    select 1 from equity.valuation_run r
    where r.entity_id = l.entity_id and r.kind = 'reverse_dcf' and r.as_of = l.price_date
      and r.status = 'solved' and r.result = l.implied_growth and c.valuation_family = 'operating'
      and l.valuation_family = 'operating' and equity.dcf_debt_free(r.inputs,e.market,e.currency,e.slug,r.model_version,true)
      and r.id = (select v.id from equity.valuation_run v where v.entity_id=r.entity_id and v.kind=r.kind and v.as_of=r.as_of order by v.id desc limit 1)
  )) as operating) dependency
where e.market in ('IN', 'US');
