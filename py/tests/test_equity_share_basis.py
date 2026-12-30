"""The share basis of the market figures (Grok's audit 1 of main, 25 Dec 2026, findings 1 and 2; checked in the code
by Claude Opus 5.6): a rights issue less than 42 days before the period end of the filing the share count comes from,
or after it, and a split, bonus or consolidation on a dividend's own ex-date. Built from made-up rows (Airtel's share
counts are real), so no fixtures or database are needed."""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from test_equity_valuation import SETTINGS, company, market

from ft.equity import assemble
from ft.equity import metrics as mx
from ft.equity import us_inputs as ui
from ft.equity import us_metrics as um
from ft.equity.valuation import default_run

D = date
QUARTERS = [D(2025, 6, 30), D(2025, 9, 30), D(2025, 12, 31), D(2026, 3, 31)]
MARKET_KEYS = ("shares_today", "market_cap", "pe_ttm", "pb", "ev", "ev_ebit_ttm", "ev_sales_ttm")


def prices(last: date, close: str, n: int = 300) -> list[mx.Price]:
    """n weekday sessions up to `last`, all at `close`."""
    out, d = [], last
    while len(out) < n:
        if d.weekday() < 5:
            out.append(mx.Price(d, Decimal(close), Decimal(close), Decimal(10_000_000)))
        d -= timedelta(days=1)
    return out[::-1]


def quarter(i: int, end: date, shares: str = "1000") -> mx.Fin:
    vals = {"revenue": Decimal(4000), "pat": Decimal(100), "pat_owners": Decimal(100),
            "pbt_before_exceptional": Decimal(150), "finance_cost": Decimal(10), "other_income": Decimal(5),
            "shares_outstanding": Decimal(shares)}
    return mx.Fin(i, "consolidated", "quarter", mx.month_end(end, -2).replace(day=1), end, vals, {}, "ind_as")


def balance_sheet(i: int, end: date) -> mx.Fin:
    vals = {"total_equity": Decimal(2000), "equity_owners": Decimal(2000), "borrowings_current": Decimal(100),
            "borrowings_noncurrent": Decimal(200), "cash": Decimal(50)}
    return mx.Fin(i, "consolidated", "instant", None, end, vals, {}, "ind_as")


def india_rows(extra: tuple[mx.Fin, ...] = ()) -> list[mx.Fin]:
    return [quarter(i, e) for i, e in enumerate(QUARTERS, 1)] + [balance_sheet(5, QUARTERS[-1]), *extra]


def rights(ex: date, slug: str = "x") -> mx.Action:
    return mx.Action(f"{slug}-rights-{ex.isoformat()}", "rights", ex, factor=Decimal("0.9"), status="applied")


def india(rows, t: date, close: str, actions=()) -> dict[tuple, mx.Value]:
    d = mx.Data(mx.Company(1, "x", "operating"), list(rows), prices(t, close), list(actions), leases={})
    return {(v.key, v.period_kind, v.period_end): v for v in mx.compute(d, mx.Rules.load())}


# ---------------------------------------------------------------------------------------------- finding 1: rights
def test_a_rights_issue_after_the_filing_holds_the_share_count_and_every_figure_built_on_it():
    """1,000 shares filed for the quarter to 31 Mar 2026, a 1:1 rights issue ex on 15 Apr, a close of 80 on 30 Apr: the
    filing's count is out of date, so the market cap would read 80,000 against about 160,000. Held, never estimated."""
    t = D(2026, 4, 30)
    v = india(india_rows(), t, "80", [rights(D(2026, 4, 15))])
    for key in MARKET_KEYS:
        assert v[(key, "market", t)].value is None, key
        assert v[(key, "market", t)].held == mx.RIGHTS_HELD, key


def test_a_rights_issue_on_the_price_day_or_the_period_end_still_holds_the_count():
    t = D(2026, 4, 30)
    for ex in (t, QUARTERS[-1]):
        v = india(india_rows(), t, "80", [rights(ex)])
        assert v[("shares_today", "market", t)].held == mx.RIGHTS_HELD, ex


def test_a_filing_for_a_period_ending_42_days_after_the_rights_issue_gives_the_count_again():
    t = D(2026, 8, 14)
    rows = india_rows((quarter(6, D(2026, 6, 30), shares="2000"),))
    v = india(rows, t, "80", [rights(D(2026, 4, 15))])
    assert v[("shares_today", "market", t)].value == 2000
    assert v[("market_cap", "market", t)].value == 160_000


def test_a_rights_issue_42_days_before_the_period_end_or_after_the_price_day_changes_nothing():
    t = D(2026, 4, 30)
    for ex in (D(2026, 2, 17), D(2026, 5, 4)):              # 17 Feb is 42 days before the period end, 31 Mar
        v = india(india_rows(), t, "80", [rights(ex)])
        assert v[("shares_today", "market", t)].value == 1000, ex
        assert v[("market_cap", "market", t)].value == 80_000, ex
        assert v[("pe_ttm", "market", t)].value == mx.ratio(Decimal(80_000), Decimal(400)), ex


def airtel(upto: date) -> list[mx.Fin]:
    """Bharti Airtel's filed share counts around its 2021 rights issue (on dev, checked by Claude Opus 5.6, 26 Dec
    2026): 5,492.0 million for the quarters to 30 Jun and 30 Sep 2021, 5,590.0 million for 31 Dec 2021. The two
    earlier quarters repeat the first count, for the trailing twelve months; the other lines are made up."""
    filed = [(D(2020, 12, 31), "5492000000"), (D(2021, 3, 31), "5492000000"), (D(2021, 6, 30), "5492000000"),
             (D(2021, 9, 30), "5492000000"), (D(2021, 12, 31), "5590000000")]
    rows = [quarter(i, e, shares) for i, (e, shares) in enumerate(filed, 1) if e <= upto]
    return rows + [balance_sheet(9, upto)]


def test_airtel_2021_the_september_filing_still_has_the_count_from_before_the_rights_issue():
    """Ex-date 27 Sep 2021, three days before the September quarter ended: the new shares weren't allotted yet, so
    that filing carries the old count. Held until the December filing."""
    acts = [rights(D(2021, 9, 27), "airtel")]
    for t, upto in ((D(2021, 10, 20), D(2021, 6, 30)), (D(2021, 11, 15), D(2021, 9, 30))):
        v = india(airtel(upto), t, "700", acts)
        for key in MARKET_KEYS:
            assert v[(key, "market", t)].value is None, (t, key)
            assert v[(key, "market", t)].held == mx.RIGHTS_HELD, (t, key)
    t = D(2022, 2, 15)
    v = india(airtel(D(2021, 12, 31)), t, "700", acts)
    assert v[("shares_today", "market", t)].value == 5_590_000_000


def test_the_count_needs_a_period_ending_at_least_42_days_after_the_ex_date():
    t = D(2026, 4, 30)
    end = QUARTERS[-1]
    held = india(india_rows(), t, "80", [rights(end - timedelta(days=41))])
    assert held[("shares_today", "market", t)].held == mx.RIGHTS_HELD
    ok = india(india_rows(), t, "80", [rights(end - timedelta(days=42))])
    assert ok[("shares_today", "market", t)].value == 1000


def test_the_dcf_is_held_with_the_rights_sentence():
    """The DCF reads the stored share count and market cap (assemble), so a held count holds the model."""
    t = D(2026, 4, 30)
    vals = india(india_rows(), t, "80", [rights(D(2026, 4, 15))])
    s = assemble.Stored(mx.Company(1, "x", "operating"), "IN", "INR", india_rows())
    s.metrics = {(k, "none", "market", t): (vals[(k, "market", t)].value, vals[(k, "market", t)].held, {})
                 for k in ("shares_today", "market_cap")}
    c = assemble.company_inputs(s, t)
    assert c.shares.held == mx.RIGHTS_HELD and c.market_cap.held == mx.RIGHTS_HELD
    run = default_run(company(shares=c.shares, market_cap=c.market_cap), market(), SETTINGS)
    assert (run.status, run.reason) == ("not_applicable", mx.RIGHTS_HELD)


def test_a_dividend_before_a_rights_issue_holds_the_yield():
    """A rights issue at a discount changes what one share is worth, so a dividend paid before it isn't today's
    amount per share: the yield is held, not restated by an estimate."""
    t = D(2026, 6, 30)
    div = mx.Action("x-dividend-2026-02-02", "dividend", D(2026, 2, 2), dps=Decimal(10))
    v = india([], t, "100", [div, rights(D(2026, 4, 15))])
    assert v[("dividend_yield", "market", t)].held == mx.RIGHTS_DIVIDEND_HELD
    same_day = india([], t, "100", [div, rights(div.ex_date)])
    assert same_day[("dividend_yield", "market", t)].held == mx.RIGHTS_DIVIDEND_HELD
    before = india([], t, "100", [div, rights(D(2026, 1, 15))])            # already in the price the yield uses
    assert before[("dividend_yield", "market", t)].value == Decimal("0.1")


# ---------------------------------------------------------------------------------------------- the same, for the US
def us_rows(shares_end: date = QUARTERS[-1], cover: str = "2026-04-24") -> list[mx.Fin]:
    rows = []
    for i, q in enumerate(QUARTERS, 1):
        rows.append(mx.Fin(i, "consolidated", "quarter", mx.month_end(q, -2).replace(day=1), q,
                           {"revenue": Decimal(250), "operating_income": Decimal(50), "pbt": Decimal(50),
                            "tax": Decimal(10), "pat_owners": Decimal(40)}, {}, "us_gaap"))
    rows.append(mx.Fin(9, "consolidated", "instant", None, shares_end,
                       {"borrowings_noncurrent": Decimal(500), "total_equity": Decimal(900),
                        "equity_owners": Decimal(850), "cash": Decimal(200), "shares_outstanding": Decimal(1000)},
                       {"shares_outstanding": f"dei:EntityCommonStockSharesOutstanding (cover page, as of {cover})"},
                       "us_gaap"))
    return rows


def us(rows, t: date, actions=()) -> dict[tuple, mx.Value]:
    acts = list(actions)
    d = mx.Data(mx.Company(1, "us-x", "operating", 12), rows,
                [mx.Price(t - timedelta(days=366), Decimal(70), Decimal(70), None),
                 mx.Price(t, Decimal(80), Decimal(80), None)], acts, um.breaks(acts))
    return {(v.key, v.period_kind, v.period_end): v for v in um.compute(d)}


def test_a_us_rights_issue_after_the_filing_holds_the_market_figures():
    """The rule is the period end, not the cover page's date: the cover page can be dated after the ex-date and
    still predate the allotment of the new shares."""
    t = D(2026, 5, 15)
    for ex in (D(2026, 4, 10), D(2026, 5, 4)):                 # before and after the cover page (24 Apr)
        v = us(us_rows(), t, [rights(ex, "us-x")])
        for key in ("shares_today", "market_cap", "pe_ttm", "pb", "ev"):
            assert v[(key, "market", t)].held == mx.RIGHTS_HELD, (ex, key)
    ok = us(us_rows(), t)
    assert ok[("shares_today", "market", t)].value == 1000 and ok[("market_cap", "market", t)].value == 80_000
    s = assemble.Stored(mx.Company(1, "us-x", "operating", 12), "US", "USD", us_rows())
    held = us(us_rows(), t, [rights(D(2026, 4, 10), "us-x")])
    s.metrics = {(k, "none", "market", t): (None, held[(k, "market", t)].held, {})
                 for k in ("shares_today", "market_cap")}
    c = ui.company_inputs(s, t)
    assert c.shares.held == mx.RIGHTS_HELD and c.market_cap.held == mx.RIGHTS_HELD


def test_a_us_count_needs_a_period_ending_at_least_42_days_after_the_ex_date_too():
    t = D(2026, 5, 15)
    end = QUARTERS[-1]
    held = us(us_rows(), t, [rights(end - timedelta(days=41), "us-x")])
    assert held[("shares_today", "market", t)].held == mx.RIGHTS_HELD
    ok = us(us_rows(), t, [rights(end - timedelta(days=42), "us-x")])
    assert ok[("shares_today", "market", t)].value == 1000


# ---------------------------------------------------------------------------------------------- finding 2: same day
def test_a_bonus_on_the_dividend_s_own_ex_date_restates_it_per_today_s_share():
    """A dividend of 10 and a 1:1 bonus with the same ex-date, a close of 50: the dividend was declared on the shares
    before the bonus, so it is 5 per share today and the yield 0.10, not 0.20."""
    t = D(2026, 6, 30)
    ex = D(2026, 5, 4)
    acts = [mx.Action("x-dividend-2026-05-04", "dividend", ex, dps=Decimal(10)),
            mx.Action("x-bonus-2026-05-04", "bonus", ex, factor=Decimal("0.5"), status="applied")]
    y = india([], t, "50", acts)[("dividend_yield", "market", t)]
    assert y.value == Decimal("0.1")
    assert y.inputs["dividends"][0]["per_share_today"] == "5.0"
    assert [f["kind"] for f in y.inputs["dividends"][0]["factors"]] == ["bonus"]


def test_a_same_day_split_or_consolidation_counts_too_and_one_under_review_holds_the_yield():
    t = D(2026, 6, 30)
    ex = D(2026, 5, 4)
    div = mx.Action("x-dividend-2026-05-04", "dividend", ex, dps=Decimal(10))
    split = mx.Action("x-split-2026-05-04", "split", ex, factor=Decimal("0.2"), status="applied")
    assert india([], t, "50", [div, split])[("dividend_yield", "market", t)].value == Decimal("0.04")
    cons = replace(split, slug="x-consolidation-2026-05-04", kind="consolidation", factor=Decimal(10))
    assert india([], t, "500", [div, cons])[("dividend_yield", "market", t)].value == Decimal("0.2")
    review = replace(split, factor=None, status="held")
    assert india([], t, "50", [div, review])[("dividend_yield", "market", t)].held == \
        "A corporate action since a dividend is under review, so its amount per share today isn't known."


def test_a_bonus_the_day_before_the_dividend_is_already_in_its_amount():
    t = D(2026, 6, 30)
    acts = [mx.Action("x-bonus-2026-05-01", "bonus", D(2026, 5, 1), factor=Decimal("0.5"), status="applied"),
            mx.Action("x-dividend-2026-05-04", "dividend", D(2026, 5, 4), dps=Decimal(10))]
    assert india([], t, "50", acts)[("dividend_yield", "market", t)].value == Decimal("0.2")


def test_a_us_split_on_the_dividend_s_own_ex_date_holds_the_yield():
    """Yahoo's amounts are unscaled only for splits after the dividend's date (us_prices.parse_chart), so which share a
    same-day amount is per isn't known: held, for a split and a reverse split. A split on another day doesn't hold it,
    and India's same-day rule is unchanged (above)."""
    t = D(2026, 6, 30)
    ex = D(2026, 5, 4)
    div = mx.Action("us-x-dividend-2026-05-04", "dividend", ex, dps=Decimal(10))
    split = mx.Action("us-x-split-2026-05-04", "split", ex, factor=Decimal("0.2"), status="applied")
    cons = replace(split, slug="us-x-consolidation-2026-05-04", kind="consolidation", factor=Decimal(10))
    for same_day in (split, cons, replace(split, factor=None, status="held")):
        y = us(us_rows(), t, [div, same_day])[("dividend_yield", "market", t)]
        assert y.value is None, same_day
        assert y.held == um.SAME_DAY_SPLIT_HELD, same_day
    for ex_split in (ex - timedelta(days=1), ex + timedelta(days=1)):
        y = us(us_rows(), t, [div, replace(split, ex_date=ex_split)])[("dividend_yield", "market", t)]
        assert y.value is not None and y.held is None, ex_split
    old = replace(div, ex_date=D(2025, 5, 4))                            # outside the trailing year: not in the yield
    y = us(us_rows(), t, [old, replace(split, ex_date=old.ex_date), div])[("dividend_yield", "market", t)]
    assert y.value == Decimal("0.125")


def test_a_us_spin_off_after_a_dividend_holds_the_yield():
    """Honeywell, 29 Jun 2026: Yahoo's 1907:2000 "split" folds a spin-off and a 1-for-2 reverse split, so earlier
    dividends (1.19, per old share) summed against the new share's price gave 1.6%. Held, applied factor or not."""
    t = D(2026, 6, 30)
    div = mx.Action("us-x-dividend-2026-05-04", "dividend", D(2026, 5, 4), dps=Decimal(10))
    spin = mx.Action("us-x-other-2026-06-29", "other", D(2026, 6, 29), factor=None, status="held")
    for s_ in (spin, replace(spin, factor=Decimal("0.95"), status="applied"), replace(spin, ex_date=div.ex_date)):
        y = us(us_rows(), t, [div, s_])[("dividend_yield", "market", t)]
        assert y.value is None and y.held == um.SPIN_OFF_DIVIDEND_HELD, s_
    before = replace(spin, ex_date=D(2026, 5, 3))              # every dividend is already per the new share
    y = us(us_rows(), t, [div, before])[("dividend_yield", "market", t)]
    assert y.value == Decimal("0.125") and y.held is None


def test_the_share_count_still_takes_only_actions_after_the_filing_s_period_end():
    """Finding 2's fix is the dividend's alone: a bonus on the period end is already in the filed count."""
    t = D(2026, 4, 30)
    bonus = mx.Action("x-bonus-2026-03-31", "bonus", QUARTERS[-1], factor=Decimal("0.5"), status="applied")
    assert india(india_rows(), t, "80", [bonus])[("shares_today", "market", t)].value == 1000
