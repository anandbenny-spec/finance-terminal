#!/bin/bash
# Tests for 0066 (core.chunk.tsv filled by trigger; company call transcripts not word-indexed). Run after the other
# scripts on the same fresh database. Every check's rows are loaded inside a transaction that is never committed.
H="-h ${PGHOST:-localhost} -p ${PGPORT:-5432} -d ${PGDATABASE:-ft} -X -A -t -q"
pass=0; fail=0
check() { if [[ "$2" =~ $3 ]]; then echo "PASS  $1"; pass=$((pass+1)); else echo "FAIL  $1"; echo "      got: $2"; fail=$((fail+1)); fi; }
Q() { psql $H -U postgres -v ON_ERROR_STOP=1 -c "$1" 2>&1; }

# One call transcript and one policy statement, each with one chunk, inserted as the job does (as job_writer).
FIX="
create temp table t66 (kind text, id bigint) on commit drop;
grant all on t66 to job_writer;
with d as (
  insert into core.document (entity_id, source_id, doc_type, external_key, title, published_at, text_sha256, char_count, source_url)
  select d.entity_id, d.source_id, k.kind, 't66-' || k.kind, 't', now(), sha256('inflation outlook'::bytea), 17, 'https://example.org/t66'
  from (select entity_id, source_id from core.document limit 1) d, (values ('call_transcript'), ('fomc_statement')) k(kind)
  returning doc_type, id)
insert into t66 select doc_type, id from d;
set local role job_writer;
insert into core.chunk (document_id, chunk_no, char_start, char_end, body) select id, 0, 0, 17, 'inflation outlook' from t66;
reset role"
T() { Q "begin; $FIX; $1"; }
tsvs="select string_agg(t.kind || '=' || coalesce(c.tsv::text, 'null'), ' ' order by t.kind) from t66 t join core.chunk c on c.document_id = t.id"

check "a call's chunk has no word index; a statement's has" "$(T "$tsvs")" \
  "^call_transcript=null fomc_statement='inflat':1 'outlook':2$"
check "writing tsv by hand cannot index a call" \
  "$(T "update core.chunk set tsv = to_tsvector('english', 'x') where document_id in (select id from t66); $tsvs")" \
  "^call_transcript=null fomc_statement='inflat':1"
check "changing a body re-indexes a statement only" \
  "$(T "update core.chunk set body = 'growth in prices', char_end = 16 where document_id in (select id from t66); $tsvs")" \
  "^call_transcript=null fomc_statement='growth':1 'price':3$"
check "no stored call chunk is indexed, and no other chunk lost its index" \
  "$(Q "select count(*) from core.chunk c join core.document d on d.id = c.document_id where (c.tsv is null) <> (d.doc_type = 'call_transcript')")" '^0$'
check "keyword search still has its index" \
  "$(Q "select count(*) from pg_indexes where schemaname = 'core' and tablename = 'chunk' and indexname = 'chunk_tsv'")" '^1$'
check "visitors cannot run the helper" \
  "$(Q "select has_function_privilege('anon', 'core.chunk_tsv(bigint,text)', 'execute') or has_function_privilege('sql_reader', 'core.chunk_tsv(bigint,text)', 'execute')")" '^f$'

echo "0066: passed $pass, failed $fail"
[ $fail -eq 0 ]
