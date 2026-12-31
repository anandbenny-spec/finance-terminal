"""A look at the Dow 30's filed balance sheets from GitHub's runners (not merged: the load check replaces it).

For each ticker's latest 10-Q or 10-K: the balance sheet's cash and debt lines (element, members, caption) and which of
the loader's columns holds each value. The log shows names and yes/no answers only: no figure is printed.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from decimal import Decimal

from ft.equity import edgar, face
from ft.equity import us_universe as us
from ft.jobs.fetch import HttpClient
from ft.jobs.tasks.equity_us_filings import companyfacts_url, parse_recent

WORDS = re.compile(r"cash|debt|borrow|notes|loans? (and|payable)|commercial paper|financing", re.I)
COLUMNS = ("cash", "borrowings_current", "borrowings_noncurrent")
# figures reported as wrong or missing, in $ millions (the request of 31 Dec 2026), to find their elements
EXPECT = {"CAT": (4855, 8180, 32166), "GS": (92346, 352470), "JPM": (460160,), "AXP": (58538,), "TRV": (9813,),
          "CVX": (32803, 12804), "KO": (73, 4923)}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--tickers", default="CAT,GS,JPM,AXP,TRV,CVX,KO")
    p.add_argument("--history", action="store_true")
    a = p.parse_args(argv)
    cfg, tags = us.load_us_config(), edgar.load_tags()
    ua, http, counts = us.sec_user_agent(), HttpClient(), Counter()
    wanted = None if a.tickers.strip().upper() == "ALL" else {t.strip().upper() for t in a.tickers.split(",")}

    def get(url):
        r = http.get(url, headers={"User-Agent": ua}, stats=counts)
        if r.status != 200:
            raise RuntimeError(f"HTTP {r.status} for {url.rsplit('/', 1)[-1]}")
        return r.body

    failed = 0
    for c in cfg.companies:
        if wanted is not None and c.ticker not in wanted:
            continue
        try:
            listed = parse_recent(get(us.submissions_url(c.cik)))
            docs = [(k, json.loads(get(companyfacts_url(k)))) for k in (c.cik, *c.predecessor_ciks)]
            stmts = edgar.Statements(docs, tags, c.ticker)
            accn, meta = max(((k, v) for k, v in listed.items() if v.form in ("10-Q", "10-K") and k in stmts.filings),
                             key=lambda kv: (kv[1].report_date, kv[0]))
            built = stmts.build(stmts.filings[accn])
            row = next(r for r in built.rows if r.period_kind == "instant")
            base = f"https://www.sec.gov/Archives/edgar/data/{c.cik}/{accn.replace('-', '')}/"
            name = face.balance_report(get(base + "FilingSummary.xml"))
            sheet = face.parse(get(base + name))
        except Exception as e:      # one company's failure is reported, the rest go on
            failed += 1
            print(f"== {c.ticker}: FAILED {type(e).__name__}: {str(e)[:150]}")
            continue
        print(f"== {c.ticker} {meta.form} {meta.report_date} {accn} {name} sheet date {sheet.end}")
        rules = face.load_rules()
        for ln in sheet.lines:
            if ln.value is None or not (WORDS.search(ln.tag) or WORDS.search(ln.caption)):
                continue
            print(f"   {face.key(ln)} [{ln.axis}:{','.join(ln.members)}] '{re.sub(r'[0-9]+', '#', ln.caption)[:80]}'"
                  f"{' zero' if ln.value == 0 else ''}")
        print(f"   check on today's loader: {'; '.join(face.check(sheet, row.values)) or 'passes'}")
        new_values, new_tags = dict(row.values), dict(row.tags)
        face.apply(new_values, new_tags, sheet, rules, c.ticker)
        print(f"   check after the fix: {'; '.join(face.check(sheet, new_values)) or 'passes'}")
        got = face.debt(sheet, rules, c.ticker)
        if (f := face.cash(sheet, rules, row.values.get("cash"))) is not None:
            got["cash"] = f
        for k, f in got.items():
            before = row.values.get(k)
            verdict = ("same" if before == f.value else "was blank" if before is None else
                       "now blank" if f.value is None else "DIFFERS")
            print(f"   > {k}: {verdict}; {re.sub(r'[0-9]{3,}', '#', f.how)[:200]}")
        for i, x in enumerate(EXPECT.get(c.ticker, ())):
            have = [f.value for f in got.values()]
            seg = Decimal(x) * 10**6 in have or Decimal(x) * 10**6 in [ln.value for ln in sheet.lines]
            print(f"   expected#{i}: {'yes' if seg else 'NO'}")
        if c.ticker == "CAT":
            for k, v in (("borrowings_current", 4855 + 8180), ("borrowings_noncurrent", 32166)):
                print(f"   {k} equals the expected sum: {'yes' if k in got and got[k].value == v * 10**6 else 'NO'}")
        for fl in sorted(stmts.filings.values(), key=lambda f_: (f_.filed, f_.accn)):
            if not a.history or fl.period_end is None or fl.period_end < tags.start or fl.accn == accn:
                continue
            try:
                old = stmts.build(fl)
                prior = next((r for r in old.rows if r.period_kind == "instant"), None) if old else None
                if prior is None:
                    continue
                url = f"https://www.sec.gov/Archives/edgar/data/{fl.cik}/{fl.accn.replace('-', '')}/"
                page = face.parse(get(url + face.balance_report(get(url + "FilingSummary.xml"))))
            except Exception as e:
                print(f"   history {fl.period_end} {fl.form}: unread ({type(e).__name__}: {str(e)[:80]})")
                continue
            was = face.debt(page, rules, c.ticker)
            if (f := face.cash(page, rules, prior.values.get("cash"))) is not None:
                was["cash"] = f
            for k, f in was.items():
                before = prior.values.get(k)
                if before != f.value and not (k == "borrowings_total"):
                    verdict = "was blank" if before is None else "now blank" if f.value is None else "DIFFERS"
                    print(f"   history {fl.period_end} {fl.form} {k}: {verdict}; "
                          f"was {re.sub(r'[0-9]{3,}', '#', str(prior.tags.get(k) or ''))[:120]} | "
                          f"sheet {re.sub(r'[0-9]{3,}', '#', f.how)[:120]}"
                          f"{' | end differs' if page.end != fl.period_end else ''}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
