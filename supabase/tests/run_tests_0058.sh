#!/bin/bash
# FQ-01: run against the throwaway database built by run_all.sh only (never a hosted project).
# All fixtures and policy/family changes are rolled back. Report assertions, not row contents.
H="-h ${PGHOST:-localhost} -p ${PGPORT:-5432} -d ${PGDATABASE:-ft} -X -A -t -q"
OUT=$(psql $H -U postgres -v ON_ERROR_STOP=1 -f "$(dirname "$0")/test_0058_valuation_publication.sql" 2>&1)
rc=$?
echo "$OUT"
pass=$(echo "$OUT" | grep -c '^PASS ')
fail=$(echo "$OUT" | grep -c '^FAIL ')
if [ "$rc" -ne 0 ]; then fail=$((fail+1)); fi
echo "passed $pass, failed $fail"
[ "$fail" -eq 0 ] && [ "$pass" -gt 0 ]
