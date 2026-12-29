#!/bin/bash
# Tests for 0064 (the ten api.ipo* views; IPO-08; Spec 03 §6). Run after the other scripts on the same fresh database.
# Every check loads its rows inside a transaction that is never committed. The flag-off test over these views is in
# run_tests_0061.sh.
H="-h ${PGHOST:-localhost} -p ${PGPORT:-5432} -d ${PGDATABASE:-ft} -X -A -t -q"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
pass=0; fail=0
check() { if [[ "$2" =~ $3 ]]; then echo "PASS  $1"; pass=$((pass+1)); else echo "FAIL  $1"; echo "      got: $2"; fail=$((fail+1)); fi; }
Q() { psql $H -U postgres -v ON_ERROR_STOP=1 -c "$1" 2>&1; }

# EXIA: compared, final book. EXIB: listed, no return rows (a first price elsewhere), only its opening day's book (AWL).
# EXIC: open, a live book. EXID: closed, its newest book broken. EXIW: withdrawn.
FIX="
insert into ipo.issue (slug, company, symbol, status, opened, closed, listed_on, final_price, nse_industry,
                       prospectus_url, prospectus_source) values
 ('exia','A','EXIA','listed','2024-01-01','2024-01-03','2024-01-08',100,'Banks','https://www.sebi.gov.in/a.pdf','sebi'),
 ('exib','B','EXIB','listed','2024-02-01','2024-02-05','2024-02-08',200,null,null,null),
 ('exic','C','EXIC','open','2026-12-28','2026-12-30',null,null,null,null,null),
 ('exid','D','EXID','closed','2026-12-21','2026-12-23',null,null,null,null,null),
 ('exiw','W','EXIW','withdrawn','2024-03-01','2024-03-04',null,null,null,null,null);
insert into ipo.subscription_book (issue_id, book_date, state, reason, as_on, raw_file_id)
select i.id, v.d::date, v.st, case when v.st <> 'ok' then 'x' end, (v.d::date + time '17:00') at time zone 'Asia/Kolkata',
       (select min(id) from core.raw_file)
from (values ('exia','2024-01-01','ok'), ('exia','2024-01-03','ok'), ('exib','2024-02-01','ok'), ('exic','2026-12-28','ok'),
             ('exid','2026-12-21','ok'), ('exid','2026-12-23','broken')) v(slug, d, st) join ipo.issue i using (slug);
insert into ipo.subscription (issue_id, book_date, category, as_on, is_final, sort, label, offered, bid, times)
select i.id, v.d::date, 'total', (v.d::date + time '17:00') at time zone 'Asia/Kolkata', v.f, 9, 'Total', 100, v.t * 100, v.t
from (values ('exia','2024-01-01',false,1), ('exia','2024-01-03',true,5), ('exib','2024-02-01',false,2),
             ('exic','2026-12-28',false,3), ('exid','2026-12-21',false,4)) v(slug, d, f, t) join ipo.issue i using (slug);
insert into ipo.price (issue_id, trade_date, series, open, close, rel, nifty_ipo_rel, nifty_50_rel, raw_file_id)
select id, listed_on, 'EQ', final_price * 1.2, final_price * 1.1, 100, 100, 100, (select min(id) from core.raw_file)
from ipo.issue where listed_on is not null;
insert into ipo.price (issue_id, trade_date, series, close, raw_file_id)
select id, '2026-12-24', 'EQ', 130, (select min(id) from core.raw_file) from ipo.issue where slug = 'exia';
insert into ipo.benchmark (trade_date, close, back_calculated, raw_file_id)
values ('2026-12-24', 2000, false, (select min(id) from core.raw_file));
insert into ipo.return_value (issue_id, base, horizon, on_date, state, value, nifty_ipo, nifty_50, excess_nifty_ipo, excess_nifty_50)
select i.id, b.base, h.h, '2026-12-24', 'ok', 0.5, 0.2, 0.1, 0.3, 0.4
from ipo.issue i, (values ('issue'), ('listing_close')) b(base),
     (values ('m1'), ('y1'), ('latest')) h(h) where i.slug = 'exia';
insert into ipo.statistic (kind, key, years_after, sort, issues, money, money_issues, n_gain, median_open, n, ended,
                           median, median_nifty_50, median_excess, share_ahead) values
 ('year','2024',0,0,2,100,1,1,null,null,null,null,null,null,null),
 ('bucket','lt3',0,0,0,null,null,null,null,null,null,null,null,null,null),
 ('horizon','all',1,0,2,null,null,null,null,6,0,0.1,0.05,0.05,0.5),
 ('lead','ahead',2,0,null,null,null,null,null,12,0,null,null,0.1,0.6);
insert into ipo.pipeline_row (as_on, section, position, company, lead_manager, issue_type, received_on, pdf_url, raw_file_id)
select d::date, 'under_process', 1, c, 'L', 'IPO', '2026-01-01', 'https://www.sebi.gov.in/x.pdf', (select min(id) from core.raw_file)
from (values ('2026-12-11','Old'), ('2026-12-18','New')) v(d, c);
update core.field_policy set status = 'shown' where field_key = 'site.ipo';"
A() { Q "begin; $FIX $1; set local role anon; $2"; }
sup() { echo "update core.source set is_suppressed = true where key = '$1'"; }

check "the ten views, all security_invoker" \
  "$(Q "select count(*) || ':' || count(*) filter (where reloptions @> '{security_invoker=true}') from pg_class where relnamespace = 'api'::regnamespace and relname like 'ipo%'")" '^10:10$'
# The contract: every column each view's TypeScript row names, and no other.
ts_cols() { awk -v t="$1" '$0 ~ "^export type " t " = " {p=1; next} p && /^};/ {exit} p && /^  [a-z_0-9]+:/ {sub(":.*",""); gsub(" ",""); print}' "$ROOT/web/lib/queries/api.ts"; }
for pair in ipos:IpoRow ipo:IpoRow+IpoDetailRow ipo_subscription:IpoSubscriptionRow ipo_returns:IpoReturnRow ipo_prices:IpoPriceRow \
            ipo_years:IpoYearsRow ipo_horizon_stats:IpoHorizonStatRow ipo_lead:IpoLeadRow ipo_stats:IpoStatRow ipo_pipeline:IpoPipelineRow; do
  view=${pair%%:*}; types=${pair#*:}
  want=$(for t in ${types//+/ }; do if [ "$t" = IpoDetailRow ]; then
      awk '/^export type IpoDetailRow = IpoRow & {/ {p=1; next} p && /^};/ {exit} p && /^  [a-z_0-9]+:/ {sub(":.*",""); gsub(" ",""); print}' "$ROOT/web/lib/queries/api.ts"
    else ts_cols "$t"; fi; done | sort | paste -sd,)
  got=$(Q "select string_agg(column_name, ',' order by column_name collate \"C\") from information_schema.columns where table_schema = 'api' and table_name = '$view'")
  check "api.$view has exactly the columns of $types" "$([ -n "$want" ] && [ "$got" = "$(echo "$want" | tr , '\n' | LC_ALL=C sort | paste -sd,)" ] && echo same || echo "view=$got ts=$want")" '^same$'
done

check "withdrawn issues are left out" "$(A "" "select string_agg(slug, ',' order by slug) from api.ipos")" '^exia,exib,exic,exid$'
check "book states: final, held (no last day), live, held (broken)" \
  "$(A "" "select string_agg(slug || '=' || book_state || ':' || coalesce(total_times::text, '-'), ',' order by slug) from api.ipos")" \
  '^exia=final:5,exib=held:-,exic=live:3,exid=held:-$'
check "a listed issue without its last day shows no book day" \
  "$(A "" "select string_agg(slug || ' ' || book_date, ',' order by slug, book_date) from api.ipo_subscription")" \
  '^exia 2024-01-01,exia 2024-01-03,exic 2026-12-28,exid 2026-12-21$'
check "listing gains only where return rows exist" \
  "$(A "" "select string_agg(slug || '=' || coalesce(listing_gain_open::text, '-') || '/' || coalesce(listing_note, '-'), ',' order by slug) from api.ipos where status = 'listed'")" \
  '^exia=0.200000/-,exib=-/Not calculated for this issue$'
check "the latest return and its comparisons" \
  "$(A "" "select concat_ws(' ', return_listing, return_issue, return_date, excess_nifty_ipo, excess_nifty_50) from api.ipos where slug = 'exia'")" \
  '^0.5 0.5 2026-12-24 0.3 0.4$'
check "years: five entries, pending after what is stored" \
  "$(A "" "select string_agg((e->>'year') || (e->>'state'), ',' order by e->>'year') from api.ipo_years, jsonb_array_elements(years) e where slug = 'exia'")" \
  '^1ok,2missing,3pending,4pending,5pending$|^1ok,2pending,3pending,4pending,5pending$'
check "years: an issue without returns reads missing once the anniversary passed" \
  "$(A "" "select concat_ws(' ', listing_close, years->0->>'state', years->4->>'state', note) from api.ipo_years where slug = 'exib'")" \
  '^missing pending Not calculated for this issue$'
check "the detail row: SEBI's prospectus" "$(A "" "select prospectus_source from api.ipo where slug = 'exia'")" '^SEBI$'
check "sebi suppressed: no prospectus link from it" "$(A "$(sup sebi)" "select count(*) filter (where prospectus_url is not null) from api.ipo")" '^0$'
check "niftyindices suppressed: the Nifty IPO figures go, the Nifty 50 stay" \
  "$(A "$(sup niftyindices)" "select concat_ws(' ', (select coalesce(excess_nifty_ipo::text,'-') || '/' || excess_nifty_50 from api.ipos where slug = 'exia'),
      (select count(nifty_ipo) || '/' || count(nifty_50) from api.ipo_returns), (select count(nifty_ipo_rel) || '/' || count(nifty_50_rel) from api.ipo_prices))")" \
  '^-/0.4 0/6 0/2$'
check "yfinance suppressed: the Nifty 50 figures go, in every view" \
  "$(A "$(sup yfinance)" "select concat_ws(' ', (select count(excess_nifty_50) from api.ipos), (select count(nifty_50) from api.ipo_returns),
      (select count(nifty_50_rel) from api.ipo_prices), (select years->0->>'nifty_50' is null from api.ipo_years where slug = 'exia'),
      (select count(median_nifty_50) + count(share_ahead) + count(median_excess) from api.ipo_horizon_stats), (select count(*) from api.ipo_lead))")" \
  '^0 0 0 t 0 0$'
check "statistics show" \
  "$(A "" "select concat_ws(' ', (select count(*) from api.ipo_stats), (select count(*) from api.ipo_horizon_stats), (select count(*) from api.ipo_lead))")" '^2 1 1$'
check "bse suppressed: the statistics go" \
  "$(A "$(sup bse)" "select concat_ws(' ', (select count(*) from api.ipo_stats), (select count(*) from api.ipo_horizon_stats), (select count(*) from api.ipo_lead))")" '^0 0 0$'
check "niftyindices suppressed: a passed anniversary still reads as passed" \
  "$(A "$(sup niftyindices); update ipo.issue set listed_on = '2024-02-08' where slug = 'exib'" "select years->0->>'state' from api.ipo_years where slug = 'exib'")" '^missing$'
check "bse suppressed: no BSE among the exchanges" \
  "$(A "update ipo.issue set exchanges = '{NSE,BSE}'; $(sup bse)" "select distinct exchanges from api.ipo")" '^\{NSE\}$'
check "an empty newest book after a day with figures is held" \
  "$(A "insert into ipo.subscription_book (issue_id, book_date, state, reason, raw_file_id) select id, '2026-12-29', 'empty', 'x', (select min(id) from core.raw_file) from ipo.issue where slug = 'exic'" "select book_state from api.ipos where slug = 'exic'")" '^held$'
# 25 later sessions of another issue's prices: EXIA's closes are now old, so it stopped trading.
STOP="delete from ipo.price where trade_date = '2026-12-24'; insert into ipo.price (issue_id, trade_date, series, close, raw_file_id) select i.id, d::date, 'EQ', 1, (select min(id) from core.raw_file)
  from ipo.issue i, generate_series('2024-03-01'::date, '2024-03-25', '1 day') d where i.slug = 'exib';"
check "a company that stopped trading shows no latest return, and no last-traded day it doesn't know" \
  "$(A "$STOP" "select concat_ws(' ', return_listing is null, return_issue is null, return_date is null, excess_nifty_50 is null, return_note, last_traded is null) from api.ipos where slug = 'exia'")" \
  '^t t t t Stopped trading t$'
check "its latest rows read ended, its earlier horizons stay" \
  "$(A "$STOP" "select string_agg(distinct horizon || '=' || state || coalesce(':' || value, ''), ',') from api.ipo_returns where horizon in ('latest', 'm1')")" \
  '^latest=ended,m1=ok:0.5$'
check "a company with recent closes keeps its return" "$(A "" "select return_listing from api.ipos where slug = 'exia'")" '^0.5$'
check "only the newest SEBI copy" "$(A "" "select string_agg(company, ',') from api.ipo_pipeline")" '^New$'

echo "passed $pass, failed $fail"
[ "$fail" -eq 0 ]
