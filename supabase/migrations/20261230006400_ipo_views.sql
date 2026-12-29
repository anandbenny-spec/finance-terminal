-- 0064: the IPO tracker's ten api views (IPO-08; Spec 03 §6). The pages' TypeScript (web/lib/queries/api.ts) is the
-- contract: names match it exactly. No table, policy or gate changes: every view is security_invoker, so `ipo`'s row
-- policies (site.ipo, hidden today, and the source switches) decide what a visitor sees. Spec 03 §9.4 and CLAUDE.md §3.
--
-- What the views add to the policies, holding back a field rather than the module:
-- - No listing gain for an issue without ipo.return_value rows (ipo.performance writes none where the first NSE price
--   isn't the first price anywhere, Spec 03 §5.2).
-- - A listed issue with no final ok book (AWL, HGINFRA) shows no subscription figure: book_state 'held' (Spec 03 §5.4).
-- - niftyindices suppressed: the Nifty IPO figures go. yfinance suppressed: the Nifty 50 figures go.
-- - bse suppressed: the statistics go, because they count recovered issues, which rest on BSE's list, and so does 'BSE'
--   in api.ipo.exchanges.
-- - A company whose stored closes ended more than 20 sessions ago shows no latest return ('Stopped trading'). Old issues
--   keep one close a week, so its true last trading day isn't stored: last_traded stays null until a job writes it.
-- Decided by Claude (standing delegation, 24 Oct 2026): the last three only tighten.

------------------------------------------------------------------ api.ipos
create view api.ipos with (security_invoker = true) as
with sw as (
  select not exists (select 1 from core.source where key = 'niftyindices' and is_suppressed) as nifty_ipo,
         not exists (select 1 from core.source where key = 'yfinance' and is_suppressed) as nifty_50
), cut as (
  -- The 21st newest session with a stored price (ft/ipo/returns.py's 'ended' rule).
  select (select d.trade_date from (select distinct p.trade_date from ipo.price p
                                     where p.trade_date > (select max(x.trade_date) - 120 from ipo.price x)) d
           order by d.trade_date desc offset 20 limit 1) as session
)
select i.slug, i.company, i.symbol, i.status, i.opened as open_date, i.closed as close_date, i.listed_on as listing_date,
       i.price_low, i.price_high, i.final_price as issue_price, i.lot_size, i.issue_rupees, i.nse_industry as industry,
       t.times as total_times, coalesce(t.times_derived, false) as times_derived, b.book_state, t.as_on as book_as_on,
       case when c.compared then round(p.open / i.final_price - 1, 6) end as listing_gain_open,
       case when c.compared then round(p.close / i.final_price - 1, 6) end as listing_gain_close,
       case when i.status <> 'listed' then i.listing_note
            when not c.compared then coalesce(i.listing_note,
                 case when i.bse_first then 'Listed on BSE first' else 'Not calculated for this issue' end)
            else coalesce(i.listing_note, case when i.final_price is null then 'No issue price is recorded' end)
       end as listing_note,
       case when not c.stopped then r.value end as return_listing,
       case when not c.stopped then ri.value end as return_issue,
       case when not c.stopped then r.on_date end as return_date,
       case when sw.nifty_ipo and not c.stopped then r.excess_nifty_ipo end as excess_nifty_ipo,
       case when sw.nifty_50 and not c.stopped then r.excess_nifty_50 end as excess_nifty_50,
       case when c.stopped then 'Stopped trading'
            when i.status <> 'listed' or r.state = 'ok' then null
            when not c.compared then case when i.bse_first then 'Listed on BSE first' else 'Not calculated for this issue' end
            else case r.state when 'ended' then 'Stopped trading' when 'held' then 'Held while a share action is checked'
                              when 'missing' then 'Not traded' when 'pending' then 'Not reached yet' end
       end as return_note,
       i.now_symbol, i.last_traded
from ipo.issue i
cross join sw
cross join cut
cross join lateral (
  select i.status = 'listed' and exists (select 1 from ipo.return_value v where v.issue_id = i.id) as compared,
         i.status = 'listed' and coalesce(
           (select max(x.trade_date) from ipo.price x where x.issue_id = i.id) < cut.session, false) as stopped
) c
left join ipo.price p on p.issue_id = i.id and p.trade_date = i.listed_on
left join ipo.return_value r on r.issue_id = i.id and r.base = 'listing_close' and r.horizon = 'latest'
left join ipo.return_value ri on ri.issue_id = i.id and ri.base = 'issue' and ri.horizon = 'latest'
-- The newest book, and whether an ok final one exists.
left join lateral (
  select k.book_date, k.state from ipo.subscription_book k where k.issue_id = i.id order by k.book_date desc limit 1
) nb on true
left join lateral (
  select s.book_date from ipo.subscription s join ipo.subscription_book k using (issue_id, book_date)
   where s.issue_id = i.id and s.is_final and k.state = 'ok' order by s.book_date desc limit 1
) fb on true
cross join lateral (
  select case
           when i.status = 'listed' then
             case when fb.book_date is not null then 'final'
                  when exists (select 1 from ipo.subscription_book k where k.issue_id = i.id and k.state <> 'empty') then 'held'
                  else 'none' end
           when nb.state = 'broken' then 'held'
           when nb.state = 'ok' then case when fb.book_date = nb.book_date then 'final' else 'live' end
           -- An empty newest book after a day with figures: held, not "no book".
           when exists (select 1 from ipo.subscription_book k where k.issue_id = i.id and k.state <> 'empty') then 'held'
           else 'none'
         end as book_state
) b
left join lateral (
  select s.times, s.times_derived, s.as_on from ipo.subscription s
   where s.issue_id = i.id and s.category = 'total'
     and s.book_date = case b.book_state when 'final' then fb.book_date when 'live' then nb.book_date end
) t on true
where i.status <> 'withdrawn';

------------------------------------------------------------------ api.ipo
create view api.ipo with (security_invoker = true) as
select a.*, i.isin,
       case when exists (select 1 from core.source x where x.key = 'bse' and x.is_suppressed)
            then array_remove(i.exchanges, 'BSE') else i.exchanges end as exchanges,
       i.registrar, i.lead_managers, i.face_value, i.split_kind,
       i.fresh_shares, i.fresh_rupees, i.ofs_shares, i.ofs_rupees,
       i.allotment_on as allotment_date, i.refund_on as refund_date, i.demat_on as demat_date,
       case when not s.off then i.prospectus_url end as prospectus_url,
       case when not s.off then upper(i.prospectus_source) end as prospectus_source,
       e.slug as company_slug
from api.ipos a
join ipo.issue i on i.slug = a.slug
cross join lateral (
  select exists (select 1 from core.source x where x.key = i.prospectus_source and x.is_suppressed) as off
) s
left join equity.company q on q.entity_id = i.entity_id
left join core.entity e on e.id = q.entity_id;

------------------------------------------------------------------ api.ipo_subscription
create view api.ipo_subscription with (security_invoker = true) as
select i.slug, s.book_date, s.as_on, s.is_final, s.sort, s.category, s.label, s.offered, s.bid, s.times, s.times_derived
from ipo.subscription s
join ipo.subscription_book k using (issue_id, book_date)
join ipo.issue i on i.id = s.issue_id
where k.state = 'ok' and i.status <> 'withdrawn'
  -- A listed issue whose last day was never read shows none of its days (the same rule as api.ipos' 'held').
  and (i.status <> 'listed' or exists (select 1 from ipo.subscription f join ipo.subscription_book fk using (issue_id, book_date)
                                        where f.issue_id = i.id and f.is_final and fk.state = 'ok'));

------------------------------------------------------------------ api.ipo_returns
create view api.ipo_returns with (security_invoker = true) as
with sw as (
  select not exists (select 1 from core.source where key = 'niftyindices' and is_suppressed) as nifty_ipo,
         not exists (select 1 from core.source where key = 'yfinance' and is_suppressed) as nifty_50
)
select i.slug, r.base, case when not g.gone then r.on_date end as on_date, r.horizon,
       case when g.gone then 'ended' else r.state end as state, case when not g.gone then r.value end as value,
       case when sw.nifty_ipo and not g.gone then r.nifty_ipo end as nifty_ipo,
       case when sw.nifty_50 and not g.gone then r.nifty_50 end as nifty_50,
       case when sw.nifty_ipo and not g.gone then r.excess_nifty_ipo end as excess_nifty_ipo,
       case when sw.nifty_50 and not g.gone then r.excess_nifty_50 end as excess_nifty_50
from ipo.return_value r
join ipo.issue i on i.id = r.issue_id
join api.ipos a on a.slug = i.slug
cross join sw
cross join lateral (select r.horizon = 'latest' and a.return_note is not distinct from 'Stopped trading' as gone) g
where i.status <> 'withdrawn';

------------------------------------------------------------------ api.ipo_prices
create view api.ipo_prices with (security_invoker = true) as
with sw as (
  select not exists (select 1 from core.source where key = 'niftyindices' and is_suppressed) as nifty_ipo,
         not exists (select 1 from core.source where key = 'yfinance' and is_suppressed) as nifty_50
)
select i.slug, p.trade_date, p.close, p.is_weekly, p.rel,
       case when sw.nifty_ipo then p.nifty_ipo_rel end as nifty_ipo_rel,
       case when sw.nifty_50 then p.nifty_50_rel end as nifty_50_rel
from ipo.price p
join ipo.issue i on i.id = p.issue_id
cross join sw
where i.status <> 'withdrawn';

------------------------------------------------------------------ api.ipo_years
create view api.ipo_years with (security_invoker = true) as
with sw as (
  select not exists (select 1 from core.source where key = 'yfinance' and is_suppressed) as nifty_50
), newest as (
  select max(trade_date) as session from ipo.price
)
select a.slug, a.company, a.symbol, a.now_symbol, a.listing_date, a.industry, a.issue_price,
       case when c.compared then p.close end as listing_close,
       a.last_traded, a.listing_note as note, y.years
from api.ipos a
join ipo.issue i on i.slug = a.slug
cross join sw
cross join newest n
cross join lateral (select exists (select 1 from ipo.return_value v where v.issue_id = i.id) as compared) c
left join ipo.price p on p.issue_id = i.id and p.trade_date = i.listed_on
cross join lateral (
  select jsonb_agg(jsonb_build_object(
           'year', h.y, 'on_date', r.on_date,
           -- An issue with no return rows has passed an anniversary or not: N/A, or not reached yet.
           'state', coalesce(r.state, case when i.listed_on + make_interval(years => h.y) <= n.session
                                           then 'missing' else 'pending' end),
           'value', r.value, 'from_issue', ri.value,
           'nifty_50', case when sw.nifty_50 then r.nifty_50 end,
           'excess_nifty_50', case when sw.nifty_50 then r.excess_nifty_50 end) order by h.y) as years
  from generate_series(1, 5) as h(y)
  left join ipo.return_value r on r.issue_id = i.id and r.base = 'listing_close' and r.horizon = 'y' || h.y
  left join ipo.return_value ri on ri.issue_id = i.id and ri.base = 'issue' and ri.horizon = 'y' || h.y
) y
where a.status = 'listed';

------------------------------------------------------------------ the statistics
create view api.ipo_horizon_stats with (security_invoker = true) as
with sw as (
  select not exists (select 1 from core.source where key = 'yfinance' and is_suppressed) as nifty_50,
         not exists (select 1 from core.source where key = 'bse' and is_suppressed) as bse
)
select s.key, s.sort, s.years_after as year, s.issues, s.n, s.ended, s.mean, s.median,
       case when sw.nifty_50 then s.median_nifty_50 end as median_nifty_50,
       case when sw.nifty_50 then s.median_excess end as median_excess,
       case when sw.nifty_50 then s.share_ahead end as share_ahead,
       s.share_below_listing, s.share_below_issue
from ipo.statistic s cross join sw
where s.kind = 'horizon' and sw.bse;

-- Both groups are "ahead of the Nifty 50 at year 1 or not": without that index there is no group to show.
create view api.ipo_lead with (security_invoker = true) as
select s.key as "group", s.years_after as year, s.n, s.ended, s.share_ahead, s.median_excess
from ipo.statistic s
where s.kind = 'lead'
  and not exists (select 1 from core.source x where x.key in ('yfinance', 'bse') and x.is_suppressed);

create view api.ipo_stats with (security_invoker = true) as
select s.kind, s.key, s.sort, s.issues, s.money, coalesce(s.money_issues, 0) as money_issues,
       coalesce(s.n_gain, 0) as n_gain, s.median_open, s.median_close, s.share_below_open, s.share_below_close
from ipo.statistic s
where s.kind in ('year', 'bucket')
  and not exists (select 1 from core.source x where x.key = 'bse' and x.is_suppressed);

------------------------------------------------------------------ api.ipo_pipeline
create view api.ipo_pipeline with (security_invoker = true) as
select p.as_on, p.section, p.position, p.company, p.lead_manager, p.issue_type, p.received_on, p.last_text, p.last_on,
       p.pdf_url
from ipo.pipeline_row p
where p.as_on = (select max(x.as_on) from ipo.pipeline_row x);

------------------------------------------------------------------ comments and grants
comment on view api.ipos is 'One row per mainboard IPO since 2016, withdrawn ones left out: offer terms, the subscription book''s state and total times, listing-day gains over the issue price and the latest return. Fractions are fractions (0.1 is 10%), money is full rupees.';
comment on view api.ipo is 'api.ipos with each issue''s offer structure, T+3 dates and prospectus link.';
comment on view api.ipo_subscription is 'One row per issue, book date and investor category, from books that read cleanly.';
comment on view api.ipo_returns is 'One row per issue, base (issue price or first day''s close) and horizon: the price return and the two index comparisons.';
comment on view api.ipo_prices is 'One row per issue and stored close, with the lines set to 100 on the listing day.';
comment on view api.ipo_years is 'One row per listed issue with its first five anniversaries.';
comment on view api.ipo_horizon_stats is 'How IPOs did 1 to 5 years after listing: all together, and by listing year.';
comment on view api.ipo_lead is 'Whether an IPO ahead of the Nifty 50 at year 1 stayed ahead, measured from year 1.';
comment on view api.ipo_stats is 'Listing-day record by listing year and by total subscription.';
comment on view api.ipo_pipeline is 'The rows of the newest copy of SEBI''s processing-status report.';

grant select on api.ipos, api.ipo, api.ipo_subscription, api.ipo_returns, api.ipo_prices, api.ipo_years,
  api.ipo_horizon_stats, api.ipo_lead, api.ipo_stats, api.ipo_pipeline to anon, authenticated, service_role;
