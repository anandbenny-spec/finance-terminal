-- 0067: api.stock_pay holds a year's share change when the balance sheet and cover page counts move differently.
-- 0065 only rejected a year-end count over 10% from the cover page's, so smaller tagging faults got through: on dev,
-- Salesforce FY2023 filed shares issued (1,009m, restated to 981m a year later) and Disney files counts rounded to
-- 100m. Where only cover counts exist, one out of line with the filings either side is held too (Boeing's 10-K for
-- 2021 states 583.0m between 587.7m and 591.6m). The same view and columns; no table, policy or grant change.

create or replace view api.stock_pay with (security_invoker = true) as
with f as (   -- the latest filing per period
  select distinct on (e.slug, x.period_kind, x.period_end)
         e.slug, e.name, e.market, x.currency, x.period_kind, x.period_start, x.period_end, x.operating_income,
         x.stock_pay, x.buyback_cash, x.shares_repurchased, x.shares_year_end, x.shares_outstanding, fl.filed_at,
         fl.filing_date, fl.source_url, lower(fl.exchange) as source_key, src.attribution
  from core.entity e
  join equity.financials x on x.entity_id = e.id
  join equity.filing fl on fl.document_id = x.document_id
  left join core.source src on src.key = lower(fl.exchange)
  where e.market = 'US' and x.basis = 'consolidated' and x.period_kind in ('year', 'instant')
  order by e.slug, x.period_kind, x.period_end, fl.filed_at desc nulls last, x.document_id desc
), y as (
  select * from f where period_kind = 'year'
), i as (   -- odd: a cover count over 0.5% above, or below, both the filing before and the one after
  select slug, period_end, shares_year_end, shares_outstanding,
         coalesce(sign(shares_outstanding - lag(shares_outstanding) over q)
                    = sign(shares_outstanding - lead(shares_outstanding) over q)
                  and least(abs(shares_outstanding / nullif(lag(shares_outstanding) over q, 0) - 1),
                            abs(shares_outstanding / nullif(lead(shares_outstanding) over q, 0) - 1)) > 0.005,
                  false) as odd
  from f where period_kind = 'instant'
  window q as (partition by slug order by period_end)
), p as (   -- this year end's share counts beside the previous one's (52 and 53 week years: 355 to 375 days apart)
  select y.*, prev.period_end as prev_end,
         now.shares_year_end as ye_now, prev.shares_year_end as ye_prev,
         now.shares_outstanding as cover_now, prev.shares_outstanding as cover_prev,
         coalesce(now.odd, false) or coalesce(prev.odd, false) as stray
  from y
  left join i now on now.slug = y.slug and now.period_end = y.period_end
  left join lateral (select * from i where i.slug = y.slug and i.period_end between y.period_end - 375 and y.period_end - 355
                     order by i.period_end desc limit 1) prev on true
), b as (   -- which pair of counts: the balance sheet's, unless missing or over 10% from the cover page's; never mixed
  select p.*,
         case when ye_now > 0 and ye_prev > 0
                   and coalesce(abs(ye_now / nullif(cover_now, 0) - 1), 0) <= 0.1
                   and coalesce(abs(ye_prev / nullif(cover_prev, 0) - 1), 0) <= 0.1 then 'year_end'
              when cover_now > 0 and cover_prev > 0 then 'cover_page' end as basis_found,
         -- a recorded split, or counts that moved by over 20% in a year (a split the record lacks or can't show,
         -- say while its source is suppressed): either way the two counts aren't on one basis
         exists (select 1 from api.company_corporate_actions a
                  where a.slug = p.slug and a.kind in ('split', 'bonus', 'consolidation')
                    and a.ex_date > coalesce(p.prev_end, p.period_start) and a.ex_date <= p.period_end + 120)
           or coalesce(abs(ye_now / nullif(ye_prev, 0) - 1) > 0.2, false)
           or coalesce(abs(cover_now / nullif(cover_prev, 0) - 1) > 0.2, false) as split,
         -- the cover page's change is the second reading of the year-end change. Over 0.5% of the count apart, one of
         -- the two filings' figures is off (a count of shares issued, or one rounded to 100 million) and which is
         -- unknown, so neither is used
         coalesce(abs((ye_now - ye_prev) - (cover_now - cover_prev)) > 0.005 * cover_prev, false) as differ,
         exists (select 1 from api.company_corporate_actions a
                  where a.slug = p.slug and a.kind in ('split', 'bonus', 'consolidation')
                    and a.ex_date > p.period_end + 120) as later_split
  from p
), c as (
  select b.*, operating_income + stock_pay as before_stock_pay,
         case when not split and not (basis_found = 'year_end' and differ)
                   and not (basis_found = 'cover_page' and stray) then basis_found end as share_basis,
         case when not split and basis_found = 'year_end' and not differ then ye_now - ye_prev
              when not split and basis_found = 'cover_page' and not stray then cover_now - cover_prev end as share_change
  from b
), w as (   -- three-year totals: only where all three years are consecutive and hold the figure
  select c.*,
         count(*) over three = 3 and c.period_end - lag(c.period_end, 2) over (partition by c.slug order by c.period_end)
           between 700 and 760 as whole,
         case when count(operating_income) over three = 3 then sum(operating_income) over three end as oi3,
         case when count(stock_pay) over three = 3 then sum(stock_pay) over three end as sp3,
         case when count(before_stock_pay) over three = 3 then sum(before_stock_pay) over three end as before3,
         case when count(buyback_cash) over three = 3 then sum(buyback_cash) over three end as cash3,
         -- counts add up only across years with no split between them, each with its two share counts to check by
         case when count(shares_repurchased) over three = 3 and count(share_change) over three = 3
                   and not bool_or(split or later_split) over three
              then sum(shares_repurchased) over three end as bought3,
         case when count(share_change) over three = 3 and min(share_basis) over three = max(share_basis) over three
              then sum(share_change) over three end as change3,
         min(share_basis) over three as basis3
  from c
  window three as (partition by c.slug order by c.period_end rows between 2 preceding and current row)
)
select slug, name, market, currency, period_start, period_end,
       operating_income, stock_pay, before_stock_pay, buyback_cash,
       case when not split then shares_repurchased end as shares_repurchased, share_change, share_basis,
       later_split as shares_before_later_split,
       case when share_change is not null then null
            when split then 'A share split, or a jump in the count too large to be anything else safely, falls in this year.'
            when basis_found = 'year_end' and differ
              then 'The year-end and cover page share counts move too differently to rely on either.'
            when basis_found = 'cover_page' and stray
              then 'A cover page share count is out of line with the filings either side of it.'
            else 'The filings don''t give a share count for both year ends.' end as share_change_held_reason,
       case when share_basis = 'year_end' and shares_repurchased > 0 and -share_change <= shares_repurchased
            then 1 + share_change / shares_repurchased end as buyback_offset,
       case when share_basis = 'year_end' and shares_repurchased > 0 and -share_change <= shares_repurchased then null
            when split then 'A share split, or a very large change in the count, falls in this year.'
            when shares_repurchased is null or shares_repurchased <= 0
              then 'The filing data gives no count of shares bought back.'
            when basis_found = 'year_end' and differ
              then 'The year-end and cover page share counts move too differently to rely on either.'
            when basis_found = 'cover_page' and stray
              then 'A cover page share count is out of line with the filings either side of it.'
            when share_basis is distinct from 'year_end'
              then 'Year-end share counts aren''t filed, so the change can''t be matched to the buyback.'
            else 'The share count fell by more than the shares bought back, so this measure doesn''t apply.'
       end as buyback_offset_held_reason,
       case when whole then oi3 end as operating_income_3y,
       case when whole then sp3 end as stock_pay_3y,
       case when whole then before3 end as before_stock_pay_3y,
       case when whole then cash3 end as buyback_cash_3y,
       case when whole then bought3 end as shares_repurchased_3y,
       case when whole then change3 end as share_change_3y,
       case when whole and basis3 = 'year_end' and bought3 > 0 and -change3 <= bought3
            then 1 + change3 / bought3 end as buyback_offset_3y,
       filed_at, filing_date, source_url, source_key, attribution
from w;

comment on view api.stock_pay is
  'US companies, one row per fiscal year: operating profit with and without stock pay, buyback cash and the share count. Derived from filings; a blank figure was not filed or is held back with its reason. buyback_offset counts new shares issued for any reason (stock pay, acquisitions, conversions). Where shares_before_later_split is true, the year''s share counts are as filed, before a later split.';
