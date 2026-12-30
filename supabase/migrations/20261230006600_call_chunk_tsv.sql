-- 0066: company call transcripts are no longer word-indexed (Anand, 30 Dec 2026; lever (i) of the 22 Oct storage plan,
-- Arch 01 §5). The only user of core.chunk.tsv is semantic.search_chunks, and its only caller, the command bar, searches
-- the seven Fed and RBI document types, so the calls' words and their share of the GIN index were stored for nothing
-- (about 25 MB on dev). core.chunk.tsv stops being a generated column, because a generated column can't read the
-- document's type: a trigger fills it instead, and leaves it null for call_transcript.
-- The type change rewrites core.chunk once, which also gives the space back (it needs about the new table's size free
-- while it runs). To index calls again: change core.chunk_tsv and rewrite the column the same way.

create function core.chunk_tsv(doc bigint, body text) returns tsvector
language sql stable
set search_path = pg_catalog
as $$
  select case when exists (select 1 from core.document d where d.id = doc and d.doc_type = 'call_transcript')
              then null else to_tsvector('english'::regconfig, body) end
$$;
revoke all on function core.chunk_tsv(bigint, text) from public;
grant execute on function core.chunk_tsv(bigint, text) to job_writer;

alter table core.chunk alter column tsv drop expression;
alter table core.chunk alter column tsv type tsvector using core.chunk_tsv(document_id, body);

create function core.chunk_set_tsv() returns trigger
language plpgsql
set search_path = pg_catalog
as $$
begin
  new.tsv := core.chunk_tsv(new.document_id, new.body);
  return new;
end $$;
revoke all on function core.chunk_set_tsv() from public;

create trigger chunk_set_tsv before insert or update of document_id, body, tsv on core.chunk
  for each row execute function core.chunk_set_tsv();

comment on column core.chunk.tsv is
  'English word index of the body for semantic.search_chunks, set by trigger. Null for call_transcript, which nothing searches by word.';
