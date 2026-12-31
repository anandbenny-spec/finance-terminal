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
        if c.ticker in ("CVX", "JPM", "HON", "UNH", "WMT"):          # how the page is laid out: classes, no text
            from lxml import html as lh
            t = lh.fromstring(get(base + name)).xpath("//table[contains(@class,'report')]")[0]
            print("   title:", re.sub(r"[0-9]+", "#", t.xpath(".//tr[th]")[0].xpath("./th[1]")[0].text_content())[:120])
            for tr in t.xpath(".//tr[td]"):
                if any(w in tr.text_content() for w in ("Cash and", "Long-term debt", "Long-Term Debt", "Long-term Debt")):
                    print("   row classes:", [(td.get("class"), bool(td.text_content().strip()),
                                               len(td.xpath(".//table"))) for td in tr.xpath("./td")])
        have = {k: row.values.get(k) for k in COLUMNS}
        for k in COLUMNS:
            how = str(row.tags.get(k) or "")
            print(f"   built {k}: {'blank' if have[k] is None else 'has a value'}; tag: {re.sub(r'[0-9]{2,}', '#', how)}")
        for ln in sheet.lines:
            if not (WORDS.search(ln.tag) or WORDS.search(ln.caption)) or ln.value is None:
                continue
            cols = [k for k, v in have.items() if v == ln.value] or ["-"]
            hit = [i for i, x in enumerate(EXPECT.get(c.ticker, ())) if Decimal(x) * 10**6 == ln.value]
            print(f"   {ln.taxonomy}:{ln.tag} [{','.join(ln.members)}] '{re.sub(r'[0-9]+', '#', ln.caption)[:90]}'"
                  f" in={','.join(cols)}{f' expected#{hit}' if hit else ''}{' zero' if ln.value == 0 else ''}")
        found = {ln.value for ln in sheet.lines if ln.value is not None}
        for i, x in enumerate(EXPECT.get(c.ticker, ())):
            print(f"   expected#{i} on the face: {'yes' if Decimal(x) * 10**6 in found else 'NO'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
