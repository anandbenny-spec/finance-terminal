"""The IPO detail reader. Every name, ISIN and figure here is invented. Nothing in this file is an NSE row."""
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from ft.ipo import (
    Amount,
    Book,
    BookRow,
    Detail,
    IssueSize,
    number,
    parse_book,
    parse_detail,
    parse_issue_size,
)

IST = ZoneInfo("Asia/Kolkata")
D = Decimal

HEADER = {"srNo": "Sr.No.", "category": "Category", "noOfShareOffered": "No.of shares offered/reserved",
          "noOfSharesBid": "...", "noOfTotalMeant": "..."}


def cell(sr, category, offered, bid, times):
    return {"srNo": sr, "category": category, "noOfShareOffered": offered, "noOfSharesBid": bid,
            "noOfTotalMeant": times}


def book(rows, update="Updated as on 31-Oct-2025 19:00:00"):
    return {"updateTime": update, "dataList": rows}


def row(key, label, offered, bid, times, derived=False):
    return BookRow(key, label, None if offered is None else D(offered), None if bid is None else D(bid),
                   None if times is None else D(times), derived)


# The reply in the brief, with the issue-size sentence written out (the brief marks it with "..."). Every figure is
# round on purpose. bidDetails is noise the reader must ignore.
SIZE = ("Initial Public Offer of Fresh Issue aggregating up to Rs. 1,234.50 million and Offer for Sale of up to "
        "1,23,45,678 Equity Shares (Including anchor portion of 40,00,000 Equity Shares)")
ACTIVE = book([
    HEADER,
    cell("1", "Qualified Institutional Buyers(QIBs)", "4000000", "48000000", "12"),
    cell("1(a)", "Foreign Institutional Investors(FIIs)", "", "9000000", ""),
    cell("2", "Non Institutional Investors", "3000000", "60000000", "20"),
    cell("2.1", "Non Institutional Investors(Bid amount of more than Ten Lakh Rupees)", "2000000", "50000000", "25"),
    cell("2.1(b)", "Individuals(Other than RIIs)", "", "47000000", ""),
    cell("2.2", "Non Institutional Investors(Bid amount of more than Two Lakh Rupees upto Ten Lakh Rupees)",
         "1000000", "10000000", "10"),
    cell("3", "Retail Individual Investors(RIIs) ", "7000000", "21000000", "3"),
    cell("4", "Employees", "100000", "250000", "2.5"),
    cell(None, "Total", "1.41E7", "1.2925E8", "9.166666666666666"),
])
REPLY = {
    "companyName": "Example Foods Limited",
    "metaInfo": {"symbol": "EXFOODS", "isin": "INE000A01011", "industry": "Other Food Products",
                 "listingDate": "2025-11-06"},
    "issueInfo": {"dataList": [
        {"title": "Issue Period", "value": "29-Oct-2025 to 31-Oct-2025"},
        {"title": "Issue Size", "value": f'"{SIZE}"'},
        {"title": "Price Range", "value": "Rs. 695 to Rs. 730 per Equity Share"},
        {"title": "Face Value", "value": "Re.1 per Equity Share"},
        {"title": "Bid Lot", "value": "20 Equity Shares and in multiples thereof"},
        {"title": "Book Running Lead Managers", "value": '"A Limited, B Limited and C Limited"'},
        {"title": "Name of the Registrar", "value": "R Technologies Limited"},
        {"title": "Red Herring Prospectus",
         "value": "https://nsearchives.nseindia.com/content/ipo/RHP_EXFOODS.zip"},
    ]},
    "activeCat": ACTIVE,
    "bidDetails": {"category": "Retail Individual Investors(RIIs)", "noOfSharesBid": "1", "noOfShareOffered": "1"},
}


def test_number_reads_digits_a_decimal_point_and_an_exponent():
    assert number("14100000") == D("14100000")
    assert number("2.5") == D("2.5")
    assert number("  9.166666666666666 ") == D("9.166666666666666")
    assert number(".5") == D("0.5")
    assert number("5.") == D("5")
    assert number("0") == D("0")
    # 1.41E7 is fourteen million one hundred thousand, not the mantissa.
    assert number("1.41E7") == D("14100000")
    assert number("1.41E7") != D("1.41")
    assert number("1.41e+7") == D("14100000")
    assert number("1.2925E8") == D("129250000")
    assert number("1.41E-1") == D("0.141")
    assert type(number("1.41E7")) is Decimal


def test_number_is_none_for_empty_and_rejects_anything_else():
    for blank in (None, "", "   ", "null", "NULL", " Null "):
        assert number(blank) is None
    for bad in ('"52', "52 shares", "1,410", "1.41 E7", "1.41E", "+10", "-1", "None", "no"):
        with pytest.raises(ValueError):
            number(bad)
    with pytest.raises(ValueError):
        number(1.41e7)          # a float, even one that prints like the text
    with pytest.raises(ValueError):
        number(True)


def test_the_sample_book_keeps_whole_rows_and_reads_the_exponent():
    """Dotted rows are kept and not added: 2.1 plus 2.2 sit inside row 2. Adding them would make 17,100,000 against
    a total of 14,100,000. Lettered rows are dropped, so the RII letters in 'Other than RIIs' are not retail."""
    got = parse_book(ACTIVE)
    assert got.state == "ok" and got.reason is None
    assert got.as_on == datetime(2025, 10, 31, 19, 0, tzinfo=IST)
    assert got.rows == (
        row("qib", "Qualified Institutional Buyers(QIBs)", "4000000", "48000000", "12"),
        row("nii", "Non Institutional Investors", "3000000", "60000000", "20"),
        row("nii_large", "Non Institutional Investors(Bid amount of more than Ten Lakh Rupees)",
            "2000000", "50000000", "25"),
        row("nii_small", "Non Institutional Investors(Bid amount of more than Two Lakh Rupees upto Ten Lakh Rupees)",
            "1000000", "10000000", "10"),
        row("retail", "Retail Individual Investors(RIIs)", "7000000", "21000000", "3"),
        row("employee", "Employees", "100000", "250000", "2.5"),
        row("total", "Total", "14100000", "129250000", "9.166666666666666"),
    )
    assert all(r.times_derived is False for r in got.rows)
    assert all(type(r.offered) is Decimal and type(r.bid) is Decimal and type(r.times) is Decimal for r in got.rows)
    parents = [r for r in got.rows if r.key in {"qib", "nii", "retail", "employee"}]
    total = got.rows[-1]
    assert sum(r.offered for r in parents) == total.offered == D("14100000")
    assert sum(r.bid for r in parents) == total.bid == D("129250000")
    assert D("9000000") not in [r.bid for r in got.rows]       # the FII sub-row
    assert D("47000000") not in [r.bid for r in got.rows]      # Individuals(Other than RIIs)
    assert "Other than" not in " ".join(r.label for r in got.rows)


def test_rii_inside_other_than_riis_is_not_the_retail_row():
    """The trap row comes first and contains 'RIIs'. A search for those letters would call it retail."""
    got = parse_book(book([
        cell("1", "Qualified Institutional Buyers(QIBs)", "50", "50", "1"),
        cell("5", "Individuals(Other than RIIs)", "10", "10", "1"),
        cell("6", "Retail Individual Investors(RIIs)", "40", "40", "1"),
        cell(None, "Total", "100", "100", "1"),
    ]))
    assert got.state == "ok"
    retail = [r for r in got.rows if r.key == "retail"]
    other = [r for r in got.rows if "Other than" in r.label]
    assert len(retail) == 1 and retail[0].offered == D("40") and retail[0].label.startswith("Retail")
    assert len(other) == 1 and other[0].key == "other" and other[0].offered == D("10")
    alone = parse_book(book([
        cell("3", "RIIs", "10", "20", "2"),
        cell(None, "Total", "10", "20", "2"),
    ]))
    assert alone.state == "ok" and alone.rows[0].key == "retail"


def test_category_keys_for_the_bands_and_the_other_buckets():
    got = parse_book(book([
        cell("1", "Foreign Institutional Investors(FIIs)", "10", "10", "1"),
        cell("2", "Non-Institutional Investors", "20", "20", "1"),
        cell("3", "Shareholders", "5", "15", "3"),
        cell("4", "Eligible Policy Holders", "5", "5", "1"),
        cell("5", "Policyholders", "10", "10", "1"),
        cell(None, "Total", "50", "60", "1.2"),
    ]))
    assert got.state == "ok"
    assert [r.key for r in got.rows] == ["other", "nii", "shareholder", "policyholder", "policyholder", "total"]
    # A total that itself carries a whole-number srNo is the total, not another part of the sum.
    numbered = parse_book(book([
        cell("1", "Employees", "10", "10", "1"),
        cell("9", "Total", "10", "10", "1"),
    ]))
    assert numbered.state == "ok" and [r.key for r in numbered.rows] == ["employee", "total"]


def test_a_missing_times_is_bid_over_offered_and_marked_derived():
    got = parse_book(book([
        cell("1", "Employees", "3", "1", ""),
        cell(None, "Total", "3", "1", None),
    ]))
    assert got.state == "ok"
    quotient = D(1) / D(3)
    assert got.rows[0] == row("employee", "Employees", "3", "1", quotient, True)
    assert got.rows[1].times == quotient and got.rows[1].times_derived is True
    assert got.rows[0].times != D(str(1 / 3))          # not a float rounded back into Decimal
    # A stated times, even 0.5% off the ratio, is kept as stated.
    stated = parse_book(book([
        cell("1", "Employees", "100", "100", "1.005"),
        cell(None, "Total", "100", "100", "1.005"),
    ]))
    assert stated.state == "ok"
    assert stated.rows[0].times == D("1.005") and stated.rows[0].times_derived is False


def test_a_sub_row_with_no_offer_is_kept_and_not_added():
    got = parse_book(book([
        cell("1", "Qualified Institutional Buyers(QIBs)", "10", "10", "1"),
        cell("2.1", "Non Institutional Investors(Bid amount of more than Ten Lakh Rupees)", "", "4", ""),
        cell(None, "Total", "10", "10", "1"),
    ]))
    assert got.state == "ok"
    assert got.rows[1].key == "nii_large"
    assert got.rows[1].offered is None and got.rows[1].times is None and got.rows[1].times_derived is False


def test_zero_offered_and_no_stated_times_is_not_marked_derived():
    """Nothing offered means bid / offered was not worked out. The database refuses times_derived with no times."""
    got = parse_book(book([
        cell("1", "Qualified Institutional Buyers(QIBs)", "10", "20", "2"),
        cell("2", "Employees", "0", "0", ""),
        cell(None, "Total", "10", "20", "2"),
    ]))
    assert got.state == "ok"
    employee = got.rows[1]
    assert employee.key == "employee"
    assert employee.offered == D(0) and employee.bid == D(0)
    assert employee.times is None and employee.times_derived is False
    # A dotted row is kept even when bid is blank; times still cannot be worked out.
    no_bid = parse_book(book([
        cell("1", "Qualified Institutional Buyers(QIBs)", "10", "10", "1"),
        cell("2.1", "Non Institutional Investors(Bid amount of more than Ten Lakh Rupees)", "5", "", ""),
        cell(None, "Total", "10", "10", "1"),
    ]))
    assert no_bid.state == "ok"
    assert no_bid.rows[1].bid is None and no_bid.rows[1].times is None
    assert no_bid.rows[1].times_derived is False
    # Bid 0 over a positive offer is a real figure: 0 times, marked derived.
    zero_bid = parse_book(book([
        cell("1", "Qualified Institutional Buyers(QIBs)", "10", "20", "2"),
        cell("2", "Employees", "4", "0", ""),
        cell(None, "Total", "14", "20", ""),
    ]))
    assert zero_bid.state == "ok"
    assert zero_bid.rows[1].times == D(0) and zero_bid.rows[1].times_derived is True
    assert zero_bid.rows[2].times == D(20) / D(14) and zero_bid.rows[2].times_derived is True


def test_a_damaged_offered_breaks_the_book_and_is_not_a_subscription():
    """offered '\"52' and bid 70 must not become 70/52, which is about 1.35 times."""
    damaged = cell("1", "Qualified Institutional Buyers(QIBs)", '"52', "70", None)
    alone = parse_book(book([damaged]))
    assert alone.state == "broken" and alone.rows == ()
    assert alone.reason == "offered on 'Qualified Institutional Buyers(QIBs)' is not a number"
    with_total = parse_book(book([
        damaged,
        cell(None, "Total", "100", "100", "1"),
    ]))
    assert with_total.state == "broken" and with_total.rows == ()
    assert with_total.reason == alone.reason
    assert "1.35" not in with_total.reason
    bad_bid = parse_book(book([
        cell("1", "Employees", "10", "seventy", "1"),
        cell(None, "Total", "10", "10", "1"),
    ]))
    assert bad_bid.state == "broken" and bad_bid.rows == () and bad_bid.reason == "bid on 'Employees' is not a number"
    bad_times = parse_book(book([
        cell("1", "Employees", "10", "10", "many"),
        cell(None, "Total", "10", "10", "1"),
    ]))
    assert bad_times.reason == "times on 'Employees' is not a number"
    floated = parse_book(book([
        cell("1", "Employees", 1.35, "10", None),
        cell(None, "Total", "10", "10", "1"),
    ]))
    assert floated.state == "broken" and floated.rows == () and floated.reason.startswith("offered on")


def test_an_int_cell_is_exact_and_a_blank_part_is_not_zero():
    got = parse_book(book([
        cell("1", "Employees", 10, 20, 2),
        cell(None, "Total", 10, 20, 2),
    ]))
    assert got.state == "ok" and got.rows[0].offered == D(10) and got.rows[0].times_derived is False
    missing = parse_book(book([
        cell("1", "Qualified Institutional Buyers(QIBs)", None, "10", "1"),
        cell(None, "Total", "10", "10", "1"),
    ]))
    assert missing.state == "broken" and missing.rows == ()
    assert missing.reason == "offered is missing on 'Qualified Institutional Buyers(QIBs)'"
    missing_bid = parse_book(book([
        cell("1", "Employees", "10", "10", "1"),
        cell(None, "Total", "10", "", "1"),
    ]))
    assert missing_bid.reason == "bid is missing on 'Total'"


def test_the_sum_must_land_within_a_tenth_of_a_percent():
    def one(offered, bid, total_offered="1000000", total_bid="1000000"):
        return parse_book(book([
            cell("1", "Employees", offered, bid, "1"),
            cell(None, "Total", total_offered, total_bid, "1"),
        ]))
    assert one("1001000", "1001000").state == "ok"                  # 1,000 on 1,000,000 is 0.1% exactly
    over = one("1001001", "1001001")
    assert over.state == "broken" and over.rows == () and over.reason == "offered does not add up to the total"
    bid_over = parse_book(book([
        cell("1", "Employees", "1000000", "1001001", "1.001001"),
        cell(None, "Total", "1000000", "1000000", "1"),
    ]))
    assert bid_over.state == "broken" and bid_over.reason == "bid does not add up to the total"


def test_figures_in_quotes_are_read_only_when_the_rows_own_times_confirms_them():
    def one(offered, bid, times):
        return parse_book(book([
            cell("1", "Employees", offered, bid, times),
            cell(None, "Total", "100", "250", "2.50"),
        ]))
    read = one('"100"', '"250"', '"2.50"')
    assert read.state == "ok"
    assert (read.rows[0].offered, read.rows[0].bid, read.rows[0].times) == (D(100), D(250), D("2.50"))
    assert read.rows[0].times_derived is False
    assert one('"100"', "250", "2.50").state == "ok"               # one wrapped cell, confirmed by the plain times
    for unconfirmed in (
        ('"100"', '"250"', '"9.99"'),           # times disagrees
        ('"100"', '"250"', None),               # nothing to confirm with
        ('"100"', '"250"', '""'),
        ('"0"', '"250"', '"2.50"'),             # no ratio
        ('"100', "250", "2.50"),                # one mark only: cut off
        ('100"', "250", "2.50"),
        ('"1,00"', '"250"', '"2.50"'),          # the inside must still be a plain number
    ):
        got = one(*unconfirmed)
        assert got.state == "broken" and got.rows == (), unconfirmed
        assert got.reason == "offered on 'Employees' is not a number", unconfirmed


def test_a_stated_times_more_than_one_percent_off_breaks_the_book():
    def one(times):
        return parse_book(book([
            cell("1", "Employees", "100", "100", times),
            cell(None, "Total", "100", "100", "1"),
        ]))
    assert one("1.01").state == "ok"                               # 1% exactly still agrees
    over = one("1.02")
    assert over.state == "broken" and over.rows == ()
    assert over.reason == "stated times on 'Employees' differ from bid / offered by more than 1%"
    # The same check applies to a dotted row and to the total, not only the whole-number parts.
    band = parse_book(book([
        cell("1", "Non Institutional Investors", "10", "10", "1"),
        cell("2.1", "Non Institutional Investors(Bid amount of more than Ten Lakh Rupees)", "10", "10", "5"),
        cell(None, "Total", "10", "10", "1"),
    ]))
    assert band.state == "broken" and "more than Ten Lakh" in band.reason
    total = parse_book(book([
        cell("1", "Employees", "10", "10", "1"),
        cell(None, "Total", "10", "10", "5"),
    ]))
    assert total.reason == "stated times on 'Total' differ from bid / offered by more than 1%"


def test_a_stated_times_agrees_within_one_percent_or_half_a_hundredth():
    """NSE rounds a stated times to two decimals. 0.30 against 0.297 is inside 0.005 and outside 1%."""
    def one(offered, bid, stated):
        return parse_book(book([
            cell("1", "Employees", offered, bid, stated),
            cell(None, "Total", offered, bid, stated),
        ]))
    near = one("1000000", "297000", "0.30")
    assert near.state == "ok" and near.rows[0].times == D("0.30") and near.rows[0].times_derived is False
    edge = one("1000000", "295000", "0.30")          # exactly 0.005 away still agrees
    assert edge.state == "ok" and edge.rows[0].times == D("0.30")
    under = one("1000000", "294000", "0.30")
    assert under.state == "broken" and under.rows == ()
    assert under.reason == "stated times on 'Employees' differ from bid / offered by more than 1%"
    huge = one("1000000", "20000000", "20.3")
    assert huge.state == "broken" and huge.rows == ()
    assert huge.reason == "stated times on 'Employees' differ from bid / offered by more than 1%"


def test_empty_when_the_total_offered_is_zero_or_null_and_missing_when_nothing_is_kept():
    zero = parse_book(book([
        cell("1", "Employees", "5", "5", "1"),
        cell(None, "Total", "0", "0", "1"),
    ]))
    assert zero == Book("empty", datetime(2025, 10, 31, 19, 0, tzinfo=IST), (), "total offered is zero")
    blank = parse_book(book([
        cell("1", "Employees", "5", "5", "1"),
        cell(None, "Total", "", "5", "1"),
    ]))
    assert blank.state == "empty" and blank.rows == () and blank.reason == "total offered is null"
    assert parse_book(book([cell("1", "Employees", "5", "5", "1")])).reason == "total offered is null"
    assert parse_book(book([HEADER])).state == "missing" and parse_book(book([HEADER])).rows == ()
    lettered = parse_book(book([
        HEADER,
        cell("1(a)", "Foreign Institutional Investors(FIIs)", "", "9", ""),
        cell("2.1(b)", "Individuals(Other than RIIs)", "", "4", ""),
    ]))
    assert lettered.state == "missing" and lettered.reason == "no rows"
    assert parse_book(None) == Book("missing", None, (), "no rows")
    assert parse_book({"dataList": []}).state == "missing"
    # A header whose srNo is a plain number is still a header.
    assert parse_book(book([cell("1", "Category", "10", "10", "1")])).state == "missing"


def test_as_on_reads_the_exchange_clocks_in_kolkata():
    expect = {
        "31-Oct-2025 19:00:00": datetime(2025, 10, 31, 19, 0, tzinfo=IST),
        "Updated as on 31-Oct-2025 19:00:00": datetime(2025, 10, 31, 19, 0, tzinfo=IST),
        "11th November 2020 at 1800 hrs": datetime(2020, 11, 11, 18, 0, tzinfo=IST),
        "23rd Sep 2020 at 2100 hrs": datetime(2020, 9, 23, 21, 0, tzinfo=IST),
        "17th Nov 2021 at 17.00 hrs": datetime(2021, 11, 17, 17, 0, tzinfo=IST),
        "1st September 2024 at 09:30:15": datetime(2024, 9, 1, 9, 30, 15, tzinfo=IST),
    }
    for text, when in expect.items():
        got = parse_book({"updateTime": text, "dataList": []})
        assert got.as_on == when and got.as_on.tzinfo == IST and got.state == "missing"
    for blank in (None, "null", "NULL", "yesterday", "31-Oct-2025 25:00:00"):
        assert parse_book({"updateTime": blank, "dataList": []}).as_on is None


# The eleven sentences. Anchor and employee reservations sit after "includ" and must not be counted. "[.]" is not a
# number. "face value of Rs.2 each" is not a rupee amount.
_SIZES = [
    (("Initial Public Offer of Fresh Issue aggregating up to Rs. 1,234.50 million and Offer for Sale of up to "
      "1,23,45,678 Equity Shares (Including anchor portion of 40,00,000 Equity Shares)"),
     "both", Amount(None, D("1234500000")), Amount(D("12345678"), None), None),
    (("Initial Public offer of [.] Equity Shares comprising a Fresh Issue of Rs 900 Million and an Offer for Sale "
      "of 1100 Million. (including anchor portion of 51,00,000 Equity Shares)"),
     "both", Amount(None, D("900000000")), Amount(None, D("1100000000")), None),
    (("Fresh Issue aggregating up to Rs. 20,500 Lakhs and Offer for Sale aggregating up to Rs. 3,000 Lakhs "
      "(Including Employee Reservation Portion aggregating up to Rs. 100 lakhs)"),
     "both", Amount(None, D("2050000000")), Amount(None, D("300000000")), None),
    (("Fresh issue of up to [.] Equity Shares aggregating up to Rs. Rs.700.00 million and Offer for sale of up to "
      "90,00,000 Equity Shares aggregating upto Rs[.] million "
      "(Including Anchor Allocation of 30,00,000 Equity Shares)"),
     "both", Amount(None, D("700000000")), Amount(D("9000000"), None), None),
    (("Initial Public Offer (Offer for sale) comprising Up to 8,200,000 Equity Shares aggregating up to Rs. [.] "
      "million ((Including Anchor Allocation of 24,00,000 Equity Shares)"),
     "ofs_only", None, Amount(D("8200000"), None), None),
    (("Initial Public Offer comprising OFS of 41,000,000 Equity Shares (including anchor investor portion of "
      "1,20,00,000 Equity Shares)"),
     "ofs_only", None, Amount(D("41000000"), None), None),
    (("Initial Public offer of 72,00,000 equity shares of face value of Rs.2 each comprising of an Offer for Sale "
      "of up to 72,00,000 Equity Shares (Including Anchor portion of 21,00,000 equity shares)"),
     "ofs_only", None, Amount(D("7200000"), None), Amount(D("7200000"), None)),
    (("Initial Public offer comprising Fresh Issue aggregating up to Rs. 2,500 million including Anchor Allocation "
      "11,00,000 Equity Shares"),
     "fresh_only", Amount(None, D("2500000000")), None, None),
    (("Initial Public offer comprising Fresh Issue pf up to 2,482,000 Equity Shares and Offer for Sale of up to "
      "34,86,3635 Equity Shares"),
     "both", Amount(D("2482000"), None), Amount(D("34863635"), None), None),
    ("Initial Public offer up to 75,00,000 Equity Shares. (including Anchor portion of 22,00,000 equity shares)",
     "not_stated", None, None, Amount(D("7500000"), None)),
    (("Initial Public offer of [.] Equity Shares aggregating up to Rs. 1,175.00 million comprising a fresh issue of "
      "up to Rs.800.00 million and an offer for sale of up to Rs. 375 million"),
     "both", Amount(None, D("800000000")), Amount(None, D("375000000")), Amount(None, D("1175000000"))),
    # The review's sentences. "lacs" is 100000. Face value in every form is not an amount. A unitless rupee figure
    # below 10000000 is not the size. "Rs. N million Equity Shares" is rupees. "offer of sale" is an offer for sale.
    # The sentence stops at "anchor" as well as at "includ". 1500 million shares is not an amount.
    (("Initial Public Offer of Fresh issue of Upto Rs 12,300 Lacs (including anchor portion of 10,00,000 "
      "Equity Shares)"),
     "fresh_only", Amount(None, D("1230000000")), None, None),
    (("Initial Public Offer of Fresh Issue of up to 80,00,000 Equity Shares of face value Rs. 10 each "
      "(including anchor investor portion of 20,00,000 Equity Shares)"),
     "fresh_only", Amount(D("8000000"), None), None, None),
    (("Initial Public Offer of Fresh Issue of up to 90,00,000 Equity Shares of Rs 10 each aggregating up to "
      "Rs [.] lakhs (Including Anchor allocation of 30,00,000 Equity Shares)"),
     "fresh_only", Amount(D("9000000"), None), None, None),
    (("Public Issue of [.] Equity Shares of face value Rs. 10/- each for cash at a price of Rs. [.] per Equity "
      "Share aggregating Rs. 1200 million.(including anchor portion of 5,00,000 Equity Shares)"),
     "not_stated", None, None, Amount(None, D("1200000000"))),
    (("Initial Public offer of [.] Equity Shares comprising a Fresh Issue of Rs 500.50 Million and an Offer for "
      "Sale of [.] Equity Shares aggregating up to Rs. 6000.Mi"),
     "both", Amount(None, D("500500000")), None, None),
    (("Initial Public Offer of Fresh Issue of up to Rs. 6000 million Equity Shares and offer for sale of up to "
      "1500 million Equity Shares and Anchor Allocation of 40,00,000 Equity Shares"),
     "both", Amount(None, D("6000000000")), None, None),
    (("Initial Public Offer of Shares comprising of fresh issue aggregating upto 1,500 million and offer of sale "
      "of upto 30,00,000 Equity Shares (including anchor allocation portion of 20,00,000 Equity Shares)"),
     "both", Amount(None, D("1500000000")), Amount(D("3000000"), None), None),
    (("Initial Public Offer of Fresh Issue of up to Rs. 1000 million and offer for sale of up to 400 million "
      "and Anchor Allocation 20,00,000 Equity Shares"),
     "both", Amount(None, D("1000000000")), Amount(None, D("400000000")), None),
    (("Initial Public offer of 50,000,000 Equity Shares of Rs.5 each comprising of an Offer for Sale of up to "
      "50,000,000 Equity Shares (Including Anchor portion of 15,000,000 Equity Shares)"),
     "ofs_only", None, Amount(D("50000000"), None), Amount(D("50000000"), None)),
]


# The unnamed lot (#30, IPO-13): a text that names one part joins the other to it with "and", and never says which it
# is. Texts as NSE files them. Taking the first amount as the total showed 11 IPOs far too small.
_UNNAMED = [
    ("Equity shares aggregating up to Rs. 6,300 million and an Offer for Sale of up to 41,972,660 equity shares",
     "both", Amount(None, D("6300000000")), Amount(D("41972660"), None), None, ()),
    (("Public Offer of Upto [.] Equity Shares aggregating upto Rs. 2,150 million and Offer for Sale of upto 9,00,000 "
      "Equity Shares (Including Anchor portion of 26,76,685 Equity Shares)"),
     "both", Amount(None, D("2150000000")), Amount(D("900000"), None), None, ()),
    (("Initial public offering comprising of aggregating up to Rs. 7500 million and offer for sale up to "
      "10,04,94,200 Equity Shares"),
     "both", Amount(None, D("7500000000")), Amount(D("100494200"), None), None, ()),
    (("Public Issue of Equity Shares comprising Up to [.] Equity Shares aggregating up to Rs. 5,420.01 million and "
      "Offer for sale Up to 44,50,000 Equity Shares aggregating up to Rs. [.] million"),
     "both", Amount(None, D("5420010000")), Amount(D("4450000"), None), None, ()),
    (("Initial Public Offer comprising of Equity Shares of face value of Rs 10 each, aggregating up to Rs 4,000 "
      "million and Offer for Sale Up to 8,000,000 Equity Shares of face value of Rs 10 each"),
     "both", Amount(None, D("4000000000")), Amount(D("8000000"), None), None, ()),
    # Two lots in the offer for sale: the part has no single figure, and both lots count.
    (("Initial Public offer for Fresh Issue of Rs 2915.12 million and an Offer for Sale of upto 12,300,000 Equity "
      "Shares and upto Rs. 3000 million (including anchor portion of 7,417,254 Equity Shares)"),
     "both", Amount(None, D("2915120000")), None, None,
     (Amount(None, D("2915120000")), Amount(D("12300000"), None), Amount(None, D("3000000000")))),
    # Neither lot is named: which is the fresh issue isn't stated.
    (("Initial Public Offer of Shares comprising Up to [.] equity shares aggregating up to Rs.3,010.00 million and "
      "Up to [.] equity shares aggregating up to Rs.2,920.00 million"),
     "not_stated", None, None, None, (Amount(None, D("3010000000")), Amount(None, D("2920000000")))),
    (("Initial Public offer of [.] Equity Shares aggregating upto Rs 3,000 million and an offer of share upto "
      "24,107,440 Equity Shares"),
     "not_stated", None, None, None, (Amount(None, D("3000000000")), Amount(D("24107440"), None))),
    # A reservation is inside the issue, and "and aggregating" totals the shares before it.
    (("Initial Public Offer of Fresh Issue aggregating up to Rs. 15,900 million and Employee Reservation Portion "
      "aggregating upto Rs. 159 million"),
     "fresh_only", Amount(None, D("15900000000")), None, None, ()),
    ("Offer for Sale of 1,000 Equity Shares and aggregating up to Rs. 500 million",
     "ofs_only", None, Amount(D("1000"), D("500000000")), None, ()),
]


@pytest.mark.parametrize(("text", "kind", "fresh", "ofs", "total", "lots"), _UNNAMED)
def test_an_amount_joined_to_a_named_part_is_counted(text, kind, fresh, ofs, total, lots):
    assert parse_issue_size(text) == IssueSize(kind, fresh, ofs, total, lots)


@pytest.mark.parametrize(("text", "kind", "fresh", "ofs", "total"), _SIZES)
def test_issue_size_sentences(text, kind, fresh, ofs, total):
    got = parse_issue_size(text)
    assert got == IssueSize(kind, fresh, ofs, total)
    for amount in (got.fresh, got.ofs, got.total):
        if amount is not None:
            assert (amount.shares is None or type(amount.shares) is Decimal)
            assert (amount.rupees is None or type(amount.rupees) is Decimal)


def test_issue_size_edges():
    assert parse_issue_size(None) == IssueSize("no_text", None, None, None)
    assert parse_issue_size("") == IssueSize("no_text", None, None, None)
    assert parse_issue_size("   ") == IssueSize("no_text", None, None, None)
    assert parse_issue_size("null") == IssueSize("no_text", None, None, None)
    assert parse_issue_size("hello") == IssueSize("not_stated", None, None, None)
    # The first fresh part that has an amount wins. The later fresh part's shares are not used.
    repeated = parse_issue_size(
        "Fresh Issue of Rs. 10 million and Fresh Issue of 5,000 Equity Shares and Offer for Sale of "
        "1,000 Equity Shares")
    assert repeated.kind == "both"
    assert repeated.fresh == Amount(None, D("10000000"))
    assert repeated.ofs == Amount(D("1000"), None)
    # The first fresh part has no amount, so the second is kept.
    second = parse_issue_size(
        "Fresh Issue of [.] Equity Shares and Fresh Issue of Rs. 10 million and Offer for Sale of 1,000 Equity Shares")
    assert second.fresh == Amount(None, D("10000000")) and second.ofs == Amount(D("1000"), None)
    marked_but_empty = parse_issue_size(
        "Fresh Issue of [.] Equity Shares and Offer for Sale of [.] Equity Shares")
    assert marked_but_empty == IssueSize("both", None, None, None)
    units = parse_issue_size("Fresh Issue of Rs. 2 crore and Offer for Sale of Rs. 3 cr")
    assert units.fresh.rupees == D("20000000") and units.ofs.rupees == D("30000000")
    assert parse_issue_size("Offer for Sale of 2 mn Equity Shares").ofs.shares == D("2000000")
    assert parse_issue_size("Fresh Issue of Rs. 1.5 billion").fresh.rupees == D("1500000000")
    assert parse_issue_size("Fresh Issue of 2 lakhs Equity Shares").fresh.shares == D("200000")
    assert parse_issue_size("Fresh Issue of 2 lac Equity Shares").fresh.shares == D("200000")
    assert parse_issue_size("Fresh Issue of 2 lacs Equity Shares").fresh.shares == D("200000")
    folded = parse_issue_size("  FRESH   ISSUE of   rs.   2   Crore  ")
    assert folded == IssueSize("fresh_only", Amount(None, D("20000000")), None, None)
    quoted = parse_issue_size(f'"{SIZE}"')
    assert quoted.fresh == Amount(None, D("1234500000")) and quoted.ofs == Amount(D("12345678"), None)


def test_lac_and_lacs_are_a_hundred_thousand():
    text = ("Initial Public Offer of Fresh issue of Upto Rs 12,300 Lacs (including anchor portion of "
            "10,00,000 Equity Shares)")
    assert parse_issue_size(text) == IssueSize("fresh_only", Amount(None, D("1230000000")), None, None)
    assert parse_issue_size("Offer for Sale of 3 lac Equity Shares").ofs.shares == D("300000")
    assert parse_issue_size("Fresh Issue of Rs. 4 lacs").fresh.rupees == D("400000")


def test_face_value_in_every_form_is_removed_before_the_amounts():
    """10000000 is not below the rupee floor, so only removing the phrase keeps it out of the size."""
    forms = (
        "Fresh Issue of 80,00,000 Equity Shares of face value Rs. 10000000 per equity share",
        "Fresh Issue of 80,00,000 Equity Shares of face value of Rs. 10000000/- each",
        "Fresh Issue of 80,00,000 Equity Shares of Rs. 10000000/- per share",
        "Fresh Issue of 80,00,000 Equity Shares of Rs. 10000000 each",
    )
    for text in forms:
        assert parse_issue_size(text).fresh == Amount(D("8000000"), None), text


def test_a_unitless_rupee_below_one_crore_is_not_the_issue_size():
    truncated = ("Initial Public offer of [.] Equity Shares comprising a Fresh Issue of Rs 500.50 Million and an "
                 "Offer for Sale of [.] Equity Shares aggregating up to Rs. 6000.Mi")
    got = parse_issue_size(truncated)
    assert got == IssueSize("both", Amount(None, D("500500000")), None, None)
    assert parse_issue_size("Fresh Issue of Rs. 10000000").fresh.rupees == D("10000000")
    skipped = parse_issue_size("Fresh Issue of Rs. 9999999 aggregating Rs. 20 million")
    assert skipped.fresh == Amount(None, D("20000000"))
    assert parse_issue_size("Fresh Issue of Rs. 50").fresh is None


def test_a_currency_sign_keeps_the_figure_in_rupees():
    got = parse_issue_size("Fresh Issue of up to Rs. 600 million Equity Shares")
    assert got.fresh == Amount(None, D("600000000"))
    big = parse_issue_size("Fresh Issue of up to Rs. 6000 million Equity Shares")
    assert big.fresh == Amount(None, D("6000000000"))


def test_a_currency_sign_with_no_unit_before_shares_is_a_share_count():
    """The sign in front of a bare share count is a slip. The same sign in front of a unit stays rupees."""
    text = ("Initial Public Offer of Offer for Sale up to Rs. 60,00,000 Equity Shares (including Employee "
            "Reservation Portion aggregating up to Rs.10 million and Anchor Investor portion of 20,00,000 "
            "Equity Shares)")
    assert parse_issue_size(text) == IssueSize("ofs_only", None, Amount(D("6000000"), None), None)
    kept = parse_issue_size("Fresh Issue of up to Rs. 6000 million Equity Shares")
    assert kept == IssueSize("fresh_only", Amount(None, D("6000000000")), None, None)
    # A later rupee figure in the same part is still read. The blocked share count does not swallow it.
    later = parse_issue_size("Fresh Issue of Rs. 60,00,000 Equity Shares aggregating up to Rs. 20 million")
    assert later.fresh == Amount(D("6000000"), D("20000000"))


def test_a_currency_sign_on_a_share_count_at_the_rupee_floor_is_still_shares():
    """10000000 is not below the rupee floor, so reading the sign as rupees would keep it."""
    got = parse_issue_size("Fresh Issue of up to Rs. 1,00,00,000 Equity Shares")
    assert got.fresh == Amount(D("10000000"), None)
    above = parse_issue_size("Fresh Issue of up to Rs. 2,00,00,000 shares")
    assert above.fresh == Amount(D("20000000"), None)


@pytest.mark.parametrize("sign", ["Rs.", "Rs", "Re.", "Re", "₹", "INR", "Rs. Rs."])
def test_each_currency_sign_before_a_bare_share_count_is_shares(sign):
    bare = parse_issue_size(f"Fresh Issue of {sign} 60,00,000 Equity Shares")
    assert bare.fresh == Amount(D("6000000"), None), sign
    word = parse_issue_size(f"Fresh Issue of {sign} 60,00,000 shares")
    assert word.fresh == Amount(D("6000000"), None), sign
    unit = parse_issue_size(f"Fresh Issue of {sign} 6000 million Equity Shares")
    assert unit.fresh == Amount(None, D("6000000000")), sign


def test_a_share_count_of_a_billion_or_more_is_no_amount():
    assert parse_issue_size("Offer for Sale of 1500 million Equity Shares").ofs is None
    assert parse_issue_size("Offer for Sale of 1000 million Equity Shares").ofs is None
    kept = parse_issue_size("Offer for Sale of 999 million Equity Shares")
    assert kept.ofs == Amount(D("999000000"), None)
    assert parse_issue_size("Offer for Sale of 2 mn Equity Shares").ofs.shares == D("2000000")


def test_offer_of_sale_is_read_as_an_offer_for_sale():
    text = ("Initial Public Offer of Shares comprising of fresh issue aggregating upto 1,500 million and offer of "
            "sale of upto 30,00,000 Equity Shares (including anchor allocation portion of 20,00,000 Equity Shares)")
    assert parse_issue_size(text) == IssueSize(
        "both", Amount(None, D("1500000000")), Amount(D("3000000"), None), None)


def test_millions_and_billions_are_the_same_units_as_the_singular():
    """"millions" is 1000000 and "billions" is 1000000000, wherever "million" and "billion" are read."""
    total = parse_issue_size("Public Issue of [.] Equity shares aggregating upto Rs 3,300 Millions")
    assert total == IssueSize("not_stated", None, None, Amount(None, D("3300000000")))
    both = parse_issue_size(
        "Initial Public Offer of Fresh Issue of up to 7000 millions and Offer for Sale up to 12,000 millions "
        "and Anchor Allocation 10,00,000 Equity Shares")
    assert both == IssueSize("both", Amount(None, D("7000000000")), Amount(None, D("12000000000")), None)
    parts = parse_issue_size(
        "Initial Public offer of [.] Equity Shares aggregating upto [.] million comprising a Fresh Issue upto "
        "Rs.3,000 millions and an Offer for Sale of upto Rs.4,000 millions "
        "(Including anchor portions of 10,00,000 equity shares)")
    assert parts == IssueSize("both", Amount(None, D("3000000000")), Amount(None, D("4000000000")), None)
    shares = parse_issue_size("Fresh Issue of up to 2 millions Equity Shares")
    assert shares == IssueSize("fresh_only", Amount(D("2000000"), None), None, None)
    rupees = parse_issue_size("Fresh Issue of Rs 1.5 billions")
    assert rupees == IssueSize("fresh_only", Amount(None, D("1500000000")), None, None)
    upper = parse_issue_size("Fresh Issue of RS 1.5 BILLIONS")
    assert upper == IssueSize("fresh_only", Amount(None, D("1500000000")), None, None)


def test_a_plural_unit_on_shares_still_stops_at_a_billion():
    assert parse_issue_size("Offer for Sale of 1000 millions Equity Shares").ofs is None
    kept = parse_issue_size("Offer for Sale of 999 millions Equity Shares")
    assert kept.ofs == Amount(D("999000000"), None)
    half = parse_issue_size("Offer for Sale of 0.5 billions Equity Shares")
    assert half.ofs == Amount(D("500000000"), None)
    assert parse_issue_size("Offer for Sale of 1 billions Equity Shares").ofs is None


def _folded(text, fold):
    """The same sentence in lower case, upper case, or alternating letters. The reader folds case itself."""
    if fold == "lower":
        return text.lower()
    if fold == "upper":
        return text.upper()
    chars = []
    letter = 0
    for ch in text:
        if ch.isalpha():
            chars.append(ch.lower() if letter % 2 == 0 else ch.upper())
            letter += 1
        else:
            chars.append(ch)
    return "".join(chars)


@pytest.mark.parametrize(("unit", "scale"), [
    ("million", "1000000"), ("millions", "1000000"), ("mn", "1000000"),
    ("billion", "1000000000"), ("billions", "1000000000"),
    ("crore", "10000000"), ("crores", "10000000"), ("cr", "10000000"),
    ("lakh", "100000"), ("lakhs", "100000"), ("lac", "100000"), ("lacs", "100000"),
])
@pytest.mark.parametrize("fold", ["lower", "upper", "mixed"])
def test_each_unit_in_each_case_before_shares_a_stop_a_bracket_and_the_end(unit, scale, fold):
    """A unit is the same before "shares", before a full stop, before a bracket and at the end of the text."""
    two = D(2) * D(scale)
    for body in (
        f"Fresh Issue of 2 {unit} shares",
        f"Fresh Issue of 2 {unit} Equity Shares",
        f"Fresh Issue of 2 {unit} shares.",
    ):
        got = parse_issue_size(_folded(body, fold))
        if two >= D("1000000000"):
            assert got.fresh is None, body
        else:
            assert got.fresh == Amount(two, None), body
    for body in (
        f"Fresh Issue of 2 {unit}.",
        f"Fresh Issue of 2 {unit},",
        f"Fresh Issue of 2 {unit})",
        f"Fresh Issue of (2 {unit})",
        f"Fresh Issue of 2 {unit} (staff)",
        f"Fresh Issue of 2 {unit}",
    ):
        got = parse_issue_size(_folded(body, fold))
        assert got.fresh == Amount(None, two), body


def test_a_currency_sign_and_a_unit_before_shares_stays_rupees():
    """A unit keeps the figure in rupees when "shares" follows. 999 millions is below the share cap, so a share
    reading would store the same number in the wrong field. 1.5 billions is past the cap, so a share reading would
    drop it."""
    for unit, scale in (
        ("million", "1000000"), ("millions", "1000000"), ("mn", "1000000"),
        ("billion", "1000000000"), ("billions", "1000000000"),
        ("crore", "10000000"), ("crores", "10000000"), ("cr", "10000000"),
        ("lakh", "100000"), ("lakhs", "100000"), ("lac", "100000"), ("lacs", "100000"),
    ):
        two = D(2) * D(scale)
        for body in (
            f"Fresh Issue of Rs. 2 {unit} Equity Shares",
            f"Fresh Issue of Rs. 2 {unit}.",
            f"Fresh Issue of Rs. 2 {unit})",
            f"Fresh Issue of Rs. 2 {unit}",
            f"FRESH ISSUE OF RS. 2 {unit.upper()} EQUITY SHARES",
        ):
            assert parse_issue_size(body).fresh == Amount(None, two), body
    below = parse_issue_size("Fresh Issue of Rs. 999 millions Equity Shares")
    assert below.fresh == Amount(None, D("999000000"))
    past = parse_issue_size("Fresh Issue of Rs 1.5 billions Equity Shares")
    assert past.fresh == Amount(None, D("1500000000"))


def test_anchor_cuts_the_issue_size_sentence():
    text = ("Initial Public Offer of Fresh Issue of up to Rs. 1000 million and offer for sale of up to 400 million "
            "and Anchor Allocation 20,00,000 Equity Shares")
    assert parse_issue_size(text) == IssueSize(
        "both", Amount(None, D("1000000000")), Amount(None, D("400000000")), None)
    both_marks = ("Initial Public Offer of Fresh Issue of up to Rs. 6000 million Equity Shares and offer for sale "
                  "of up to 1500 million Equity Shares and Anchor Allocation of 40,00,000 Equity Shares")
    assert parse_issue_size(both_marks).ofs is None


def test_the_sample_reply_reads_every_field_and_ignores_bid_details():
    got = parse_detail(REPLY)
    assert got == Detail(
        symbol="EXFOODS", company="Example Foods Limited", isin="INE000A01011", industry="Other Food Products",
        listed_on=date(2025, 11, 6), opened=date(2025, 10, 29), closed=date(2025, 10, 31),
        price_low=D("695"), price_high=D("730"), lot_size=20, face_value=D("1"),
        lead_managers="A Limited, B Limited and C Limited", registrar="R Technologies Limited",
        size_text=SIZE, size=IssueSize("both", Amount(None, D("1234500000")), Amount(D("12345678"), None), None),
        book=parse_book(ACTIVE),
        prospectus_url="https://nsearchives.nseindia.com/content/ipo/RHP_EXFOODS.zip",
    )
    assert type(got.lot_size) is int and type(got.face_value) is Decimal
    other = dict(REPLY, bidDetails={"noOfSharesBid": "999999", "category": "Total"})
    assert parse_detail(other) == got


@pytest.mark.parametrize(("text", "low", "high"), [
    ("Rs.36 to Rs.37", "36", "37"),
    ("Rs 36 to Rs 37", "36", "37"),
    ("Rs. 102/- to Rs. 108/-", "102", "108"),
    ("Rs. 144 to 152 per Equity Shares", "144", "152"),
    ("Rs.99 Rs.100", "99", "100"),
    ("Rs.50", "50", "50"),
    ("Rs 108", "108", "108"),
    ("R.933 to Rs.954", "933", "954"),
    ("Rs. 695 to Rs. 730 per Equity Share", "695", "730"),
    ("Rs.50 to Rs.50", "50", "50"),
    ("Rs. 1,234.50 to Rs. 1,500", "1234.50", "1500"),
])
def test_price_forms(text, low, high):
    got = _with(price=text)
    assert got.price_low == D(low)
    assert got.price_high == (None if high is None else D(high))
    assert got.symbol == "EXFOODS"          # the price field does not blank the rest


def test_a_price_band_reads_both_ends_or_neither():
    """The number before "to" and the one after it. A missing end blanks both, and one price is both ends."""
    band = _with(price="R.933 to Rs.954")
    assert (band.price_low, band.price_high) == (D("933"), D("954"))
    single = _with(price="Rs 108")
    assert (single.price_low, single.price_high) == (D("108"), D("108"))
    for text in ("Rs.933 to Rs.", "to Rs.954", "R. to Rs.100"):
        got = _with(price=text)
        assert got.price_low is None and got.price_high is None, text


def test_a_band_whose_low_is_above_its_high_is_absent():
    for text in ("Rs.37 to Rs.36", "Rs.100 Rs.99", "Rs. 152 to 144 per Equity Shares"):
        got = _with(price=text)
        assert got.price_low is None and got.price_high is None
        assert got.opened == date(2025, 10, 29) and got.lot_size == 20


def test_a_hyphen_en_dash_or_slash_between_prices_is_not_a_band():
    """A second number after a hyphen, an en dash or a slash leaves both ends empty, unless both prices carry a
    currency sign around a dash (the next test). "Rs.50/-" has no second number, so it stays one price."""
    for text in (
        "Rs.700-742",
        "Rs.700/742",
        "Rs.700 -742",
        "Rs.700- 742",
        "Rs. 700 -742",
        "Rs.700 / 742",
        "Rs.700/Rs.742",
        "Rs.700–742",
        "Rs.10.5-12.5",
        "₹700-742",
        "INR 700 / INR 742",
        "Re.700-742",
        "Rs.742-700",
        "Rs. 1,234.50-1,500.25",
        "Rs.36 to Rs.37-38",
        "Rs.36-37 to Rs.40",
    ):
        got = _with(price=text)
        assert (got.price_low, got.price_high) == (None, None), text
        assert got.opened == date(2025, 10, 29) and got.symbol == "EXFOODS"


def test_two_prices_with_their_own_currency_signs_around_a_dash_are_a_band():
    """Regression (26 Dec 2026): round 3 read this form as no price, and IRM Energy's real band was lost."""
    for text in ("Rs. 700 - Rs. 742", "Rs 700 - Rs 742 ", "Rs.700-Rs.742", "Rs. 700 – Rs. 742", "RS. 700 - RS. 742",
                 "Rs. 700 - ₹742", "Rs. 700 - INR 742", "Rs. 700 - Rs. 742 per Equity Share"):
        got = _with(price=text)
        assert (got.price_low, got.price_high) == (D("700"), D("742")), text
    for text in ("Rs. 742 - Rs. 700", "Rs. 700 - Rs. 742 - Rs. 760", "Rs. 700 - Rs. 742 to Rs. 760",
                 "Rs. 690 to Rs. 700 - Rs. 742"):
        got = _with(price=text)
        assert (got.price_low, got.price_high) == (None, None), text


def test_one_price_stays_when_no_second_number_follows_a_hyphen_or_slash():
    for text, value in (
        ("Rs.50", "50"),
        ("Rs 108", "108"),
        ("Rs.50/-", "50"),
        ("Rs. 50/-", "50"),
        ("Rs.50 /-", "50"),
        ("Rs.50 / -", "50"),
        ("Rs.50/- per Equity Share", "50"),
        ("Rs.10.50", "10.50"),
    ):
        got = _with(price=text)
        assert (got.price_low, got.price_high) == (D(value), D(value)), text
    band = _with(price="R.933 to Rs.954")
    assert (band.price_low, band.price_high) == (D("933"), D("954"))
    slash = _with(price="Rs. 102/- to Rs. 108/-")
    assert (slash.price_low, slash.price_high) == (D("102"), D("108"))


@pytest.mark.parametrize(("period", "listing", "opened", "closed", "listed"), [
    ("29-Oct-2025 to 31-Oct-2025", "2025-11-06", date(2025, 10, 29), date(2025, 10, 31), date(2025, 11, 6)),
    ("14-OCT-2019 to 16-OCT-2019", "14-OCT-2019", date(2019, 10, 14), date(2019, 10, 16), date(2019, 10, 14)),
    ("31-Feb-2025 to 02-Mar-2025", "2025-11-06", None, date(2025, 3, 2), date(2025, 11, 6)),
])
def test_date_forms(period, listing, opened, closed, listed):
    got = _with(period=period, listing=listing)
    assert (got.opened, got.closed, got.listed_on) == (opened, closed, listed)
    assert got.price_low == D("695")


def test_a_written_month_period_and_a_single_date_has_no_close():
    both = _with(period="September 29, 2020 to October 1, 2020")
    assert (both.opened, both.closed) == (date(2020, 9, 29), date(2020, 10, 1))
    one = _with(period="September 29, 2020")
    assert one.opened == date(2020, 9, 29) and one.closed is None
    # An impossible day stays put, so October does not slide into the open.
    slid = _with(period="February 31, 2020 to October 1, 2020")
    assert slid.opened is None and slid.closed == date(2020, 10, 1)


def test_one_bad_field_does_not_blank_the_others():
    bad_price = _with(price="see the prospectus")
    assert bad_price.price_low is None and bad_price.price_high is None
    assert bad_price.opened == date(2025, 10, 29) and bad_price.symbol == "EXFOODS"
    bad_period = _with(period="soon")
    assert bad_period.opened is None and bad_period.closed is None and bad_period.price_high == D("730")
    bad_face = _with(face="unpriced")
    assert bad_face.face_value is None and bad_face.lot_size == 20
    bad_list = _with(listing="not-a-date")
    assert bad_list.listed_on is None and bad_list.symbol == "EXFOODS" and bad_list.book.state == "ok"
    assert _with(face="Rs.10/- per Equity Share").face_value == D("10")
    assert _with(lot="1,000 Equity Shares and in multiples thereof").lot_size == 1000
    spaced = _with(company="  Example   Foods Limited  ")
    assert spaced.company == "Example Foods Limited"


def test_a_missing_block_blanks_only_that_block():
    no_meta = parse_detail({k: v for k, v in REPLY.items() if k != "metaInfo"})
    assert (no_meta.symbol, no_meta.isin, no_meta.industry, no_meta.listed_on) == (None, None, None, None)
    assert no_meta.company == "Example Foods Limited" and no_meta.opened == date(2025, 10, 29)
    null_meta = parse_detail(dict(REPLY, metaInfo=None))
    assert null_meta.symbol is None and null_meta.book.state == "ok"
    no_issue = parse_detail({k: v for k, v in REPLY.items() if k != "issueInfo"})
    assert no_issue.symbol == "EXFOODS" and no_issue.opened is None and no_issue.price_low is None
    assert no_issue.lot_size is None and no_issue.size == IssueSize("no_text", None, None, None)
    assert no_issue.size_text is None and no_issue.prospectus_url is None
    for empty in (None, {}, {"dataList": None}, {"dataList": []}):
        got = parse_detail(dict(REPLY, issueInfo=empty))
        assert got.size.kind == "no_text" and got.face_value is None and got.symbol == "EXFOODS"
    no_book = parse_detail({k: v for k, v in REPLY.items() if k != "activeCat"})
    assert no_book.book == Book("missing", None, (), "no rows") and no_book.company == "Example Foods Limited"
    assert parse_detail(dict(REPLY, activeCat=None)).book.state == "missing"
    assert parse_detail(dict(REPLY, activeCat={})).book.state == "missing"
    assert parse_detail(dict(REPLY, activeCat={"updateTime": "null"})).book.as_on is None
    # A broken book keeps the issue.
    broken = parse_detail(dict(REPLY, activeCat=book([cell("1", "Employees", '"52', "70", None)])))
    assert broken.book.state == "broken" and broken.book.rows == ()
    assert broken.symbol == "EXFOODS" and broken.price_low == D("695")


def test_an_empty_reply():
    empty = Detail(
        None, None, None, None, None, None, None, None, None, None, None, None, None, None,
        IssueSize("no_text", None, None, None), Book("missing", None, (), "no rows"), None)
    assert parse_detail({}) == empty
    assert parse_detail(None) == empty
    assert parse_detail([]) == empty
    odd = parse_detail({"issueInfo": {"dataList": [None, "row", 3, {"title": None, "value": "x"}]},
                        "activeCat": {"dataList": [None, "nope"]}, "companyName": ""})
    assert odd.company is None and odd.size.kind == "no_text" and odd.book.state == "missing"


def _with(price=None, period=None, listing=None, face=None, lot=None, company=None):
    """The sample reply with one field replaced. Unset arguments keep the sample's value."""
    reply = {
        "companyName": REPLY["companyName"] if company is None else company,
        "metaInfo": dict(REPLY["metaInfo"]),
        "issueInfo": {"dataList": [dict(item) for item in REPLY["issueInfo"]["dataList"]]},
        "activeCat": REPLY["activeCat"],
    }
    if listing is not None:
        reply["metaInfo"]["listingDate"] = listing
    titles = {"Price Range": price, "Issue Period": period, "Face Value": face, "Bid Lot": lot}
    for item in reply["issueInfo"]["dataList"]:
        if item["title"] in titles and titles[item["title"]] is not None:
            item["value"] = titles[item["title"]]
    return parse_detail(reply)
