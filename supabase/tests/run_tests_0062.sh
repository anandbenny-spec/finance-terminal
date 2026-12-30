#!/bin/bash
# Tests for 0062 (phone_alerts: the admin's own phone). Run after the other scripts on the same fresh database. Connection from
# the environment (run_all.sh sets PGHOST/PGPORT/PGDATABASE).
H="-h ${PGHOST:-localhost} -p ${PGPORT:-5432} -d ${PGDATABASE:-ft} -X -A -t -q"
as_pg()   { psql $H -U postgres -c "$1" 2>&1; }
as_role() { psql $H -U postgres -c "set role $1; $2" 2>&1 | grep -v '^SET$'; }
pass=0; fail=0
check() { if [[ "$2" =~ $3 ]]; then echo "PASS  $1"; pass=$((pass+1)); else echo "FAIL  $1"; echo "      got: $2"; fail=$((fail+1)); fi; }

FNS="'api.phone_alerts_admin()'::regprocedure, 'api.phone_alerts_set(text,text,text,boolean)'::regprocedure"
K1=$(printf 'A%.0s' {1..87}); K2=$(printf 'B%.0s' {1..87}); AUTH=$(printf 'c%.0s' {1..22})
E1='https://fcm.googleapis.com/fcm/send/r62-one'
set_on()  { as_role service_role "select api.phone_alerts_set('$1', '$K2', '$AUTH', true)"; }
as_pg "truncate ops.phone_alert_key, ops.phone_alert_device, ops.phone_alert_sent" >/dev/null

check "P01 both functions are security definer with a fixed search_path, and only service_role can run them" \
  "$(as_pg "select count(*) filter (where p.prosecdef and p.proconfig = array['search_path=pg_catalog, ops']) from pg_proc p where p.oid in ($FNS)";
     as_pg "select string_agg(distinct r, ',' order by r) from (select p.oid, r from pg_proc p,
              unnest(array['anon','authenticated','service_role','job_writer','sql_reader','semantic_owner','retrieval_owner']) r
              where p.oid in ($FNS) and has_function_privilege(r, p.oid, 'execute')) x")" '^2.service_role$'
check "P02 the three tables have RLS on, and no role but job_writer holds any privilege on them" \
  "$(as_pg "select count(*) from pg_class where oid in ('ops.phone_alert_key'::regclass, 'ops.phone_alert_device'::regclass, 'ops.phone_alert_sent'::regclass) and relrowsecurity";
     as_pg "select string_agg(distinct r, ',') from unnest(array['anon','authenticated','service_role','job_writer','sql_reader','semantic_owner']) r,
              unnest(array['ops.phone_alert_key','ops.phone_alert_device','ops.phone_alert_sent']) t
              where has_table_privilege(r, t, 'select,insert,update,delete')")" '^3.job_writer$'
check "P03 a visitor and a signed-in session are refused" \
  "$(as_role anon "select api.phone_alerts_admin()"; as_role authenticated "select api.phone_alerts_set('$E1', '$K2', '$AUTH', true)")" \
  'permission denied for function phone_alerts_admin.*permission denied for function phone_alerts_set'
check "P04 before the sender has published its key there is none to give, and no phone can be switched on" \
  "$(as_role service_role "select api.phone_alerts_admin()"; set_on "$E1")" '"devices": \[\], "public_key": null.*has not published its key'
check "P05 the sender publishes one key, and a second row is refused" \
  "$(as_role job_writer "insert into ops.phone_alert_key (public_key) values ('$K1')"; as_role job_writer "insert into ops.phone_alert_key (public_key) values ('$K2')";
     as_pg "select count(*) from ops.phone_alert_key")" 'duplicate key.*1$'
HASH=$(as_pg "select encode(sha256('$E1'::bytea), 'hex')")
check "P06 switching a phone on returns the SHA-256 of its address, never the address" "$(set_on "$E1")" "^[^/]*\"$HASH\"[^/]*$"
check "P07 switching it on twice keeps one row" "$(set_on "$E1" >/dev/null; as_pg "select count(*) from ops.phone_alert_device")" '^1$'
check "P08 an address that isn't a known push service's is refused" \
  "$(set_on 'https://example.com/fcm.googleapis.com/'; set_on 'http://fcm.googleapis.com/x'; set_on 'https://fcm.googleapis.com.example.com/x'; set_on 'https://evilpush.apple.com/x'; as_pg "select count(*) from ops.phone_alert_device")" \
  'violates check.*violates check.*violates check.*violates check.*1$'
check "P09 Apple's, Mozilla's and Microsoft's addresses are accepted" \
  "$(for e in https://web.push.apple.com/r62 https://updates.push.services.mozilla.com/wpush/v2/r62 https://wns2-par02p.notify.windows.com/w/r62; do set_on "$e" >/dev/null; done; as_pg "select count(*) from ops.phone_alert_device")" '^4$'
check "P10 malformed device keys are refused" \
  "$(as_role service_role "select api.phone_alerts_set('$E1', 'short', '$AUTH', true)"; as_role service_role "select api.phone_alerts_set('$E1', '$K2', null, true)")" \
  'violates check constraint.*null value'
check "P11 switching off keeps the row and drops it from the list" \
  "$(as_role service_role "select api.phone_alerts_set('$E1', null, null, false) -> 'devices' ? '$HASH'"; as_pg "select disabled_at is not null from ops.phone_alert_device where endpoint = '$E1'")" '^f.t$'
check "P12 switching on again clears the off mark" "$(set_on "$E1" >/dev/null; as_pg "select disabled_at is null from ops.phone_alert_device where endpoint = '$E1'")" '^t$'
check "P13 a phone switched on for an earlier signing key isn't listed as on" \
  "$(as_role job_writer "update ops.phone_alert_key set public_key = '$K2'"; as_role service_role "select api.phone_alerts_admin() ->> 'devices'")" '^\[\]$'
check "P14 the sender can switch a phone off but can't add one, change its address or delete" \
  "$(as_role job_writer "update ops.phone_alert_device set disabled_at = now() where endpoint = '$E1' returning 'off'";
     as_role job_writer "insert into ops.phone_alert_device (endpoint, p256dh, auth, public_key) values ('https://fcm.googleapis.com/x', '$K1', '$AUTH', '$K1')";
     as_role job_writer "update ops.phone_alert_device set endpoint = 'https://fcm.googleapis.com/y'"; as_role job_writer "delete from ops.phone_alert_device")" \
  '^off.*permission denied.*permission denied.*permission denied'
check "P15 a notice is recorded once and can't be removed" \
  "$(for i in 1 2; do as_role job_writer "insert into ops.phone_alert_sent (notice_id, sent) values ('r62', true)"; done; as_role job_writer "delete from ops.phone_alert_sent")" \
  'duplicate key.*permission denied'

as_pg "truncate ops.phone_alert_key, ops.phone_alert_device, ops.phone_alert_sent" >/dev/null
echo "passed $pass, failed $fail"
