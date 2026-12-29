-- 0062: phone alerts to the admin's own phone (Brief §8, ideas row 1; Anand, 30 Dec 2026: "Only my phone").
--
-- Why: the bell in the top bar works only while the site is open. The `alerts` workflow (web/ops/alerts/) sends the same
-- notices to the phone through the browser's push service, plus problems with the site. Visitors can't switch it on: the switch
-- is on /admin, and the two functions below run only for `service_role` (0016's and 0055's pattern), after /api/admin/* has
-- verified the admin's token.
--
-- What it adds: three `ops` tables and two functions. No existing table, column, policy, view, setting or grant changes.
--
--  * ops.phone_alert_key: the public half of the signing key (one row), written by the sender. The private half is only a
--    GitHub secret. The admin page needs the public half to switch a phone on.
--  * ops.phone_alert_device: one row per phone or browser switched on. An address is unguessable and lets its holder send
--    (only with the signing key), so it is never shown again: the admin page gets its SHA-256. Switching off sets
--    `disabled_at`; nothing is deleted. The address must be a known push service's, so the sender can't be pointed elsewhere.
--  * ops.phone_alert_sent: the id of every notice handled, so each is sent once.

create table ops.phone_alert_key (
  only_one   boolean     primary key default true check (only_one),
  public_key text        not null check (public_key ~ '^[A-Za-z0-9_-]{87}$'),
  updated_at timestamptz not null default now()
);
comment on table ops.phone_alert_key is 'Phone alerts: the public half of the signing key, written by the sender. The private half is a GitHub secret, never stored here.';

create table ops.phone_alert_device (
  id            bigint generated always as identity primary key,
  endpoint      text        not null unique check (length(endpoint) <= 2000 and endpoint ~
                  '^https://(fcm\.googleapis\.com|([a-z0-9-]+\.)*push\.apple\.com|([a-z0-9-]+\.)*push\.services\.mozilla\.com|([a-z0-9-]+\.)*notify\.windows\.com)/'),
  p256dh        text        not null check (p256dh ~ '^[A-Za-z0-9_-]{87}$'),   -- the device's public key, 65 bytes
  auth          text        not null check (auth ~ '^[A-Za-z0-9_-]{22}$'),     -- the device's 16-byte secret
  public_key    text        not null check (public_key ~ '^[A-Za-z0-9_-]{87}$'), -- the signing key it was switched on for
  created_at    timestamptz not null default now(),
  disabled_at   timestamptz,
  last_sent_at  timestamptz
);
comment on table ops.phone_alert_device is 'Phone alerts: the admin''s own phones or browsers. Never exposed: the admin page sees a SHA-256 of the address only.';

create table ops.phone_alert_sent (
  notice_id text        primary key check (length(notice_id) between 1 and 200),
  sent      boolean     not null,                          -- false: marked as handled without a message
  at        timestamptz not null default now()
);
comment on table ops.phone_alert_sent is 'Phone alerts: every notice handled, so each is sent once. sent = false marks one that was already old when its group was first read, or that had no phone to go to.';

alter table ops.phone_alert_key    enable row level security;
alter table ops.phone_alert_device enable row level security;
alter table ops.phone_alert_sent   enable row level security;
create policy job_writer_all on ops.phone_alert_key    for all to job_writer using (true) with check (true);
create policy job_writer_all on ops.phone_alert_device for all to job_writer using (true) with check (true);
create policy job_writer_all on ops.phone_alert_sent   for all to job_writer using (true) with check (true);
revoke all on ops.phone_alert_key, ops.phone_alert_device, ops.phone_alert_sent from public, anon, authenticated, service_role;
grant select, insert, update on ops.phone_alert_key to job_writer;
grant select on ops.phone_alert_device to job_writer;
grant update (disabled_at, last_sent_at) on ops.phone_alert_device to job_writer;    -- only the admin switches a phone on
grant select, insert on ops.phone_alert_sent to job_writer;

create function api.phone_alerts_admin()
returns jsonb
language sql stable security definer
set search_path = pg_catalog, ops
as $$
  select jsonb_build_object(
    'public_key', (select k.public_key from ops.phone_alert_key k),
    'devices', coalesce((select jsonb_agg(encode(sha256(convert_to(d.endpoint, 'UTF8')), 'hex') order by d.id)
                           from ops.phone_alert_device d join ops.phone_alert_key k using (public_key)
                          where d.disabled_at is null), '[]'::jsonb));
$$;

create function api.phone_alerts_set(p_endpoint text, p_p256dh text, p_auth text, p_on boolean)
returns jsonb
language plpgsql volatile security definer
set search_path = pg_catalog, ops
as $$
declare
  k text;
begin
  if p_endpoint is null or p_on is null then
    raise exception 'phone_alerts_set: an address and true or false are required' using errcode = '22023';
  end if;
  if not p_on then
    update ops.phone_alert_device d set disabled_at = now() where d.endpoint = p_endpoint and d.disabled_at is null;
    return api.phone_alerts_admin();
  end if;
  select public_key into k from ops.phone_alert_key;
  if k is null then
    raise exception 'phone_alerts_set: the sender has not published its key' using errcode = '55000';
  end if;
  insert into ops.phone_alert_device (endpoint, p256dh, auth, public_key) values (p_endpoint, p_p256dh, p_auth, k)
  on conflict (endpoint) do update
    set p256dh = excluded.p256dh, auth = excluded.auth, public_key = excluded.public_key, disabled_at = null;
  return api.phone_alerts_admin();
end;
$$;

revoke execute on function api.phone_alerts_admin()                          from public, anon, authenticated;
revoke execute on function api.phone_alerts_set(text, text, text, boolean)   from public, anon, authenticated;
grant  execute on function api.phone_alerts_admin()                          to service_role;
grant  execute on function api.phone_alerts_set(text, text, text, boolean)   to service_role;
comment on function api.phone_alerts_admin() is
  'Phone alerts: the public signing key and a SHA-256 of each switched-on phone''s address, for the admin page. service_role only.';
comment on function api.phone_alerts_set(text, text, text, boolean) is
  'Phone alerts: switches one phone on or off for the admin. service_role only.';
