-- 0071: two balance-sheet figures a filing can give with no current/non-current split (31 Dec 2026). Travelers files
-- one "Debt" line; a finance company's results filing (Bajaj Finserv) files its borrowings, debt securities and
-- subordinated liabilities, and one investments line, none of them split. They had no column, so the company pages
-- showed them blank. Approved by Anand, 31 Dec 2026. A row fills either the split columns or the total, never both.
-- Both company_financials views gain the two columns at the end; nothing else in them changes (0070's text).

alter table equity.financials
  add column borrowings_total numeric,
  add column investments_total numeric;

comment on column equity.financials.borrowings_total is
  'A debt total with no current/non-current split: filed as one line, or the sum of the filed borrowing lines (tags names them). Null where borrowings_current or borrowings_noncurrent is filled.';
comment on column equity.financials.investments_total is
  'Investments filed as one line with no current/non-current split. Null where current_investments or noncurrent_investments is filled.';

create or replace view api.company_financials with (security_invoker = true) as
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
)
select e.slug, e.name, e.market, fin.currency, fin.basis, fin.period_kind, fin.period_start, fin.period_end,
       fin.revenue, fin.other_income, fin.total_income, fin.employee_cost, fin.dna, fin.finance_cost, fin.total_expenses,
       fin.share_of_associates, fin.pbt_before_exceptional, fin.exceptional, fin.pbt, fin.tax, fin.pat, case when fin.owners_off then null else fin.pat_owners end as pat_owners,
       case when fin.owners_off then null else fin.pat_nci end as pat_nci, fin.eps_basic, fin.eps_diluted, fin.total_assets, fin.current_assets, fin.cash, fin.bank_balances_other,
       fin.current_investments, fin.noncurrent_investments, fin.trade_receivables, fin.inventories, fin.total_equity,
       fin.equity_owners, fin.share_capital, fin.nci, fin.borrowings_current, fin.borrowings_noncurrent, fin.lease_current,
       fin.lease_noncurrent, fin.trade_payables, fin.cfo, fin.cfi, fin.cff, fin.capex, fin.dividends_paid, fin.paid_up_capital,
       fin.face_value, fin.shares_outstanding, fin.interest_earned, fin.interest_expended, fin.operating_profit,
       fin.provisions, fin.gnpa_ratio, fin.nnpa_ratio, fin.roa_filed, fin.cet1_ratio, fin.at1_ratio, fin.segment_assets_total,
       fin.deposits, fin.advances, fin.gross_premium, fin.net_premium, fin.assets_net, fin.current_liabilities_provisions,
       fin.solvency_ratio,
       case when g.ebit then eb.value end as ebit_derived,
       case when g.ebit then case when e.market = 'US' then 'operating income as filed' else g.ebit_label end end
         as ebit_derived_label,
       case when not g.ebit then 'Held back until its checks pass.' else regexp_replace(eb.held_reason, '^N/A: ', '') end as ebit_derived_held_reason,
       case when not g.ebit then 'held' when eb.value is not null then 'value'
            when eb.held_reason like 'N/A: %%' then 'not_applicable' when eb.held_reason is not null then 'held' end as ebit_derived_state,
       fin.format, fin.audited, fin.filed_at, fin.source_url, fin.exchange, lower(fin.exchange) as source_key,
       src.attribution, fin.filing_date,
       fin.borrowings_total, fin.investments_total
from core.entity e
cross join g
cross join lateral (   -- the latest filing per (basis, period kind, period end), picked within this company only
  select distinct on (x.basis, x.period_kind, x.period_end) x.*, f.filed_at, f.source_url,
         f.exchange, f.audited, f.format, f.filing_date,
         (f.format in ('ind_as', 'nbfc')
          and abs(x.pat_owners + coalesce(x.pat_nci, 0) - x.pat) > greatest(1000000, abs(x.pat) * 0.005)) as owners_off
  from equity.financials x
  join equity.filing f on f.document_id = x.document_id
  where x.entity_id = e.id
  order by x.basis, x.period_kind, x.period_end, f.filed_at desc nulls last, x.document_id desc
) fin
left join equity.metric_value eb on eb.entity_id = e.id and eb.metric_key = 'ebit_derived'
     and eb.basis = fin.basis and eb.period_kind = fin.period_kind and eb.period_end = fin.period_end
left join core.source src on src.key = lower(fin.exchange);

create or replace view semantic.company_financials with (security_barrier = true) as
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
fin as (
  select distinct on (x.entity_id, x.basis, x.period_kind, x.period_end) x.*, f.filed_at,
         (f.format in ('ind_as', 'nbfc')
          and abs(x.pat_owners + coalesce(x.pat_nci, 0) - x.pat) > greatest(1000000, abs(x.pat) * 0.005)) as owners_off
  from equity.financials x
  join equity.filing f on f.document_id = x.document_id
  order by x.entity_id, x.basis, x.period_kind, x.period_end, f.filed_at desc nulls last, x.document_id desc
)
select e.name as company, c.nse_symbol, fin.basis, fin.period_kind, fin.period_start, fin.period_end, fin.currency,
       fin.revenue, fin.other_income, fin.total_income, fin.employee_cost, fin.dna, fin.finance_cost, fin.total_expenses,
       fin.share_of_associates, fin.pbt_before_exceptional, fin.exceptional, fin.pbt, fin.tax, fin.pat, case when fin.owners_off then null else fin.pat_owners end as pat_owners,
       case when fin.owners_off then null else fin.pat_nci end as pat_nci, fin.eps_basic, fin.eps_diluted, fin.total_assets, fin.current_assets, fin.cash, fin.bank_balances_other,
       fin.current_investments, fin.noncurrent_investments, fin.trade_receivables, fin.inventories, fin.total_equity,
       fin.equity_owners, fin.share_capital, fin.nci, fin.borrowings_current, fin.borrowings_noncurrent, fin.lease_current,
       fin.lease_noncurrent, fin.trade_payables, fin.cfo, fin.cfi, fin.cff, fin.capex, fin.dividends_paid, fin.paid_up_capital,
       fin.face_value, fin.shares_outstanding, fin.interest_earned, fin.interest_expended, fin.operating_profit,
       fin.provisions, fin.gnpa_ratio, fin.nnpa_ratio, fin.roa_filed, fin.cet1_ratio, fin.at1_ratio, fin.segment_assets_total,
       fin.deposits, fin.advances, fin.gross_premium, fin.net_premium, fin.assets_net, fin.current_liabilities_provisions,
       fin.solvency_ratio,
       case when g.ebit then eb.value end as ebit_derived, fin.filed_at,
       e.market, c.ticker, fin.borrowings_total, fin.investments_total
from fin
join core.entity e on e.id = fin.entity_id
join equity.company c on c.entity_id = fin.entity_id
cross join g
left join equity.metric_value eb on eb.entity_id = fin.entity_id and eb.metric_key = 'ebit_derived'
     and eb.basis = fin.basis and eb.period_kind = fin.period_kind and eb.period_end = fin.period_end
where e.market in ('IN', 'US');

comment on view semantic.company_financials is
  'One row per company, basis, period kind and period: the latest-filed profit and loss, balance sheet, cash flow and bank or insurer figures, consolidated unless the basis column says standalone. Indian figures come from exchange results filings, in full rupees; US figures come from SEC 10-K and 10-Q filings, in full US dollars, consolidated. Money is in the row''s currency (INR for India, USD for the US). Never compare, rank or sum money across rows of different currencies: across markets use ratios, margins and growth, or answer for each market separately. A line a market''s filings do not carry is null (the bank, insurer and share-capital lines are Indian filings''). Profit to owners and to non-controlling interests (pat_owners, pat_nci) are null where the filing''s two lines do not add up to its profit for the period. Indian cash flow is filed for half-years and full years only. Informational only, not investment advice.';

comment on column semantic.company_financials.borrowings_total is
  'Borrowings with no current and non-current split: one filed line, or the sum of the filed borrowing lines. When this is filled, borrowings_current and borrowings_noncurrent are null and this is the whole of the borrowings.';
comment on column semantic.company_financials.investments_total is
  'Investments with no current and non-current split. When this is filled, current_investments and noncurrent_investments are null.';
comment on column semantic.company_financials.advances is
  'Banks and non-bank finance companies: advances (a finance company files them as loans).';
comment on column semantic.company_valuations.ev is
  'Enterprise value in the row''s currency: market capitalisation plus borrowings (excluding lease liabilities) plus non-controlling interests, less cash and investments. Null for lenders and insurers, and where lease payments are material.';
