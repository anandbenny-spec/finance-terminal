# Phone alerts

Sends the bell's notices (`lib/notices.ts`), plus problems with the site, to the admin's own phone while the site is closed
(Brief §8, ideas row 1; Anand, 30 Dec 2026). Run by `.github/workflows/alerts.yml`: after each daily, watch or weekly run, and
every three hours. Nothing is paid for: the phones' own push services carry the messages.

- **Sends:** a rate decision, minutes, a company's quarterly results, an open `error` alert on the health page, a failed
  scheduled run, and a site that didn't answer three times. Each once. More than three of a kind at once become one message.
- **Never sends:** anything from before its first run, or dated more than 14 days ago.
- **Who:** only devices switched on from `/admin` (admin login). Visitors have no switch.
- **Stored:** migration 0062 (`ops.phone_alert_*`). No table is shown to visitors.

## Setting it up (once)

1. `supabase db push` to dev, then production.
2. Make the signing key and copy it: `openssl ecparam -name prime256v1 -genkey -noout | pbcopy`. In GitHub, repository
   Settings, Secrets and variables, Actions: add the secret `ALERTS_SIGNING_KEY` and paste.
3. On the same page's Variables tab add `SITE_BROWSER_KEY`, the production publishable (anon) key. It is public by design.
4. Actions, `alerts`, Run workflow, target `production`. This publishes the key and marks everything old as handled.
5. On the phone open the site's `/admin`, log in and press "Switch on for this device". On an iPhone first add the site to
   the Home Screen (iOS 16.4 or later) and open it from there.

To check a phone: Actions, `alerts`, Run workflow, target `production`, tick "test". It sends one test message to every
switched-on phone and shows how many took it.

A run fails, and GitHub sends mail, only for something that needs attention: a missing or wrong setting, a read or send that
keeps failing after retries. A database with every connection taken is a warning; the next run does the work.

A new signing key makes every device show as off; switch it on again.
