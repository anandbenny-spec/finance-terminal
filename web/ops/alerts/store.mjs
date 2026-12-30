// The sender's database side, over psql as `job_writer` (the same login and client the keep-alive workflow uses). Values go in as
// one quoted JSON literal. A failure says which step failed and never psql's own words: run
// logs are public and libpq can echo part of a connection string.
import { spawn } from "node:child_process";

function run(url, step, sql, value) {
  return new Promise((resolve, reject) => {
    const args = [url, "--no-psqlrc", "--quiet", "--tuples-only", "--no-align", "--set", "ON_ERROR_STOP=1"];
    const child = spawn("psql", args, { stdio: ["pipe", "pipe", "ignore"], timeout: 60_000 });
    let out = "";
    child.stdout.setEncoding("utf8").on("data", (d) => (out += d));
    child.stdin.on("error", () => {});
    child.on("error", () => reject(Error(`${step}: psql did not start`)));
    child.on("close", (code) => (code === 0 ? resolve(out.trim()) : reject(Error(`${step}: psql exit ${code}`))));
    // JSON as one single-quoted literal: standard_conforming_strings is on, so only the quote needs doubling.
    child.stdin.end(value === undefined ? sql : sql.replace(":value", () => `'${JSON.stringify(value).replaceAll("'", "''")}'::jsonb`));
  });
}

export function store(url) {
  return {
    async read() {
      return JSON.parse(await run(url, "read", `
        select jsonb_build_object(
          'handled', coalesce((select jsonb_agg(notice_id) from ops.phone_alert_sent), '[]'),
          'devices', coalesce((select jsonb_agg(jsonb_build_object('id', id, 'endpoint', endpoint, 'p256dh', p256dh, 'auth', auth, 'publicKey', public_key))
                                 from ops.phone_alert_device where disabled_at is null), '[]'),
          'alerts', coalesce((select jsonb_agg(jsonb_build_object('id', a.id, 'task', t.description, 'message', a.message) order by a.id)
                                from ops.alert a left join ops.task t on t.key = a.task_key
                               where a.resolved_at is null and a.severity = 'error'), '[]'));`));
    },
    publishKey: (publicKey) => run(url, "publish key", `
      insert into ops.phone_alert_key (public_key) select v ->> 0 from (select :value v) x
      on conflict (only_one) do update set public_key = excluded.public_key, updated_at = now()
        where ops.phone_alert_key.public_key <> excluded.public_key;`, [publicKey]),
    handled: (ids, sent) => ids.length === 0 ? Promise.resolve() : run(url, "record", `
      insert into ops.phone_alert_sent (notice_id, sent) select jsonb_array_elements_text(v -> 'ids'), (v ->> 'sent')::boolean from (select :value v) x
      on conflict (notice_id) do nothing;`, { ids, sent }),
    device: (id, state) => run(url, "device", `
      update ops.phone_alert_device d
         set disabled_at = case when v ->> 'state' = 'gone' then now() else d.disabled_at end,
             last_sent_at = case when v ->> 'state' = 'sent' then now() else d.last_sent_at end
        from (select :value v) x where d.id = (v ->> 'id')::bigint;`, { id, state }),
  };
}
