"""Market cap, P/B and EV on every share issued (#679, RC-5 of Plan 09; #672 section 1): the newest shareholding filing's
total, which counts the shares an employee trust holds. P/E, the DCF, the betas and implied ROE keep the results filing's
count. The rows are made up in the shape of filings on dev (named in each test; read 30 Dec 2026)."""
from datetime import date
from decimal import Decimal

import pytest
from test_equity_share_basis import rights
from test_equity_share_sources import BOTH, END, T, holding, quarter, rows, split, values

from ft.equity import assemble
from ft.equity import metrics as mx
from ft.equity.snapshot import build
from ft.jobs.tasks.equity_metrics import EquityMetrics, Fetched

D = date
CAP, PB, PE, EV = (("market_cap", "market", T), ("pb", "market", T), ("pe_ttm", "market", T), ("ev", "market", T))
FULL_KEYS = ("market_cap", "pb", "ev", "ev_ebit_ttm", "ev_sales_ttm")


def last(shares: str = "900", **more) -> mx.Fin:
    """A results filing that leaves out a trust's 100 shares: its count and its EPS are both on 900."""
    return quarter(4, END, shares, true=more.pop("true", shares), **more)


def held(v: dict, reason: str) -> None:
    for key in FULL_KEYS:
        assert (v[(key, "market", T)].value, v[(key, "market", T)].held) == (None, reason), key


def test_market_cap_pb_and_ev_count_a_trust_s_shares_and_pe_does_not():
    """Mahindra & Mahindra: 1,118 million shares in the results, 1,244 million in the shareholding filing."""
    sheet = mx.Fin(5, "consolidated", "instant", None, END, {
        k: Decimal(x) for k, x in (("total_equity", 2000), ("equity_owners", 2000), ("borrowings_current", 100),
                                   ("borrowings_noncurrent", 200), ("cash", 50), ("nci", 0))}, {}, "ind_as")
    year = mx.Fin(6, "consolidated", "year", D(2025, 4, 1), END, {"cfo": Decimal(1)}, {}, "ind_as")   # for the lease check
    fins = [*rows(last(), "900")[:-1], sheet, year]
    v, old = values(fins, [holding("1000")]), values(fins)                  # old: no shareholding filing, as before #679
    assert v[("shares_today", "market", T)].value == 900
    assert (old[CAP].value, v[CAP].value) == (72_000, 80_000)
    assert v[PE].value == old[PE].value is not None                         # price over EPS, both without the trust
    assert (old[PB].value, v[PB].value) == (36, 40)
    assert (old[EV].value, v[EV].value) == (72_250, 80_250)
    src = v[CAP].inputs["shares_source"]
    assert (src["kind"], src["document_id"], src["as_of"], src["agrees_with"]) == ("shareholding", 50, "2026-03-31", ["results", "eps"])
    assert v[CAP].inputs["label"] == mx.FULL_LABEL + "2026-03-31"
    assert old[CAP].inputs["shares_source"] == {"kind": "results"} and "label" not in old[CAP].inputs


def test_the_newest_filing_up_to_the_price_date_is_used_and_a_revision_replaces_it():
    """Jio Financial filed a pattern dated 30 October 2026 after an allotment, a month after the quarter's."""
    hs = [holding("1000"), holding("1040", D(2026, 4, 20), 51), holding("1090", D(2026, 5, 10), 52)]   # the last: after T
    assert values(rows(quarter(4, END, "1000")), hs)[CAP].value == 80 * 1040
    revised = [holding("1000", END, 60, D(2026, 4, 25)), holding("950", END, 61, D(2026, 4, 5))]
    assert values(rows(quarter(4, END, "1000")), revised)[CAP].value == 80_000


def test_a_split_since_the_shareholding_filing_scales_its_count_and_one_under_review_holds_it():
    act = split(D(2026, 4, 10))
    v = values(rows(last(), "900"), [holding("1000")], [act])
    assert v[CAP].value == 160_000 and v[CAP].inputs["shares_source"]["factors"][0]["event"] == act.slug
    # a filing dated after the split already carries it
    assert values(rows(last(), "900"), [holding("2000", D(2026, 4, 20))], [act])[CAP].value == 160_000
    held(values(rows(last(), "900"), [holding("1000")], [split(D(2026, 4, 10), status="held")]),
         "A corporate action since the last filing is under review.")


def test_a_results_count_already_on_a_bonus_s_basis_no_longer_doubles_the_market_cap():
    """The older gap on #674: a 1:1 bonus between the period end and the filing, whose count and EPS already carry it. The
    results count is scaled twice (4,000 for 2,000); market cap is held instead, because neither source agrees."""
    v = values(rows(quarter(4, END, "2000", true="2000"), "1000"), [holding("1000")], [split(D(2026, 4, 10))])
    held(v, mx.FULL_HELD)


def test_a_shareholding_count_that_neither_source_supports_is_held_never_replaced():
    """BSE's stored patterns from September 2021 to September 2024 are 8 to 15 times too low."""
    v = values(rows(quarter(4, END, "1000")), [holding("100")])
    held(v, mx.FULL_HELD)
    assert v[PE].value is not None
    for total, why in (("1176", None), ("1177", mx.FULL_HELD), ("991", None), ("990", mx.BEHIND_HELD),
                       ("870", mx.BEHIND_HELD), ("869", mx.FULL_HELD)):
        assert values(rows(quarter(4, END, "1000")), [holding(total)])[CAP].held == why, total


def test_shares_issued_after_the_shareholding_filing_hold_the_market_cap():
    """The review of #710: a December pattern of 1,000 shares, a merger or a placement in February, March results with 1,120.
    Inside the 15%, so the market cap was 11% too low."""
    more, december = rows(last("1120"), "1120"), [holding("1000", D(2025, 12, 31))]
    held(values(more, december), mx.BEHIND_HELD)
    held(values(more, december, [mx.Action("x-merger", "merger", D(2026, 2, 10))]), mx.BEHIND_HELD)
    # a trust's shares hide the gap: 1,000 with 100 in a trust, then 108 more, so the results show 1,008
    hidden, merger = rows(last("1008"), "1008"), D(2026, 2, 10)
    held(values(hidden, december, [mx.Action("x-merger", "merger", merger)]), mx.BEHIND_HELD)
    held(values(hidden, december, breaks=[mx.Break("merger", merger, "m")]), mx.BEHIND_HELD)
    assert values(more, [*december, holding("1130", END, 51)])[CAP].value == 80 * 1130          # March's pattern arrives


def test_a_results_count_misfiled_too_high_does_not_hold_it():
    v = values(rows(quarter(4, END, "5000"), "5000"), [holding("1000")])
    assert v[CAP].value == 80_000 and v[CAP].inputs["shares_source"]["agrees_with"] == ["eps"]


def test_a_pattern_after_a_buyback_may_be_smaller():
    assert values(rows(last("1000"), "1000"), [holding("950", D(2026, 4, 20))])[CAP].value == 80 * 950


def test_a_small_bonus_on_the_wrong_side_of_the_shareholding_filing_is_held():
    """A 1:10 bonus on 10 April: 1,100 shares. It fits inside the 15%, so each wrong basis has to be seen another way."""
    act, r = split(D(2026, 4, 10), "0.9090909090909091"), rows(last("1000"), "1000")
    assert values(r, [holding("1000")], [act])[CAP].value == 80 * 1100
    held(values(r, [holding("1100")], [act]), mx.COUNTED_HELD)                              # March's, filed after the bonus
    held(values(r, [holding("1000", D(2026, 4, 10))], [act]), mx.BEHIND_HELD)               # dated the ex-date, not yet on it
    assert values(r, [holding("1100", D(2026, 4, 10))], [act])[CAP].value == 80 * 1100


def test_a_misfiled_results_count_gives_the_market_cap_back_when_eps_agrees():
    """Bajaj Finserv, June and September 2026: paid-up capital and face value swapped. The shareholding filing and EPS agree,
    so market cap and P/B show; P/E stays held with the results count."""
    v = values(rows(quarter(4, END, "10"), "10"), [holding("1000")])
    assert v[CAP].value == 80_000 and v[PB].value is not None
    assert v[CAP].inputs["shares_source"]["agrees_with"] == ["eps"]
    assert v[PE].held == BOTH
    held(values(rows(quarter(4, END, "10", eps=""), "10"), [holding("1000")]), mx.FULL_HELD)     # nothing vouches for it


def test_a_shareholding_filing_too_old_is_not_used_and_the_company_is_named():
    fresh, old = END.toordinal() - mx.HOLDING_DAYS, END.toordinal() - mx.HOLDING_DAYS - 1
    assert values(rows(last(), "900"), [holding("1000", D.fromordinal(fresh))])[CAP].value == 80_000
    v = values(rows(last(), "900"), [holding("1000", D.fromordinal(old))])
    assert v[CAP].value == 72_000 and v[CAP].inputs["shares_source"] == {"kind": "results"}
    f = Fetched(companies={1: mx.Company(1, "x", "operating")}, values={1: list(v.values())}, catalogue={k[0] for k in v})
    task = EquityMetrics()
    c = next(c for c in task.checks(None, f, 0) if c.name == "cap_on_results_count")
    assert not c.passed and not c.blocking and "x" in c.detail


# ---------------------------------------------------------------------------------------------- partly paid shares
def test_partly_paid_shares_hold_the_full_count_until_the_calls_are_paid():
    """Adani Enterprises, December 2025: the pattern counts every rights share, paid-up capital only the part paid (5.4%
    apart). Bharti Airtel's stood 5% apart from 2021 to December 2025. A gap with no rights issue is a trust's."""
    right = rights(D(2026, 1, 5))
    for paid, ok in (("946", False), ("989", False), ("991", True), ("1000", True)):
        v = values(rows(last(paid)), [holding("1000")], [right])
        if ok:
            assert v[CAP].value == 80_000, paid
        else:
            held(v, mx.PARTLY_PAID_HELD)
            assert v[PE].value is not None
    assert values(rows(last("946")), [holding("1000")])[CAP].value == 80_000


def test_the_partly_paid_test_is_made_at_the_period_end_so_a_later_allotment_passes():
    """Adani Enterprises, July 2026: 1,302 million in both filings at June, 1,354 million a week later."""
    hs = [holding("1000"), holding("1040", D(2026, 4, 20), 51)]
    assert values(rows(last("1000")), hs, [rights(D(2026, 1, 5))])[CAP].value == 80 * 1040
    held(values(rows(last("1000")), hs[1:], [rights(D(2026, 4, 1)), rights(D(2026, 1, 5))]), mx.RIGHTS_HELD)


def test_a_rights_issue_just_before_the_period_end_still_holds_every_figure():
    v = values(rows(last()), [holding("1000")], [rights(D(2026, 3, 1))])
    held(v, mx.RIGHTS_HELD)
    assert v[PE].held == mx.RIGHTS_HELD


# ---------------------------------------------------------------------------------------------- who keeps the results count
def stored(v: dict) -> dict:
    return {(k, x.basis, kind, end): (x.value, x.held, x.inputs) for (k, kind, end), x in v.items()}


def test_the_dcf_betas_and_implied_roe_read_the_results_count():
    both, old = (values(rows(last(), "900"), h) for h in ([holding("1000")], []))
    for key in (CAP, PB):
        row = (both[key].value, both[key].held, both[key].inputs)
        assert mx.on_results_count(row)[:2] == (old[key].value, None), key
    s = assemble.Stored(mx.Company(1, "x", "operating"), "IN", "INR", [], stored(both), [])
    got = assemble._stored(s, "market_cap", "none", "market", T, "money", "src", "missing")
    assert got.value == 72_000 and got.held is None


@pytest.mark.parametrize("hs, r, f", [
    ([holding("100")], None, quarter(4, END, "1000")),                                     # the full count alone is held
    ([holding("1000")], BOTH, quarter(4, END, "10")),                                      # the results count alone is held
])
def test_a_hold_on_one_count_never_moves_to_the_other(hs, r, f):
    v = values(rows(f, str(f.values["shares_outstanding"])), hs)
    for key in (CAP, PB):
        value, why, _ = mx.on_results_count((v[key].value, v[key].held, v[key].inputs))
        assert (value is None, why) == (r is not None, r), key
    assert v[CAP].inputs["price"]["close"] == "80"                          # the close the model pages read stays


def test_a_row_without_the_second_basis_is_read_as_it_is():
    for row in ((Decimal(5), None, {}), (None, "why", None)):
        assert mx.on_results_count(row) is row


def test_the_snapshot_note_names_the_shareholding_filing():
    v = values(rows(last(), "900"), [holding("1000")])
    out = build("operating", T, stored(v), {}, None, None, None)
    assert out.notes["market_cap"]["label"] == mx.FULL_LABEL + "2026-03-31" and out.values["market_cap"] == 80_000

