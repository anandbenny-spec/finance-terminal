"""Temporary read-only check (never merged): which Dow 30 company-facts files hold the stock pay and share rows.
Public SEC data only. No database, no storage. Prints tag names and counts."""
import collections, json, os, time, urllib.request
from datetime import date
from pathlib import Path

import yaml

GROUPS = {
    "sbc": ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"],
    "cash": ["PaymentsForRepurchaseOfCommonStock", "PaymentsForRepurchaseOfEquity"],
    "bought": ["StockRepurchasedDuringPeriodShares", "StockRepurchasedAndRetiredDuringPeriodShares",
               "TreasuryStockSharesAcquired", "TreasuryStockCommonSharesAcquired"],
    "issued": ["StockIssuedDuringPeriodSharesNewIssues", "StockIssuedDuringPeriodSharesShareBasedCompensation",
               "StockIssuedDuringPeriodSharesShareBasedCompensationGross",
               "StockIssuedDuringPeriodSharesTreasuryStockReissued", "TreasuryStockSharesReissued",
               "StockIssuedDuringPeriodSharesEmployeeStockPurchasePlans",
               "StockIssuedDuringPeriodSharesStockOptionsExercised",
               "StockIssuedDuringPeriodSharesRestrictedStockAwardNetOfForfeitures",
               "ShareBasedCompensationArrangementByShareBasedPaymentAwardOptionsExercisesInPeriod"],
}


def years(facts, tag):
    out = {}
    node = facts.get("us-gaap", {}).get(tag, {})
    for rows in node.get("units", {}).values():
        for r in rows:
            if "start" not in r or not r.get("form", "").startswith("10-K"):
                continue
            if 350 <= (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days <= 380:
                if r["end"] not in out or r["filed"] >= out[r["end"]][1]:
                    out[r["end"]] = (r["val"], r["filed"])
    return {k: v[0] for k, v in out.items()}


def main():
    cfg = yaml.safe_load((Path(__file__).parents[3] / "config/equity/us_companies.yaml").read_text())
    ua, lines, full = os.environ["SEC_USER_AGENT"], [], collections.defaultdict(list)
    for c in cfg["companies"]:
        req = urllib.request.Request(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c['cik']:010d}.json",
                                     headers={"User-Agent": ua})
        facts = json.load(urllib.request.urlopen(req, timeout=60))["facts"]
        time.sleep(0.3)
        ends = sorted(years(facts, "NetIncomeLoss") or years(facts, "ProfitLoss"))[-3:]
        parts = []
        for group, tags in GROUPS.items():
            found = {t: y for t in tags if (y := years(facts, t))}
            covered = [e for e in ends if any(e in y for y in found.values())]
            used = [f"{tags.index(t)}" for t, y in found.items() if any(e in y for e in ends)]
            parts.append(f"{group}={len(covered)}/{len(ends)}[{','.join(used)}]")
            if len(ends) == 3 and len(covered) == 3:
                full[group].append(c["ticker"])
        lines.append(f"{c['ticker']} {' '.join(parts)}")
        if c["ticker"] == "CRM":
            e = ends[-1]
            vals = {t: years(facts, t).get(e) for t in GROUPS["sbc"]}
            lines.append(f"CRM {e} sbc tags: {vals}")
            got = {t: [years(facts, t).get(x) for x in ends] for g in ("bought", "issued") for t in GROUPS[g]
                   if years(facts, t)}
            lines.append(f"CRM share rows {ends}: {got}")
    for i in range(0, len(lines), 8):
        print("::notice::" + "%0A".join(lines[i:i + 8]))
    both = set(full["sbc"]) & set(full["cash"])
    print(f"::notice::3 of 3 years: " + "; ".join(f"{g}={len(v)}" for g, v in full.items())
          + f"; sbc+cash={len(both)}; all four={len(both & set(full['bought']) & set(full['issued']))} "
          + str(sorted(both & set(full['bought']) & set(full['issued']))))


main()
