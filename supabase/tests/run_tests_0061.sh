#!/bin/bash
# Tests for 0061 (`ipo` schema; IPO-01, night job 13 on #649; Spec 03 §0.4, §4, §9.4). Run after the other scripts on the same
# fresh database. Every check that loads IPO rows or moves a switch runs inside its own transaction, which psql ends without
# a commit, so nothing here is left behind for the scripts after it.
# The flag-off test (Spec 03 §4) is written for IPO-08 too: it reads every `api.ipo*` view that exists (IPO-08's ten) and
# compares every other `api` and `semantic` view before and after the IPO rows are loaded.
H="-h ${PGHOST:-localhost} -p ${PGPORT:-5432} -d ${PGDATABASE:-ft} -X -A -t -q"
pass=0; fail=0
check() { if [[ "$2" =~ $3 ]]; then echo "PASS  $1"; pass=$((pass+1)); else echo "FAIL  $1"; echo "      got: $2"; fail=$((fail+1)); fi; }
Q() { psql $H -U postgres -v ON_ERROR_STOP=1 -c "$1" 2>&1; }

# Two invented issues and a row in every table: EXIPOA (listed, NSE's own row) and EXIPOB (listed, recovered from BSE).
FIX="
insert into ipo.issue (slug, company, symbol, isin, status, opened, closed, listed_on, exchanges, price_low, price_high,
                       final_price, lot_size, face_value, split_kind, size_text, fresh_rupees, ofs_shares, issue_rupees,
                       prospectus_url, prospectus_source, recovered, detail_raw_file_id, allotment_on, refund_on, demat_on)
values ('exipoa', 'Example IPO A Limited', 'EXIPOA', 'INE000X01011', 'listed', '2025-10-01', '2025-10-03', '2025-10-08',
        '{NSE,BSE}', 100, 105, 105, 140, 1, 'both', 'Fresh Issue of Rs 100 crore and Offer for Sale of 10,00,000 Equity Shares',
        1000000000, 1000000, 1105000000, 'https://www.example.com/rhp.pdf', 'nse', false, (select min(id) from core.raw_file),
        '2025-10-06', '2025-10-07', '2025-10-07'),
       ('exipob', 'Example IPO B Limited', 'EXIPOB', null, 'listed', '2025-11-01', '2025-11-03', '2025-11-10',
        '{NSE,BSE}', 200, 210, 210, 70, 10, 'no_text', null, null, null, null, null, null, true, null, null, null, null);
insert into ipo.subscription_book (issue_id, book_date, state, reason, as_on, raw_file_id)
select id, closed, case slug when 'exipoa' then 'ok' else 'broken' end,
       case slug when 'exipob' then 'offered does not add up to the total' end, (closed + time '17:00') at time zone 'Asia/Kolkata',
       (select min(id) from core.raw_file) from ipo.issue;
insert into ipo.subscription (issue_id, book_date, category, as_on, is_final, sort, label, offered, bid, times)
select id, '2025-10-03', c, '2025-10-03 17:00+05:30', true, s, l, 1000, 3000, 3
from ipo.issue, (values ('qib', 1, 'Qualified Institutional Buyers'), ('total', 9, 'Total')) v(c, s, l) where slug = 'exipoa';
insert into ipo.price (issue_id, trade_date, series, open, high, low, close, prev_close, volume, raw_file_id)
select id, listed_on, 'EQ', 120, 130, 110, 125, final_price, 1000, (select min(id) from core.raw_file) from ipo.issue;
insert into ipo.benchmark (trade_date, close, back_calculated, raw_file_id)
values ('2025-10-08', 2228.15, false, (select min(id) from core.raw_file));
insert into ipo.corporate_action (issue_id, ex_date, kind, subject, factor, status, raw_file_id)
select id, '2026-01-15', 'split', 'Face Value Split (Sub-Division) - From Rs 10/- Per Share To Re 1/- Per Share', 0.1, 'applied',
       (select min(id) from core.raw_file)
from ipo.issue where slug = 'exipob';
insert into ipo.return_value (issue_id, base, horizon, on_date, state, value, nifty_ipo, nifty_50, excess_nifty_ipo, excess_nifty_50)
select id, 'listing_close', 'm1', listed_on + 30, 'ok', 0.06, 0.044776, 0.005976, 0.015224, 0.054024 from ipo.issue;
insert into ipo.statistic (kind, key, years_after, sort, issues, money, money_issues, n_gain)
values ('year', '2025', 0, 0, 2, 1105000000, 1, 2);
insert into ipo.pipeline_row (as_on, section, position, company, lead_manager, issue_type, received_on, pdf_url, raw_file_id)
values ('2026-10-16', 'under_process', 1, 'Example Draft Limited', 'Example Capital', 'IPO (Fresh Only)', '2025-12-29',
        'https://www.sebi.gov.in/example.pdf', (select min(id) from core.raw_file));"
TABLES="issue subscription_book subscription price benchmark corporate_action return_value statistic pipeline_row"
# Rows each table holds in FIX, in the order of TABLES.
ALL="2 2 2 2 1 1 2 1 1"
counts() {   # counts <role> <sql before the reads>: the row count of every ipo table as <role>, space-separated
  local sql="begin; $FIX; $2; set local role $1; select concat_ws(' '"
  for t in $TABLES; do sql+=", (select count(*) from ipo.$t)"; done
  Q "$sql);"
}

# ---------------------------------------------------------------- structure
check "the ipo schema holds exactly the nine tables of Spec 03 §4" \
  "$(Q "select string_agg(tablename, ',' order by tablename) from pg_tables where schemaname = 'ipo'")" \
  '^benchmark,corporate_action,issue,pipeline_row,price,return_value,statistic,subscription,subscription_book$'
check "the ipo schema holds no view" \
  "$(Q "select count(*) from pg_views where schemaname = 'ipo'")" '^0$'
check "the api.ipo* views are IPO-08's ten (0064), and no other" \
  "$(Q "select string_agg(viewname, ',' order by viewname collate \"C\") from pg_views where schemaname = 'api' and viewname like 'ipo%'")" \
  '^ipo,ipo_horizon_stats,ipo_lead,ipo_pipeline,ipo_prices,ipo_returns,ipo_stats,ipo_subscription,ipo_years,ipos$'
check "no semantic view reads the ipo schema" \
  "$(Q "select count(*) from pg_views where schemaname = 'semantic' and definition ~ '\mipo\.'")" '^0$'
check "RLS is on for every ipo table" \
  "$(Q "select count(*) filter (where relrowsecurity) || '/' || count(*) from pg_class where relnamespace = 'ipo'::regnamespace and relkind = 'r'")" '^9/9$'
check "every ipo table has the job_writer and visitor policies, and no other" \
  "$(Q "select count(*) || ':' || count(*) filter (where policyname = 'job_writer_all' and roles = '{job_writer}' and cmd = 'ALL')
                        || ':' || count(*) filter (where policyname = 'read_published' and cmd = 'SELECT'
                                                   and roles @> '{anon,authenticated,semantic_owner}' and cardinality(roles) = 3)
        from pg_policies where schemaname = 'ipo'")" '^18:9:9$'
check "every visitor policy names the site.ipo gate itself" \
  "$(Q "select count(*) from pg_policies where schemaname = 'ipo' and policyname = 'read_published'
        and qual like '%site.ipo%' and qual like '%shown%' and qual like '%labelled%' and qual like '%is_suppressed%'")" '^9$'
check "the sources sebi and niftyindices exist, unsuppressed, with no raw export" \
  "$(Q "select string_agg(key || ':' || is_suppressed || ':' || allow_raw_export, ',' order by key) from core.source where key in ('sebi','niftyindices')")" \
  '^niftyindices:false:false,sebi:false:false$'
check "site.ipo is hidden" \
  "$(Q "select status from core.field_policy where field_key = 'site.ipo'")" '^hidden$'
check "every ipo table and its comment" \
  "$(Q "select count(*) filter (where obj_description(c.oid, 'pg_class') is not null) || '/' || count(*) from pg_class c where relnamespace = 'ipo'::regnamespace and relkind = 'r'")" '^9/9$'
check "the schema carries a comment" \
  "$(Q "select obj_description('ipo'::regnamespace, 'pg_namespace') is not null")" '^t$'

# ---------------------------------------------------------------- privileges
check "anon, authenticated, semantic_owner and service_role may only select" \
  "$(Q "select string_agg(distinct g.grantee || ':' || g.privilege_type, ',' order by g.grantee || ':' || g.privilege_type)
        from information_schema.role_table_grants g
        where g.table_schema = 'ipo' and g.grantee in ('anon','authenticated','semantic_owner','service_role')")" \
  '^anon:SELECT,authenticated:SELECT,semantic_owner:SELECT,service_role:SELECT$'
check "job_writer may delete only the two derived tables" \
  "$(Q "select string_agg(table_name, ',' order by table_name) from information_schema.role_table_grants
        where table_schema = 'ipo' and grantee = 'job_writer' and privilege_type = 'DELETE'")" '^return_value,statistic$'
check "job_writer may select, insert and update every ipo table" \
  "$(Q "select count(distinct table_name) from information_schema.role_table_grants where table_schema = 'ipo' and grantee = 'job_writer'
        group by privilege_type having privilege_type in ('SELECT','INSERT','UPDATE') order by 1 limit 1")" '^9$'
check "job_writer can't write the gate or the sources" \
  "$(Q "select has_table_privilege('job_writer', 'core.field_policy', 'insert') or has_table_privilege('job_writer', 'core.field_policy', 'update')
          or has_table_privilege('job_writer', 'core.source', 'update')")" '^f$'
check "sql_reader has no use of the ipo schema" \
  "$(Q "select has_schema_privilege('sql_reader', 'ipo', 'usage')")" '^f$'
check "sql_reader can't read ipo.issue" \
  "$(Q "set role sql_reader; select count(*) from ipo.issue")" 'permission denied for schema ipo'

# ---------------------------------------------------------------- the gate
check "hidden: anon sees no IPO row in any table" "$(counts anon "")" '^0 0 0 0 0 0 0 0 0$'
check "hidden: authenticated sees none" "$(counts authenticated "")" '^0 0 0 0 0 0 0 0 0$'
check "hidden: semantic_owner sees none" "$(counts semantic_owner "")" '^0 0 0 0 0 0 0 0 0$'
check "missing row: anon sees none (fails closed)" \
  "$(counts anon "delete from core.field_policy where field_key = 'site.ipo'")" '^0 0 0 0 0 0 0 0 0$'
check "missing row: semantic_owner sees none" \
  "$(counts semantic_owner "delete from core.field_policy where field_key = 'site.ipo'")" '^0 0 0 0 0 0 0 0 0$'
SHOW="update core.field_policy set status = 'shown' where field_key = 'site.ipo'"
LABEL="update core.field_policy set status = 'labelled', label = 'test' where field_key = 'site.ipo'"
check "shown: anon sees every row" "$(counts anon "$SHOW")" "^$ALL\$"
check "shown: authenticated sees every row" "$(counts authenticated "$SHOW")" "^$ALL\$"
check "shown: semantic_owner sees every row" "$(counts semantic_owner "$SHOW")" "^$ALL\$"
check "labelled: anon sees every row" "$(counts anon "$LABEL")" "^$ALL\$"
check "a status other than shown or labelled hides (status set by hand to hidden after shown)" \
  "$(counts anon "$SHOW; update core.field_policy set status = 'hidden' where field_key = 'site.ipo'")" '^0 0 0 0 0 0 0 0 0$'

# ---------------------------------------------------------------- suppressed sources (gate shown)
sup() { echo "$SHOW; update core.source set is_suppressed = true where key = '$1'"; }
check "nse suppressed: only SEBI's pipeline stays" "$(counts anon "$(sup nse)")" '^0 0 0 0 0 0 0 0 1$'
check "bse suppressed: the recovered issue and its rows go, NSE's own stay" "$(counts anon "$(sup bse)")" '^1 1 2 1 1 0 1 1 1$'
check "niftyindices suppressed: the index goes, nothing else" "$(counts anon "$(sup niftyindices)")" '^2 2 2 2 0 1 2 1 1$'
check "sebi suppressed: the pipeline goes, nothing else" "$(counts anon "$(sup sebi)")" '^2 2 2 2 1 1 2 1 0$'
check "nse suppressed: authenticated sees only the pipeline too" "$(counts authenticated "$(sup nse)")" '^0 0 0 0 0 0 0 0 1$'
check "an unrelated source suppressed (fred) changes nothing" "$(counts anon "$(sup fred)")" "^$ALL\$"

# ---------------------------------------------------------------- jobs and the service role
check "job_writer sees every row while hidden" "$(counts job_writer "")" "^$ALL\$"
check "job_writer sees every row with NSE suppressed" "$(counts job_writer "$(sup nse)")" "^$ALL\$"
check "service_role sees every row while hidden" "$(counts service_role "")" "^$ALL\$"
check "job_writer can insert an issue" \
  "$(Q "begin; set local role job_writer; insert into ipo.issue (slug, company, symbol, status, opened, closed)
        values ('exipoc', 'Example IPO C Limited', 'EXIPOC', 'upcoming', '2027-01-04', '2027-01-06') returning slug;")" 'exipoc'
check "job_writer can't delete an issue" \
  "$(Q "begin; $FIX; set local role job_writer; delete from ipo.issue;")" 'permission denied for table issue'
check "job_writer can't delete a price" \
  "$(Q "begin; $FIX; set local role job_writer; delete from ipo.price;")" 'permission denied for table price'
check "job_writer can delete a statistic" \
  "$(Q "begin; $FIX; set local role job_writer; delete from ipo.statistic returning key;")" '^2025$'
check "a stored close is never changed" \
  "$(Q "begin; $FIX; set local role job_writer; update ipo.price set close = close + 1;")" 'ipo.price rows are written once'
check "the relative lines may be filled later" \
  "$(Q "begin; $FIX; set local role job_writer; update ipo.price set rel = 100, nifty_ipo_rel = 100, nifty_50_rel = 100 returning rel;")" '^100
100$'
check "a stored index close is never changed" \
  "$(Q "begin; $FIX; set local role job_writer; update ipo.benchmark set close = 1;")" 'ipo.benchmark rows are written once'
check "anon can't write" \
  "$(Q "begin; set local role anon; insert into ipo.benchmark (trade_date, close, back_calculated, raw_file_id) values ('2025-01-01', 1, false, 1);")" \
  'permission denied for table benchmark'

# ---------------------------------------------------------------- constraints
bad() { Q "begin; $FIX; $1;"; }
check "a reversed price band is refused" \
  "$(bad "update ipo.issue set price_low = 742, price_high = 700 where slug = 'exipoa'")" 'violates check constraint'
check "a listed issue needs a listing date" \
  "$(bad "update ipo.issue set listed_on = null where slug = 'exipoa'")" 'violates check constraint'
check "a listing before the close is refused" \
  "$(bad "update ipo.issue set listed_on = '2025-10-02' where slug = 'exipoa'")" 'violates check constraint'
check "a listing on the closing day is accepted" \
  "$(bad "update ipo.issue set listed_on = closed where slug = 'exipoa' returning listed_on")" '^2025-10-03$'
check "an unknown status is refused" \
  "$(bad "update ipo.issue set status = 'sme' where slug = 'exipoa'")" 'violates check constraint'
check "an unknown exchange is refused" \
  "$(bad "update ipo.issue set exchanges = '{NSE,MSE}' where slug = 'exipoa'")" 'violates check constraint'
check "a second issue with the same symbol and opening date is refused" \
  "$(bad "insert into ipo.issue (slug, company, symbol, status, opened, closed) values ('exipoa-2025', 'X', 'EXIPOA', 'closed', '2025-10-01', '2025-10-03')")" \
  'duplicate key value violates unique constraint'
check "the same symbol opened again later is accepted" \
  "$(bad "insert into ipo.issue (slug, company, symbol, status, opened, closed) values ('exipoa-2027', 'X', 'EXIPOA', 'upcoming', '2027-02-01', '2027-02-03') returning slug")" \
  '^exipoa-2027$'
check "an offer-for-sale amount on a fresh-only issue is refused" \
  "$(bad "update ipo.issue set split_kind = 'fresh_only' where slug = 'exipoa'")" 'violates check constraint'
check "an unknown book category is refused" \
  "$(bad "update ipo.subscription set category = 'hni' where category = 'qib'")" 'violates check constraint'
check "a return without a value must not be ok" \
  "$(bad "update ipo.return_value set value = null")" 'violates check constraint'
check "a pending return carries no index figures" \
  "$(bad "update ipo.return_value set state = 'pending', value = null")" 'violates check constraint'
check "a held factor needs its reason" \
  "$(bad "update ipo.corporate_action set status = 'held', factor = null")" 'violates check constraint'
check "a listing-year statistic is never measured years after listing" \
  "$(bad "update ipo.statistic set years_after = 1")" 'violates check constraint'
check "an early-lead statistic starts at year 2" \
  "$(bad "insert into ipo.statistic (kind, key, years_after, sort) values ('lead', 'ahead', 1, 0)")" 'violates check constraint'
check "an unknown pipeline section is refused" \
  "$(bad "update ipo.pipeline_row set section = 'vii'")" 'violates check constraint'

# ---------------------------------------------------------------- the four additions of 26 Dec 2026 (Spec 03 §0.4)
# 1. A held or empty book can be told from no book.
check "a book's policies are ipo.subscription's, word for word" \
  "$(Q "select count(distinct (policyname, cmd, roles, replace(qual, 'subscription_book', 'subscription'), with_check)) || ':' || count(*)
        from pg_policies where schemaname = 'ipo' and tablename in ('subscription', 'subscription_book')")" '^2:4$'
check "a book's grants are ipo.subscription's" \
  "$(Q "select count(*) || ':' || count(*) filter (where n = 2) from (select grantee, privilege_type, count(*) n
          from information_schema.role_table_grants where table_schema = 'ipo' and table_name in ('subscription', 'subscription_book')
          and grantee in ('anon','authenticated','semantic_owner','service_role','job_writer') group by 1, 2) g")" '^7:7$'
check "anon tells a held book from no book" \
  "$(Q "begin; $FIX; $SHOW; insert into ipo.issue (slug, company, symbol, status, opened, closed)
        values ('exipoc', 'Example IPO C Limited', 'EXIPOC', 'closed', '2025-12-01', '2025-12-03'); set local role anon;
        select string_agg(i.slug || '=' || coalesce(b.state, 'none'), ',' order by i.slug)
        from ipo.issue i left join ipo.subscription_book b on b.issue_id = i.id")" '^exipoa=ok,exipob=broken,exipoc=none$'
check "job_writer can turn a stored book into a held one" \
  "$(Q "begin; $FIX; set local role job_writer; update ipo.subscription_book set state = 'broken', reason = 'bid does not add up to the total'
        where state = 'ok' returning state")" '^broken$'
check "job_writer can't delete a book" \
  "$(Q "begin; $FIX; set local role job_writer; delete from ipo.subscription_book;")" 'permission denied for table subscription_book'
book() {   # book <date> <state> <reason> <as on> [raw file]: a further book of EXIPOB, all SQL literals
  bad "insert into ipo.subscription_book (issue_id, book_date, state, reason, as_on, raw_file_id)
       select id, $1, $2, $3, $4, ${5:-(select min(id) from core.raw_file)} from ipo.issue where slug = 'exipob' returning state"
}
check "a broken book without a reason is refused" \
  "$(book "'2025-11-02'" "'broken'" null "'2025-11-02 17:00+05:30'")" 'violates check constraint "book_needs_reason"'
check "an empty book with a blank reason is refused" \
  "$(book "'2025-11-02'" "'empty'" "' '" "'2025-11-02 17:00+05:30'")" 'violates check constraint "book_needs_reason"'
check "a book that is ok needs no reason" "$(book "'2025-11-02'" "'ok'" null "'2025-11-02 17:00+05:30'")" '^ok$'
check "a missing book is no row, not a state" \
  "$(book "'2025-11-02'" "'missing'" "'no rows'" "'2025-11-02 17:00+05:30'")" 'violates check constraint "subscription_book_state_check"'
check "a second book of the same date is refused" \
  "$(book "'2025-11-03'" "'ok'" null "'2025-11-03 19:00+05:30'")" 'duplicate key value violates unique constraint'
check "an empty book that names no time is accepted (NSE writes 'Updated as on null')" \
  "$(book "'2025-11-02'" "'empty'" "'total offered is zero'" null)" '^empty$'
check "a book that is ok must name its time" \
  "$(book "'2025-11-02'" "'ok'" null null)" 'violates check constraint "ok_book_has_time"'
check "a book dated by anything but its own time is refused" \
  "$(book "'2025-11-02'" "'ok'" null "'2025-11-01 17:00+05:30'")" 'violates check constraint "book_date_is_its_own"'
check "a book's date is read in IST (19:00 UTC is the next day)" \
  "$(book "'2025-11-02'" "'ok'" null "'2025-11-01 19:00+00'")" '^ok$'
check "a book without its raw file is refused" \
  "$(book "'2025-11-02'" "'ok'" null "'2025-11-02 17:00+05:30'" null)" 'null value in column "raw_file_id"'
check "a book's raw file must be a stored one" \
  "$(book "'2025-11-02'" "'ok'" null "'2025-11-02 17:00+05:30'" -1)" 'violates foreign key constraint'
check "a category row without its book is refused" \
  "$(bad "update ipo.subscription set book_date = '2025-10-02', as_on = '2025-10-02 17:00+05:30'")" 'violates foreign key constraint "subscription_has_its_book"'
check "a broken book that names no time is accepted (it shows no figures)" \
  "$(book "'2025-11-02'" "'broken'" "'offered is not a number'" null)" '^broken$'
check "a book of an issue that isn't stored is refused" \
  "$(bad "insert into ipo.subscription_book (issue_id, book_date, state, as_on, raw_file_id)
          values (-1, '2025-11-02', 'ok', '2025-11-02 17:00+05:30', (select min(id) from core.raw_file))")" \
  'violates foreign key constraint "subscription_book_issue_id_fkey"'
# The two rules of #672 section 5 (Anand, 26 Dec 2026, 17:05 IST).
check "a category row dated by another day than its book is refused" \
  "$(bad "update ipo.subscription set as_on = as_on + interval '1 day' where category = 'qib'")" 'violates check constraint "category_row_dated_as_book"'
check "a category row's date is read in IST (19:00 UTC is the next day)" \
  "$(bad "update ipo.subscription set as_on = '2025-10-02 19:00+00' where category = 'qib' returning category")" '^qib$'
check "a later book of the same day may replace the stored one" \
  "$(bad "update ipo.subscription_book set as_on = as_on + interval '2 hours' where state = 'ok'; update ipo.subscription set as_on = as_on + interval '2 hours' where category = 'qib' returning category")" '^qib$'
derived() { bad "update ipo.subscription set times_derived = true, $1 where category = 'qib' returning category"; }
check "times derived from both figures are accepted" "$(derived "offered = 1000")" '^qib$'
check "derived times without the shares offered are refused" "$(derived "offered = null")" 'violates check constraint "derived_times_need_figures"'
check "derived times from zero shares offered are refused" "$(derived "offered = 0")" 'violates check constraint "derived_times_need_figures"'
check "derived times without the shares bid are refused" "$(derived "bid = null")" 'violates check constraint "derived_times_need_figures"'
check "derived times that are missing are refused" "$(derived "times = null")" 'violates check constraint "derived_times_need_figures"'
check "times as filed need no figures" \
  "$(bad "update ipo.subscription set offered = null, bid = null where category = 'qib' returning category")" '^qib$'

# 2. Allotment, refund and demat dates.
check "an issue without the three dates is accepted (T+3 doesn't apply)" \
  "$(bad "select count(*) from ipo.issue where slug = 'exipob' and num_nulls(allotment_on, refund_on, demat_on) = 3")" '^1$'
check "one of the three dates alone is refused" \
  "$(bad "update ipo.issue set refund_on = null where slug = 'exipoa'")" 'violates check constraint "timetable_dates_together"'
check "an allotment on the closing day is refused" \
  "$(bad "update ipo.issue set allotment_on = closed where slug = 'exipoa'")" 'violates check constraint "timetable_dates_in_order"'
check "a refund before the allotment is refused" \
  "$(bad "update ipo.issue set refund_on = '2025-10-05' where slug = 'exipoa'")" 'violates check constraint "timetable_dates_in_order"'
check "a demat credit before the allotment is refused" \
  "$(bad "update ipo.issue set demat_on = '2025-10-05' where slug = 'exipoa'")" 'violates check constraint "timetable_dates_in_order"'
early() { bad "insert into ipo.issue (slug, company, symbol, status, opened, closed, allotment_on, refund_on, demat_on)
               values ('exipod', 'X', 'EXIPOD', 'closed', '2023-11-28', $1, '2023-12-04', '2023-12-05', '2023-12-05') returning slug"; }
check "dates on an issue closed on 30 Nov 2023 are refused" "$(early "'2023-11-30'")" 'violates check constraint "timetable_from_dec_2023"'
check "dates on an issue closed on 1 Dec 2023 are accepted" "$(early "'2023-12-01'")" '^exipod$'

# 3. A corporate action's raw file.
check "a corporate action without its raw file is refused" \
  "$(bad "update ipo.corporate_action set raw_file_id = null")" 'null value in column "raw_file_id"'
check "a corporate action's raw file must be a stored one" \
  "$(bad "update ipo.corporate_action set raw_file_id = -1")" 'violates foreign key constraint'

# 4. The "Listed on BSE first" marker.
check "an issue isn't marked as listed on BSE first by default" \
  "$(bad "select string_agg(bse_first::text, ',') from ipo.issue")" '^false,false$'
check "a listed issue can be marked as listed on BSE first" \
  "$(bad "update ipo.issue set bse_first = true, listing_note = 'Listed on BSE first' where slug = 'exipoa' returning bse_first")" '^t$'
check "the marker is yes or no, never unknown" \
  "$(bad "update ipo.issue set bse_first = null where slug = 'exipoa'")" 'null value in column "bse_first"'
check "an issue that hasn't listed can't be marked" \
  "$(bad "insert into ipo.issue (slug, company, symbol, status, opened, closed, bse_first)
          values ('exipoe', 'X', 'EXIPOE', 'closed', '2025-12-01', '2025-12-03', true)")" 'violates check constraint "bse_first_needs_listing"'

# ---------------------------------------------------------------- the flag-off test (Spec 03 §4)
# With the IPO rows loaded and site.ipo hidden: every api.ipo* view returns nothing (IPO-08's ten), and every other api view (as anon and as authenticated) and every semantic view (as sql_reader) returns
# exactly what it did without them.
digest() {   # digest <role> <view> <sql first>: an md5 of the view's rows as <role>, or the error it gave
  Q "begin; $3; set local role $1; select md5(coalesce(string_agg(t::text, E'\n' order by t::text), '')) || ':' || count(*) from $2 t;" | tail -1
}
ipo_views=$(Q "select string_agg('api.' || viewname, ' ' order by viewname) from pg_views where schemaname = 'api' and viewname like 'ipo%'")
nonempty=""
for v in $ipo_views; do
  for r in anon authenticated; do
    got=$(digest $r "$v" "$FIX")
    [[ "$got" =~ :0$ ]] || nonempty+=" $v($r):$got"
  done
done
check "flag off: every api.ipo* view is empty for visitors (views now: ${ipo_views:-none})" "${nonempty:-none}" '^none$'

api_views=$(Q "select string_agg('api.' || viewname, ' ' order by viewname) from pg_views where schemaname = 'api' and viewname not like 'ipo%'")
semantic_views=$(Q "select string_agg('semantic.' || viewname, ' ' order by viewname) from pg_views where schemaname = 'semantic'")
moved=""; compared=0; with_rows=0
for v in $api_views; do
  for r in anon authenticated; do
    before=$(digest $r "$v" "select 1"); after=$(digest $r "$v" "$FIX")
    compared=$((compared+1)); [[ "$before" =~ :[1-9][0-9]*$ ]] && with_rows=$((with_rows+1))
    [ "$before" == "$after" ] || moved+=" $v($r)"
  done
done
for v in $semantic_views; do
  before=$(digest sql_reader "$v" "select 1"); after=$(digest sql_reader "$v" "$FIX")
  compared=$((compared+1)); [[ "$before" =~ :[1-9][0-9]*$ ]] && with_rows=$((with_rows+1))
  [ "$before" == "$after" ] || moved+=" $v(sql_reader)"
done
check "flag off: no other api or semantic view moved ($compared reads, $with_rows with rows)" "${moved:-none}" '^none$'
check "flag off: the comparison read real rows (the fixture fills some views)" "$with_rows" '^[1-9][0-9]*$'
# The comparison must notice a move: the same reads with a published fixture row changed.
probe_view=$(Q "select 'api.' || viewname from pg_views where schemaname = 'api' and viewname = 'series_latest'")
check "flag off: the comparison notices a changed row (probe on ${probe_view:-none})" \
  "$( [ "$(digest anon "$probe_view" "select 1")" != "$(digest anon "$probe_view" "update core.series set name = name || ' (probe)' where is_published")" ] && echo noticed || echo missed )" \
  '^noticed$'

echo "passed $pass, failed $fail"
[ "$fail" -eq 0 ]
