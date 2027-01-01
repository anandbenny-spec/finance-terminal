-- 0073: the decision-day moves work out the Nifty 50's moves once (1 Jan 2027).
-- Reason: api.rate_decision_stats was cancelled by the visitors' 3 s statement timeout on the front page. On dev,
-- 855 ms of a plain read of api.rate_decision_moves went mostly (about 665 ms) into looking up the Nifty 50's row again
-- for each of 10,734 company rows; the Data API then reads it a second time to count the rows.
-- Each view is its OWN latest definition, unchanged but for "materialized" on the nifty step: the api view from 0026,
-- the semantic view from 0041, which keeps it to Indian companies (Spec 02A.1 section 6). Same columns, owners, grants
-- and comments.

create or replace view api.rate_decision_moves with (security_invoker = true) as
with g as (
  select exists (select 1 from core.field_policy f
                  where f.field_key = 'equity.rate_sensitivity' and f.status in ('shown','labelled')) as ok
), dec as (
  -- every held rate decision since 1 Jan 2019, classed by the change in its bank's policy rate (the repo rate; the
  -- Fed's upper bound) from the previous held decision
  select m.event_id, ev.slug as event_slug, b.slug as bank, coalesce(ev.ends_on, ev.starts_on) as meeting_date,
         rs.change_bps as policy_change_bps,
         case when rs.change_bps < 0 then 'cut' when rs.change_bps > 0 then 'hike' else 'hold' end as decision
    from policy.meeting m
    join core.event ev on ev.id = m.event_id and ev.status = 'held'
    join core.entity b on b.id = ev.entity_id
    join policy.rate_setting rs on rs.meeting_event_id = m.event_id
         and rs.instrument = case b.slug when 'fed' then 'fed_target_upper' else 'repo' end
   where m.is_rate_decision and coalesce(ev.ends_on, ev.starts_on) >= date '2019-01-01'
), nifty as materialized (
  -- worked out once, then joined: left inline, the planner expects a few company rows, not thousands, and reads every
  -- reaction of the decision again for each of them
  select r.event_id, r.window_key, r.pre_date, r.post_date, r.change
    from core.event_reaction r join core.series s on s.id = r.series_id
   where s.key = 'yf.^NSEI' and r.change_unit = 'pct'
), co as (
  -- a company's move on a decision; the Nifty 50's move only where it has the same pre and post dates
  select d.*, e.slug as company_slug, e.name as company_name, e.currency, pg.key as peer_key, pg.label as peer_label,
         r.window_key, r.pre_date, r.post_date, r.change as own_change,
         n.change as nifty_change,
         case when n.change is not null then r.change - n.change end as excess
    from dec d
    join core.event_reaction r on r.event_id = d.event_id and r.entity_id is not null and r.change_unit = 'pct'
    join core.entity e on e.id = r.entity_id
    left join equity.company c on c.entity_id = e.id
    left join equity.peer_group pg on pg.key = c.peer_group_key
    left join nifty n on n.event_id = r.event_id and n.window_key = r.window_key
         and n.pre_date = r.pre_date and n.post_date = r.post_date
), u as (
  select 'company'::text as subject_kind, company_slug as subject_key, company_name as subject_name, currency,
         bank, event_slug, meeting_date, decision, policy_change_bps, window_key,
         pre_date, post_date, own_change, nifty_change, excess, null::bigint as members
    from co
  union all
  -- a peer group's move on an event = the equal-weighted mean of its members' excess moves on that event
  select 'peer_group', peer_key, peer_label, null::text, bank, event_slug, meeting_date, decision, policy_change_bps,
         window_key, null::date, null::date, null::numeric, null::numeric, avg(excess), count(excess)
    from co where peer_key is not null and excess is not null
   group by peer_key, peer_label, bank, event_slug, meeting_date, decision, policy_change_bps, window_key
)
select u.subject_kind, u.subject_key, u.subject_name, u.currency, u.bank, u.event_slug, u.meeting_date, u.decision,
       u.policy_change_bps, u.window_key,
       case when g.ok then u.pre_date end        as pre_date,
       case when g.ok then u.post_date end       as post_date,
       case when g.ok then u.own_change end      as own_change_pct,
       case when g.ok then u.nifty_change end    as nifty_change_pct,
       case when g.ok then u.excess end          as excess_pct,
       case when g.ok then u.members end         as members,
       (select attribution from core.source where key = 'nse') as attribution
  from u cross join g;

create or replace view semantic.rate_decision_moves with (security_barrier = true) as
with g as (
  select exists (select 1 from core.field_policy f
                  where f.field_key = 'equity.rate_sensitivity' and f.status in ('shown','labelled')) as ok
), dec as (
  -- every held rate decision since 1 Jan 2019, classed by the change in its bank's policy rate (the repo rate; the
  -- Fed's upper bound) from the previous held decision
  select m.event_id, ev.slug as event_slug, b.slug as bank, coalesce(ev.ends_on, ev.starts_on) as meeting_date,
         rs.change_bps as policy_change_bps,
         case when rs.change_bps < 0 then 'cut' when rs.change_bps > 0 then 'hike' else 'hold' end as decision
    from policy.meeting m
    join core.event ev on ev.id = m.event_id and ev.status = 'held'
    join core.entity b on b.id = ev.entity_id
    join policy.rate_setting rs on rs.meeting_event_id = m.event_id
         and rs.instrument = case b.slug when 'fed' then 'fed_target_upper' else 'repo' end
   where m.is_rate_decision and coalesce(ev.ends_on, ev.starts_on) >= date '2019-01-01'
), nifty as materialized (
  -- worked out once, then joined: left inline, the planner expects a few company rows, not thousands, and reads every
  -- reaction of the decision again for each of them
  select r.event_id, r.window_key, r.pre_date, r.post_date, r.change
    from core.event_reaction r join core.series s on s.id = r.series_id
   where s.key = 'yf.^NSEI' and r.change_unit = 'pct'
), co as (
  -- a company's move on a decision; the Nifty 50's move only where it has the same pre and post dates
  select d.*, e.slug as company_slug, e.name as company_name, e.currency, pg.key as peer_key, pg.label as peer_label,
         r.window_key, r.pre_date, r.post_date, r.change as own_change,
         n.change as nifty_change,
         case when n.change is not null then r.change - n.change end as excess
    from dec d
    join core.event_reaction r on r.event_id = d.event_id and r.entity_id is not null and r.change_unit = 'pct'
    join core.entity e on e.id = r.entity_id and e.market = 'IN'
    left join equity.company c on c.entity_id = e.id
    left join equity.peer_group pg on pg.key = c.peer_group_key
    left join nifty n on n.event_id = r.event_id and n.window_key = r.window_key
         and n.pre_date = r.pre_date and n.post_date = r.post_date
), u as (
  select 'company'::text as subject_kind, company_slug as subject_key, company_name as subject_name, currency,
         bank, event_slug, meeting_date, decision, policy_change_bps, window_key,
         pre_date, post_date, own_change, nifty_change, excess, null::bigint as members
    from co
  union all
  -- a peer group's move on an event = the equal-weighted mean of its members' excess moves on that event
  select 'peer_group', peer_key, peer_label, null::text, bank, event_slug, meeting_date, decision, policy_change_bps,
         window_key, null::date, null::date, null::numeric, null::numeric, avg(excess), count(excess)
    from co where peer_key is not null and excess is not null
   group by peer_key, peer_label, bank, event_slug, meeting_date, decision, policy_change_bps, window_key
)
select u.subject_kind, u.subject_key, u.subject_name, u.currency, u.bank, u.event_slug, u.meeting_date, u.decision,
       u.policy_change_bps, u.window_key,
       case when g.ok then u.pre_date end        as pre_date,
       case when g.ok then u.post_date end       as post_date,
       case when g.ok then u.own_change end      as own_change_pct,
       case when g.ok then u.nifty_change end    as nifty_change_pct,
       case when g.ok then u.excess end          as excess_pct,
       case when g.ok then u.members end         as members,
       (select attribution from core.source where key = 'nse') as attribution
  from u cross join g;
