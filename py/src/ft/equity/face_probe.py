"""Temporary (not merged): every Dow filing since the window's start through the balance-sheet step and its load check.
The log shows names and counts only: no figure is printed."""
from __future__ import annotations

import json
import re
import time
from collections import Counter

from ft.equity import edgar, face
from ft.equity import us_universe as us
from ft.jobs.fetch import HttpClient
from ft.jobs.tasks.equity_us_filings import companyfacts_url, document_url


def main() -> int:
    cfg, tags, rules = us.load_us_config(), edgar.load_tags(), face.load_rules()
    ua, http, counts = us.sec_user_agent(), HttpClient(), Counter()

    def get(url):
        for wait in (5, 20, 60, 0):
            r = http.get(url, headers={"User-Agent": ua}, stats=counts)
            if r.status < 500:
                break
            time.sleep(wait)
        if r.status == 404:
            raise face.FaceError("HTTP 404")
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status}")
        return r.body

    total = Counter()
    for c in (c for c in cfg.companies if c.ticker == "PG"):
        docs = [(k, json.loads(get(companyfacts_url(k)))) for k in (c.cik, *c.predecessor_ciks)]
        stmts = edgar.Statements(docs, tags, c.ticker)
        for fl in sorted(stmts.filings.values(), key=lambda f_: (f_.filed, f_.accn)):
            if fl.period_end is None or fl.period_end < tags.start:
                continue
            built = stmts.build(fl)
            row = next((r for r in built.rows if r.period_kind == "instant"), None) if built else None
            if row is None or not any(k in row.values for k in ("total_assets", "cash", *face.DEBT)):
                continue
            total["filings"] += 1
            base = document_url(fl.cik, fl.accn, "")
            try:
                sheet = face.parse(get(base + face.balance_report(get(base + "FilingSummary.xml"))))
                if sheet.end != fl.period_end:
                    raise face.FaceError(f"the sheet's latest column is {sheet.end}")
            except face.FaceError as e:
                total["unread sheet"] += 1
                print(f"UNREAD {c.ticker} {fl.period_end} {fl.form}: {e}")
                continue
            if c.ticker == "PG" and str(fl.period_end) == "2020-06-30":
                name = face.balance_report(get(base + "FilingSummary.xml"))
                body = get(base + name).decode("utf-8", "replace")
                print("PGPAGE", base + name, "filed cash present", row.values.get("cash") is not None,
                      "cash refs", sorted(set(re.findall(r"defref_([A-Za-z0-9-]+_[A-Za-z0-9]*Cash[A-Za-z0-9]*)", body))),
                      "captions", body.count("Cash and cash equivalents"), "rows", body.count("<tr"),
                      "tables", body.count("<table"))
            face.apply(row.values, row.tags, sheet, rules, c.ticker)
            held = [k for k in ("cash", *face.DEBT) if str(row.tags.get(k) or "").startswith("held")]
            for k in held:
                total["held"] += 1
                print(f"HELD {c.ticker} {fl.period_end} {fl.form} {k}: {re.sub(r'[0-9]{3,}', '#', row.tags[k])[:200]}")
                if k == "cash":
                    print("   all " + " | ".join(f"{face.key(ln)} {'v' if ln.value is not None else 'blank'} "
                          f"'{re.sub(r'[0-9]+', '#', ln.caption)[:40]}'" for ln in sheet.lines[:8]))
                    print("   filedcash", row.values.get("cash") is None, "end", sheet.end)
                    print("   cashlines " + " | ".join(f"{face.key(ln)} [{ln.axis}] '{re.sub(r'[0-9]+', '#', ln.caption)[:70]}'"
                          for ln in sheet.lines if ln.value is not None and re.search("cash", ln.caption + ln.tag, re.IGNORECASE))[:500])
            for problem in face.check(sheet, row.values):
                columns = ("cash",) if problem.startswith("cash") else face.DEBT
                if any(str(row.tags.get(c) or "").startswith("held") for c in columns):
                    continue
                total["check fails"] += 1
                print(f"CHECK {c.ticker} {fl.period_end} {fl.form}: {problem}")
                words = [f"{face.key(ln)} [{ln.axis}] '{re.sub(r'[0-9]+', '#', ln.caption)[:60]}'" for ln in sheet.lines
                         if ln.value and re.search(r"cash|debt|borrow|payable|bank", ln.caption, re.IGNORECASE)]
                print("      " + " | ".join(words)[:700])
    print("TOTAL", dict(total))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
