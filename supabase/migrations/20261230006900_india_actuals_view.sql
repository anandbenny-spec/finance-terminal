-- 0069: the view /policy's "RBI forecast accuracy" panel reads (step 3; plan approved by Anand, 30 Dec 2026): India's
-- CPI inflation and real GDP growth as MoSPI first published them (policy.actual, 0068), with their source line. No new
-- table, column or gate. security_invoker, so policy.actual's RLS still hides every row while the source is suppressed.
create view api.india_actuals with (security_invoker = true) as
select a.variable, a.period_start, a.period_end, a.value, a.released_on, a.release_url, a.base_year, s.attribution
from policy.actual a
join core.source s on s.key = 'mospi';

comment on view api.india_actuals is 'India''s CPI inflation (monthly) and real GDP growth (quarterly), year on year in percent, as MoSPI first published each figure.';
grant select on api.india_actuals to anon, authenticated, service_role;
