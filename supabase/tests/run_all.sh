#!/bin/bash
# Builds a fresh test database (Supabase's roles mimicked), applies every migration in order, loads the
# fixture and runs every test script. Needs Postgres 15+ with pgvector 0.7+ and trust auth for the test
# roles (CI uses the pgvector/pgvector image; locally, any throwaway cluster).
# Usage: PGHOST=... PGPORT=... supabase/tests/run_all.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
export PGDATABASE=${PGDATABASE:-ft}
export PGTZ=UTC   # CI's database and dev's are in UTC: a test that needs another zone must say so, here as there (#676)
P="psql -h ${PGHOST:-localhost} -p ${PGPORT:-5432} -U postgres -v ON_ERROR_STOP=1 -q"
$P -d postgres -c "drop database if exists $PGDATABASE" -c "create database $PGDATABASE" >/dev/null || exit 1
$P -d postgres -c "drop database if exists ${PGDATABASE}_pre0023" >/dev/null 2>&1   # run_tests_0023.sh's before/after copy, if a run died
for r in pooler_admin anon authenticated service_role authenticator job_writer sql_reader semantic_owner retrieval_owner calls_artifact_reader calls_artifact_worker; do
  $P -d postgres -c "drop role if exists $r" >/dev/null 2>&1
done
$P -d $PGDATABASE -f "$HERE/mock_supabase_roles.sql" || exit 1
for f in "$HERE"/../migrations/*.sql; do
  $P -d $PGDATABASE -f "$f" 2>&1 | grep -v NOTICE
  [ "${PIPESTATUS[0]}" -eq 0 ] || { echo "migration failed: $f"; exit 1; }
done
$P -d $PGDATABASE -f "$HERE/test_fixture.sql" || exit 1
status=0
for t in run_tests.sh run_tests_ai.sh run_tests_review_01.sh run_tests_0012.sh run_tests_0013.sh run_tests_0014.sh run_tests_0015.sh run_tests_0016.sh run_tests_0017.sh run_tests_0018.sh run_tests_0019.sh run_tests_0020.sh run_tests_0021.sh \
         run_tests_0023.sh run_tests_0024.sh run_tests_0025.sh run_tests_0026.sh run_tests_0027.sh run_tests_0028.sh run_tests_0029.sh run_tests_0030.sh run_tests_0031.sh run_tests_0032.sh run_tests_0033.sh run_tests_0034.sh run_tests_0035.sh run_tests_0036.sh run_tests_0037.sh run_tests_0038.sh run_tests_0039.sh run_tests_0040.sh run_tests_0041.sh \
         run_tests_0042.sh run_tests_0043.sh run_tests_0044.sh run_tests_0045.sh run_tests_0046.sh run_tests_0047.sh run_tests_0048.sh run_tests_0049.sh run_tests_0050.sh run_tests_0051.sh run_tests_0052.sh run_tests_0053.sh run_tests_0054.sh run_tests_0055.sh run_tests_0056.sh run_tests_0057.sh run_tests_0058.sh run_tests_0059.sh run_tests_0060.sh run_tests_0061.sh run_tests_0062.sh run_tests_0063.sh run_tests_0064.sh run_tests_0065.sh run_tests_0066.sh run_tests_0068.sh run_tests_0069.sh run_tests_0070.sh run_tests_0071.sh run_tests_0072.sh run_tests_0073.sh \
         run_tests_suppression.sh; do
  out=$(bash "$HERE/$t"); echo "$out"
  echo "$out" | grep -q "failed 0$" || status=1
done
exit $status
