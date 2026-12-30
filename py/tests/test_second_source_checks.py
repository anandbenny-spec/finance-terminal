"""Warning checks against a second stored source (#675): each must speak when the thing it guards is broken, and never
block a load. The quarters-against-year and rupee checks are tested beside their tasks."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from ft.equity import metrics as mx
from ft.jobs.tasks.equity_metrics import EquityMetrics, Fetched
from ft.jobs.tasks.equity_us_metrics import UsMetrics

END = date(2026, 3, 31)


def fin(i: int, kind: str, end: date, basis: str = "consolidated", **values) -> mx.Fin:
    return mx.Fin(i, basis, kind, None, end, {k: Decimal(v) for k, v in values.items()}, {}, "ind_as")


def dividend(ex: date, dps: str | None) -> mx.Action:
    return mx.Action(f"x-dividend-{ex.isoformat()}", "dividend", ex, Decimal(dps) if dps else None)


def bonus(ex: date, status: str = "applied") -> mx.Action:
    return mx.Action(f"x-bonus-{ex.isoformat()}", "bonus", ex, factor=Decimal("0.5"), status=status)


def data(actions, *, paid: str = "-10000", shares: str = "1000", fins=None) -> mx.Data:
    fins = fins or [fin(1, "quarter", date(2025, 6, 30), shares_outstanding=shares),
                    fin(2, "year", END, dividends_paid=paid)]
    return mx.Data(mx.Company(1, "x", "operating"), fins, actions=list(actions))


def test_declared_dividends_times_shares_are_set_against_the_cash_paid():
    got = mx.dividends_against_cash(data([dividend(date(2025, 8, 1), "4"), dividend(date(2026, 2, 1), "6")]))
    assert got == (END, Decimal(1))
    # a share count ten times too small (Bajaj Finserv's shape) shows as a tenth of the cash
    assert mx.dividends_against_cash(data([dividend(date(2025, 8, 1), "10")], shares="100"))[1] == Decimal("0.1")


def test_only_the_year_s_dividends_count_and_a_bonus_before_the_ex_date_doubles_the_shares():
    outside = [dividend(date(2025, 3, 31), "99"), dividend(date(2026, 4, 1), "99")]
    assert mx.dividends_against_cash(data([*outside, dividend(date(2025, 8, 1), "10")]))[1] == 1
    got = mx.dividends_against_cash(data([bonus(date(2025, 7, 15)), dividend(date(2025, 8, 1), "5")]))
    assert got[1] == 1


def test_nothing_is_compared_where_a_piece_is_missing():
    paid = dividend(date(2025, 8, 1), "10")
    assert mx.dividends_against_cash(data([paid], paid="0")) is None                        # no dividends paid line
    assert mx.dividends_against_cash(data([])) is None                                      # none on record
    assert mx.dividends_against_cash(data([dividend(date(2025, 8, 1), None)])) is None      # an amount not read
    assert mx.dividends_against_cash(data([bonus(date(2025, 7, 15), "held"), paid])) is None
    assert mx.dividends_against_cash(data([paid], fins=[fin(2, "year", END, dividends_paid="-10000")])) is None


def test_the_task_names_the_companies_25_percent_or_more_apart_and_never_blocks():
    f = Fetched(companies={i: mx.Company(i, f"co-{i}", "operating") for i in (1, 2)}, values={1: [], 2: []},
                dividends={1: (END, Decimal("1.25")), 2: (END, Decimal("0.74"))})
    c = next(c for c in EquityMetrics().checks(None, f, 1) if c.name == "dividends_paid")
    assert (c.passed, c.blocking) == (False, False)
    assert c.detail.endswith("(1 of 2): co-2 2026-03-31") and "co-1" not in c.detail
    f.dividends = {1: (END, Decimal("1.0"))}
    assert next(c for c in EquityMetrics().checks(None, f, 1) if c.name == "dividends_paid").passed
    assert "dividends_paid" not in [c.name for c in UsMetrics().checks(None, f, 1)]


def test_the_standalone_cash_line_is_used_because_the_consolidated_one_pays_minorities_too():
    fins = [fin(1, "quarter", date(2025, 6, 30), shares_outstanding="1000"),
            fin(2, "year", END, dividends_paid="-90000"), fin(3, "year", END, "standalone", dividends_paid="-10000")]
    assert mx.dividends_against_cash(data([dividend(date(2025, 8, 1), "10")], fins=fins))[1] == 1


def test_a_count_from_a_filing_with_an_impossible_face_value_is_not_used():
    """Titan's standalone June 2025 filing says a face value of 89, so 1 crore shares."""
    fins = [fin(1, "quarter", date(2025, 3, 31), shares_outstanding="1000", face_value="1"),
            fin(2, "quarter", date(2025, 6, 30), shares_outstanding="10", face_value="89"),
            fin(3, "year", END, dividends_paid="-10000")]
    assert mx.dividends_against_cash(data([dividend(date(2025, 8, 1), "10")], fins=fins))[1] == 1
