-- #620: ordinary data updates keep the last Calls page for at most 2 hours while its replacement is prepared
-- (Anand, 23 Dec 2026). Gates, source suppressions, withdrawn publications and corrections still remove it at once.
--
-- 0058 withdrew a page on any change to what it depends on, and every daily and weekly load changes something: the job
-- runner writes core.task_freshness after each task, and prices and observations arrive each weekday. So each load
-- withdrew every page. This splits changes by kind, not by table (Anand's choice, 23 Dec 2026): `removes()` below says
-- which is which, and anything it doesn't recognise removes the page at once.
--
-- `revision` still moves on every change, so the worker's queue and its check before publishing are unchanged: a page is
-- installed only if nothing at all moved while it was prepared. Only what the reader may still serve has changed.

-- The newest revision that was a withdrawal. A page prepared before it is never served.
alter table calls_delivery.revision
  add column withdrawn bigint not null default 1,
  add column withdrawn_xid xid8 not null default pg_current_xact_id();
update calls_delivery.revision set withdrawn = revision where withdrawn <> revision;
alter table calls_delivery.revision add constraint withdrawn_within_revision check (withdrawn between 1 and revision);

-- When each revision began. The page prepared at revision N was superseded when N + 1 began, whatever came after, so
-- later changes can't lengthen its 2 hours. Rows older than that are dropped as a scope moves on: a page whose row is
-- missing is not served.
create table calls_delivery.change (
  scope      text not null,
  revision   bigint not null,
  changed_at timestamptz not null default clock_timestamp(),
  primary key (scope, revision)
);
-- Read through the views below and written by the trigger, all as the owner. No other role has a policy or a grant.
alter table calls_delivery.change enable row level security;
revoke all on calls_delivery.change from public;

create function calls_delivery.invalidate(scopes text[], removes boolean) returns void
language sql set search_path = pg_catalog as $$
  -- Once per transaction and scope, and once more if a withdrawal follows an ordinary change in the same transaction.
  with moved as (
    insert into calls_delivery.revision as r (scope)
    select distinct key from unnest(scopes) as key where key is not null order by key
    on conflict (scope) do update
      set revision = r.revision + 1, changed_at = clock_timestamp(), changed_xid = pg_current_xact_id(),
          withdrawn = case when removes then r.revision + 1 else r.withdrawn end,
          withdrawn_xid = case when removes then pg_current_xact_id() else r.withdrawn_xid end
      where r.changed_xid <> pg_current_xact_id()
         or (removes and r.withdrawn_xid <> pg_current_xact_id())
    returning r.scope, r.revision
  ), dropped as (
    delete from calls_delivery.change c using moved m
    where c.scope = m.scope and c.changed_at < clock_timestamp() - interval '3 hours'
  )
  insert into calls_delivery.change (scope, revision) select scope, revision from moved;
$$;
revoke all on function calls_delivery.invalidate(text[], boolean) from public;

-- 0058's form, for a call by hand: a withdrawal.
create or replace function calls_delivery.invalidate(scopes text[]) returns void
language sql set search_path = pg_catalog as $$
  select calls_delivery.invalidate(scopes, true);
$$;

-- Whether one changed row takes away or corrects something a page may be showing (true: remove the page at once), or only
-- adds to it (false: keep it while its replacement is prepared). Checked against what the daily and weekly tasks write.
create function calls_delivery.removes(relation text, before_row jsonb, after_row jsonb) returns boolean
language plpgsql immutable set search_path = pg_catalog as $$
declare
  changed text[];
begin
  if relation in ('core.field_policy', 'core.source') then return true; end if;
  if relation <> all (array[
    'core.entity', 'core.event', 'core.document', 'core.chunk', 'core.doc_type', 'core.ai_output', 'core.ai_citation',
    'core.task_freshness', 'core.series', 'core.observation', 'core.event_reaction', 'policy.meeting', 'equity.company',
    'equity.peer_group', 'equity.index_membership', 'equity.price_daily', 'equity.corporate_action',
    'equity.adjustment_factor', 'equity.filing', 'equity.earnings_call', 'equity.guidance', 'equity.stated_figure',
    'equity.guidance_outcome', 'equity.transcript_page', 'equity.call_remarks_change', 'equity.call_tone']) then
    return true;
  end if;
  if after_row is null then return true; end if;                                      -- deleted

  -- A published version that replaces another corrects it, however it was published.
  if relation = 'core.document' and after_row->>'supersedes_id' is not null and (after_row->>'is_published')::boolean then
    return true;
  end if;
  if before_row is null then                                                          -- new
    -- A held factor says the prices before it can't be compared: that holds figures back.
    return relation = 'equity.adjustment_factor' and after_row->>'status' is distinct from 'applied';
  end if;

  -- Bookkeeping, or a row no visitor could see before this change.
  if relation = 'core.task_freshness' then return false; end if;
  if relation = 'core.ai_output' and before_row->>'status' <> 'published' then return false; end if;
  if relation in ('core.entity', 'core.event', 'core.document', 'core.series')
    and not (before_row->>'is_published')::boolean then return false; end if;

  changed := array(select a.key from jsonb_each(after_row) a
                   where a.value is distinct from before_row->a.key and a.key <> 'updated_at');
  -- What a score was worked out from: no page or view shows these. A new call rewrites a company's older targets this way.
  if relation = 'equity.guidance_outcome' then
    changed := array(select key from unnest(changed) as key where key <> all (array['inputs', 'map_version', 'rule_version']));
  end if;
  -- A pending target that is scored, or still pending on newer figures.
  if relation = 'equity.guidance_outcome' and before_row->>'outcome' = 'pending'
    and after_row->>'outcome' in ('pending', 'delivered', 'missed') then
    return not changed <@ array['outcome', 'relation', 'actual', 'base', 'reason', 'inputs', 'counted'];
  end if;
  return exists (
    select 1 from unnest(changed) as key
    where not coalesce(
      -- never shown: which run or parser wrote the row
      key in ('task_run_id', 'extracted_at', 'chunked_at', 'extractor_version', 'parser_version', 'parse_note', 'analysis_version')
      -- an empty field filled in, where that only adds. A field not named here removes the page: filling `duplicate_of`,
      -- `held_reason` or `status_reason` hides something
      or (before_row->key = 'null'::jsonb and case relation
            when 'core.entity' then key = 'short_name'
            when 'core.event' then key in ('ends_on', 'occurs_at', 'source_id', 'source_url')
            when 'core.document' then key = 'published_at'
            when 'policy.meeting' then key in ('meeting_no', 'has_press_conference', 'minutes_due_on')
            when 'equity.company' then key in ('isin', 'nse_symbol', 'bse_code', 'nse_industry', 'peer_group_key',
              'listed_on', 'ticker', 'cik')
            when 'equity.corporate_action' then key = 'record_date'
            when 'equity.filing' then key in ('event_id', 'fy_start', 'fy_end', 'audited', 'filed_at', 'filing_date')
            when 'equity.earnings_call' then key in ('results_event_id', 'call_date', 'call_date_source', 'filing_url',
              'filing_key', 'transcript_document_id', 'cover_letter_document_id', 'company_url', 'words',
              'unknown_role_share', 'guidance_targets')
            when 'equity.guidance' then key = 'forecast_series_id'
            else false end)
      -- a step forward
      or (key = 'is_published' and (after_row->>key)::boolean)
      or (relation = 'core.event' and key = 'status' and (before_row->>key, after_row->>key) in (
            ('scheduled', 'held'), ('announced', 'effective'), ('on_company_website', 'stored'), ('unreadable', 'stored')))
      or (relation = 'equity.filing' and key = 'parse_status' and before_row->>key = 'pending' and after_row->>key = 'parsed')
      -- a call stored without its transcript has now been given one, by another route
      or (relation = 'equity.earnings_call' and key = 'route' and before_row->'transcript_document_id' = 'null'::jsonb
          and after_row->>'transcript_document_id' is not null),
      false));
end $$;
revoke all on function calls_delivery.removes(text, jsonb, jsonb) from public;

-- 0058's trigger function with three additions, each naming `removes`. Which pages a change reaches is unchanged.
create or replace function calls_delivery.changed() returns trigger
language plpgsql security definer set search_path = pg_catalog as $$
declare
  before_row jsonb;
  after_row jsonb;
  row_data jsonb;
  company_ids integer[] := '{}';
  scopes text[] := '{}';
  keys text[] := '{}';
  list_changed boolean := false;
  shared_changed boolean := false;
  row_id bigint;
  company_id integer;
  removes boolean;
begin
  if tg_op <> 'INSERT' then before_row := to_jsonb(old); end if;
  if tg_op <> 'DELETE' then after_row := to_jsonb(new); end if;
  -- Jobs can refresh bookkeeping without changing any displayed data.
  if before_row - 'updated_at' is not distinct from after_row - 'updated_at' then return null; end if;
  removes := calls_delivery.removes(tg_table_schema || '.' || tg_table_name, before_row, after_row);
  -- A call linked to a transcript that isn't published yet: the public views hide the call until it is. `removes()` sees
  -- only the row, so this is asked here.
  if tg_table_schema || '.' || tg_table_name = 'equity.earnings_call' and tg_op = 'UPDATE'
    and before_row->'transcript_document_id' is distinct from after_row->'transcript_document_id'
    and exists (select 1 from core.document d
                where d.id = (after_row->>'transcript_document_id')::bigint and not d.is_published) then
    removes := true;
  end if;

  foreach row_data in array array[before_row, after_row] loop
    continue when row_data is null;
    company_id := (row_data->>'entity_id')::integer;
    row_id := (row_data->>'id')::bigint;

    case tg_argv[0]
    when 'gate' then
      shared_changed := shared_changed or row_data->>'field_key' in (
        'ai.call_summary', 'ai.guidance_extraction', 'ai.call_tone', 'equity.guidance_outcome',
        'equity.guidance_hit_rate', 'equity.remarks_change', 'equity.results_move',
        'equity.peer_group', 'site.guided_tour');
    when 'source' then
      -- Source RLS extends through citations, prior calls, index reactions and
      -- the shared shell. Use the shared revision for a visibility change.
      shared_changed := (before_row->'is_suppressed', before_row->'key', before_row->'attribution')
        is distinct from (after_row->'is_suppressed', after_row->'key', after_row->'attribution');
    when 'shared' then
      shared_changed := true;
    when 'entity' then
      if row_data->>'kind' = 'company' then
        keys := array_append(keys, row_data->>'slug');
        list_changed := true;
      elsif row_data->>'kind' in ('index', 'central_bank') then
        shared_changed := true;
      end if;
    when 'company', 'call', 'header' then
      company_ids := array_append(company_ids, company_id);
      list_changed := list_changed or tg_argv[0] <> 'header';
    when 'peer' then
      company_ids := company_ids || array(
        select c.entity_id from equity.company c where c.peer_group_key = row_data->>'key');
    when 'event' then
      if row_data->>'event_type' in ('earnings_call', 'results_filing', 'corporate_action') then
        company_ids := array_append(company_ids, company_id);
        list_changed := list_changed or row_data->>'event_type' = 'earnings_call';
      elsif row_data->>'event_type' = 'policy_meeting' then
        shared_changed := true;
      end if;
      company_ids := company_ids || array(select calls_delivery.owners(row_id, null, null));
    when 'document', 'document_child' then
      if tg_argv[0] = 'document' then
        if row_data->>'doc_type' in ('call_transcript', 'call_cover_letter') then
          company_ids := array_append(company_ids, company_id);
        end if;
        company_ids := company_ids || array(select calls_delivery.owners(null, row_id, null));
      else
        company_ids := company_ids || array(
          select calls_delivery.owners(null, (row_data->>'document_id')::bigint, null));
      end if;
      list_changed := list_changed or cardinality(company_ids) > 0;
    when 'ai_output' then
      if row_data->>'task' in ('call_summary', 'guidance_extraction', 'call_tone') then
        company_ids := array_append(company_ids, company_id) || array(
          select calls_delivery.owners((row_data->>'event_id')::bigint, (row_data->>'document_id')::bigint, row_id));
        list_changed := true;
      end if;
    when 'citation' then
      company_ids := company_ids || array(
        select calls_delivery.owners(null, null, (row_data->>'ai_output_id')::bigint));
    when 'corporate_action' then
      company_ids := company_ids || array(
        select entity_id from core.event where id = (row_data->>'event_id')::bigint);
    when 'event_child' then
      company_ids := array_append(company_ids, company_id) || array(
        select calls_delivery.owners((row_data->>'event_id')::bigint, null, null));
    when 'reaction' then
      -- Calls shows the moves around results filings only. The weekly load also moves every ongoing rate cycle's row.
      removes := removes and not exists (
        select 1 from core.event e where e.id = (row_data->>'event_id')::bigint
          and e.event_type in ('policy_meeting', 'rate_cycle'));
      company_ids := array_append(company_ids, company_id);
      if company_id is null then
        company_ids := company_ids || array(
          select e.entity_id from core.event e where e.id = (row_data->>'event_id')::bigint and e.event_type = 'results_filing');
      end if;
    when 'outcome' then
      company_ids := company_ids || array(
        select g.entity_id from equity.guidance g where g.id = (row_data->>'guidance_id')::bigint);
    end case;
  end loop;

  if tg_argv[0] = 'gate' and (before_row->'field_key', before_row->'status', before_row->'label')
    is not distinct from (after_row->'field_key', after_row->'status', after_row->'label') then
    return null;
  end if;
  -- With this gate open, the guidance page includes aggregate hit rates.
  if cardinality(company_ids) > 0 and tg_argv[0] in ('call', 'event', 'ai_output', 'document', 'outcome')
    and exists (select 1 from core.field_policy
                where field_key = 'equity.guidance_hit_rate' and status in ('shown','labelled')) then
    shared_changed := true;
  end if;

  scopes := keys || array(select e.slug from core.entity e where e.kind = 'company' and e.id = any(company_ids));
  if list_changed then scopes := array_append(scopes, '@earnings'); end if;
  if shared_changed then scopes := array_append(scopes, '@shared'); end if;
  if cardinality(scopes) > 0 then perform calls_delivery.invalidate(scopes, removes); end if;
  return null;
end $$;

-- A truncate fires no row trigger, and it takes rows away from every page at once: all of them are withdrawn.
create function calls_delivery.truncated() returns trigger
language plpgsql security definer set search_path = pg_catalog as $$
begin
  perform calls_delivery.invalidate(array['@shared'], true);
  return null;
end $$;
revoke all on function calls_delivery.truncated() from public;

do $$
declare
  watched regclass;
begin
  for watched in select tgrelid::regclass from pg_trigger where tgname = 'calls_revision' and not tgisinternal loop
    execute format('create trigger calls_truncate after truncate on %s
                    for each statement execute function calls_delivery.truncated()', watched);
  end loop;
end $$;

-- Every prepared page and when it stops being served: its own expiry (the clock deadline plus the worker's grace), or
-- 2 hours after the first change it lacks if that is sooner. A withdrawn page, or one whose change row is missing, never is.
create view calls_delivery.page_state as
select m.*,
       m.revision <> own.revision or m.shared_revision <> shared.revision
         or coalesce(m.discovery_revision <> list.revision, false) as superseded,
       case when m.revision < own.withdrawn or m.shared_revision < shared.withdrawn
              or coalesce(m.discovery_revision < list.withdrawn, false) then '-infinity'::timestamptz
            else least(m.valid_until,
              case when m.revision <> own.revision then coalesce(c1.changed_at + interval '2 hours', '-infinity') end,
              case when m.shared_revision <> shared.revision then coalesce(c2.changed_at + interval '2 hours', '-infinity') end,
              case when m.discovery_revision <> list.revision then coalesce(c3.changed_at + interval '2 hours', '-infinity') end)
       end as serve_until
from calls_delivery.manifest m
join calls_delivery.revision own on own.scope = m.scope
join calls_delivery.revision shared on shared.scope = '@shared'
join calls_delivery.revision list on list.scope = '@earnings'
left join calls_delivery.change c1 on c1.scope = m.scope and c1.revision = m.revision + 1
left join calls_delivery.change c2 on c2.scope = '@shared' and c2.revision = m.shared_revision + 1
left join calls_delivery.change c3 on c3.scope = '@earnings' and c3.revision = m.discovery_revision + 1;
grant select on calls_delivery.page_state to calls_artifact_worker;

-- The reader's view keeps its columns and grants; `valid_until` is now when the page stops being served. `current_response`
-- reads this view, so it follows.
create or replace view calls_delivery.current_manifest as
select build_id, scope, revision, shared_revision, discovery_revision, company_exists, render_token,
       serve_until as valid_until, completed_at, superseded
from calls_delivery.page_state
where serve_until > statement_timestamp();
