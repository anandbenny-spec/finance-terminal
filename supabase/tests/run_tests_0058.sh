#!/bin/bash
# Tests for 0058 as #620's reader and worker use it (23 Dec 2026). Run after the other scripts on the same fresh database.
# The page's stored expiry is its clock deadline plus the 2-hour grace (web/lib/calls-delivery/grace.mjs), so these check the
# half the database holds: a page is served inside that time and not after it, and a changed revision, a closed gate or a
# suppressed source withdraws it at once however much of the grace is left. They also pin what the reader's login may see: not the
# base tables, which is why the grace is the worker's to write. One transaction, rolled back.
H="-h ${PGHOST:-localhost} -p ${PGPORT:-5432} -d ${PGDATABASE:-ft} -X -A -t -q"
pass=0; fail=0
check() { if [[ "$2" == "$3" ]]; then echo "PASS  $1"; pass=$((pass+1)); else echo "FAIL  $1"; echo "      got: $2"; fail=$((fail+1)); fi; }

# <label>|<pages the reader is served for this build>
SEEN() { echo "set local role calls_artifact_reader; select '$1|' || count(*) from calls_delivery.current_response where build_id = 'b58'; reset role;"; }
# installs a page for the revisions as they stand, expiring at <interval> from now, as publish() does
PAGE() { echo "delete from calls_delivery.manifest where build_id = 'b58';
  insert into calls_delivery.manifest (build_id, scope, revision, shared_revision, company_exists, render_token, valid_until)
    select 'b58', 't58-co', r.revision, s.revision, true, 1, now() + interval '$1'
    from calls_delivery.revision r, calls_delivery.revision s where r.scope = 't58-co' and s.scope = '@shared';
  insert into calls_delivery.response (build_id, scope, path, variant, digest, body)
    values ('b58', 't58-co', '/companies/t58-co/calls', 'html', repeat('a', 64), 'x');"; }
# <label>|<denied or allowed> for one statement as one role
TRY() { echo "savepoint s; do \$\$ begin set local role $2; execute \$q\$$3\$q\$; raise notice '$1|allowed'; exception when insufficient_privilege then raise notice '$1|denied'; end \$\$; rollback to savepoint s;"; }
# the invalidation trigger moves a revision once per transaction, so the tests age the rows they depend on
AGE="update calls_delivery.revision set changed_xid = '1'::xid8 where scope in ('t58-co', '@shared', '@earnings');"

OUT="$(psql $H -U postgres -v ON_ERROR_STOP=1 2>&1 <<SQL
begin;
insert into core.entity (kind, slug, name, market, currency, is_published) values ('company', 't58-co', 'T58 Ltd', 'IN', 'INR', true);
insert into equity.company (entity_id) select id from core.entity where slug = 't58-co';
$(PAGE '1 hour 59 minutes')
$(SEEN inside)
$(PAGE '-1 second')
$(SEEN after)
$(PAGE '2 hours')
$AGE
update core.entity set name = 'T58 Limited' where slug = 't58-co';
$(SEEN data)
$(PAGE '2 hours')
$(SEEN reinstalled)
$AGE
update core.source set is_suppressed = not is_suppressed where key = 'nse';
$(SEEN source)
$(PAGE '2 hours')
$AGE
update core.field_policy set status = case status when 'hidden' then 'labelled' else 'hidden' end where field_key = 'ai.guidance_extraction';
$(SEEN gate)
$(PAGE '2 hours')
$(TRY reader-manifest calls_artifact_reader 'select 1 from calls_delivery.manifest')
$(TRY reader-response calls_artifact_reader 'select 1 from calls_delivery.response')
$(TRY reader-revision calls_artifact_reader 'select revision from calls_delivery.revision')
$(TRY reader-scope calls_artifact_reader 'select scope from calls_delivery.revision')
$(TRY reader-extend calls_artifact_reader "insert into calls_delivery.manifest (build_id, scope, revision, shared_revision, company_exists, render_token, valid_until)
  select build_id, scope, revision, shared_revision, company_exists, render_token, valid_until from calls_delivery.current_manifest")
$(TRY worker-extend calls_artifact_worker "update calls_delivery.manifest set valid_until = now() + interval '9 hours'")
$(TRY worker-revision calls_artifact_worker 'update calls_delivery.revision set revision = 1')
$(TRY anon calls_artifact_reader 'select 1 from core.event')
rollback;
SQL
)"
got() { echo "$OUT" | sed -n "s/^.*\\b$1|//p" | head -1; }
check "a page past its deadline and inside its grace is still served" "$(got inside)" 1
check "a page is withdrawn when its grace ends" "$(got after)" 0
check "changed data withdraws the page at once, whatever grace is left" "$(got data)" 0
check "a page prepared for the new revision is served" "$(got reinstalled)" 1
check "a source's suppression withdraws the page at once" "$(got source)" 0
check "a gate's change withdraws the page at once" "$(got gate)" 0
check "the reader can't read the manifest table, so it never sees an expired page" "$(got reader-manifest)" denied
check "the reader can't read the response table" "$(got reader-response)" denied
check "the reader can't read revisions" "$(got reader-revision)" denied
check "the reader can tell which scopes exist" "$(got reader-scope)" allowed
check "the reader can't write a page" "$(got reader-extend)" denied
check "the worker can't lengthen an installed page's life" "$(got worker-extend)" denied
check "the worker can't move a revision" "$(got worker-revision)" denied
check "the reader can't read source data" "$(got anon)" denied
[ "$fail" -eq 0 ] || echo "$OUT" | grep -E 'ERROR' | head -3
echo "passed $pass, failed $fail"
