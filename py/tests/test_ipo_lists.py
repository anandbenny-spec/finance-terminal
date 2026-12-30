"""IPO list readers. Every name, symbol and figure here is invented. Nothing in this file is an NSE or BSE row."""
import dataclasses
from datetime import date, datetime
from decimal import Decimal

import pytest

from ft.ipo.lists import (
    BseCount,
    BseCountList,
    BseListings,
    CurrentList,
    Fact,
    PastList,
    Skipped,
    count_gap,
    counts_by_year,
    mainboard,
    name_key,
    parse_bse_count,
    parse_bse_listings,
    parse_current,
    parse_past,
)

D = Decimal
SINCE = date(2019, 1, 1)
TODAY = date(2026, 12, 31)
_DROP = object()


def past_row(**over):
    row = {
        "companyName": "Example Foods Limited", "company": "Example Foods Limited", "symbol": "EXFOODS",
        "securityType": "EQ", "ipoStartDate": "14-OCT-2019", "ipoEndDate": "16-OCT-2019",
        "issuePrice": "   114", "priceRange": "Rs.108 to Rs.114", "listingDate": "24-OCT-2019",
    }
    for key, value in over.items():
        if value is _DROP:
            row.pop(key, None)
        else:
            row[key] = value
    return row


def current_row(**over):
    row = {
        "companyName": "Example Foods Limited", "symbol": "EXFOODS", "series": "EQ", "status": "Closed",
        "issueStartDate": "15-Oct-2026", "issueEndDate": "19-Oct-2026", "issuePrice": "Rs.665 to Rs.700",
        "issueSize": "8526033",
    }
    for key, value in over.items():
        if value is _DROP:
            row.pop(key, None)
        else:
            row[key] = value
    return row


def bse_row(name="Example Foods Limited", price=114.00, listed="2019-10-24T00:00:00", close=130.5):
    return {"CompanyName": name, "IssuePrice": price, "ListedOn": listed, "ListingDayClose": close}


def misfile(**over):
    """An IPO filed under a later bond: the bond's symbol, type and listing date, the IPO's dates and band."""
    fields = {
        "companyName": "Paper Kite Limited", "symbol": "PKITE24", "securityType": "N0",
        "ipoStartDate": "20-MAY-2020", "ipoEndDate": "01-JUN-2020", "issuePrice": "1000",
        "priceRange": "Rs.140 to Rs.150", "listingDate": "15-JAN-2021",
    }
    fields.update(over)
    return past_row(**fields)


def one(parsed):
    assert parsed.skipped == ()
    assert len(parsed.issues) == 1
    return parsed.issues[0]


def empty_bse():
    return parse_bse_listings({"Table": []})


def no_float(value):
    assert not isinstance(value, float), value
    if dataclasses.is_dataclass(value):
        for field in dataclasses.fields(value):
            no_float(getattr(value, field.name))
    elif isinstance(value, dict):
        for item in value.values():
            no_float(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            no_float(item)


def test_name_key_drops_company_words_and_keeps_the_rest_of_the_word():
    assert name_key("EXAMPLE FOODS LIMITED") == "example foods"
    assert name_key("Example-Foods Limited") == "example foods"
    assert name_key("Example Foods & Beverages Limited") == "example foods beverages"
    assert name_key("A1 B2 Limited") == "a1 b2"
    # The dropped word has to be the whole word. A longer word that starts the same way stays.
    assert name_key("Coimbatore Foods Limited") == "coimbatore foods"
    assert name_key("Indian Spice Limited") == "indian spice"
    assert name_key("Andaman Spices Limited") == "andaman spices"
    assert name_key("The Example Foods and Beverages Company of India Private Limited") == "example foods beverages of"
    assert name_key("") == ""
    assert name_key("- FPO") == ""


@pytest.mark.parametrize("word", [
    "Limited", "Ltd", "Ltd.", "The", "and", "India", "Private", "Pvt", "Pvt.", "Co", "Co.", "Company",
    "Corporation", "Corp", "Corp.",
])
def test_name_key_drops_each_company_word(word):
    assert name_key(f"Example {word} Foods") == "example foods"


def test_name_key_rejects_a_non_string():
    with pytest.raises(ValueError, match="^name is not text$"):
        name_key(None)


@pytest.mark.parametrize("suffix,kind", [
    (" - FPO", "fpo"),
    ("-FPO", "fpo"),
    ("  -   FPO", "fpo"),
    ("-Issue Withdrawn", "withdrawn"),
    (" - Issue Withdrawn", "withdrawn"),
    (" FPO - Issue Withdrawn", "withdrawn"),
    (" - FPO - Issue Withdrawn", "withdrawn"),
    ("-Special Withdrawal Option", "ipo"),
    (" - Special Withdrawal Option", "ipo"),
    ("- Withdrawal Window", "ipo"),
    ("-Withdrawal Window", "ipo"),
    (" -  Withdrawal   Window", "ipo"),
])
def test_endings_come_off_the_stored_name_and_set_the_kind(suffix, kind):
    assert name_key("Example Foods Limited" + suffix) == "example foods"
    parsed = parse_past([[past_row(companyName="Example Foods Limited" + suffix)]], SINCE, TODAY)
    issue = one(parsed)
    assert issue.name == "Example Foods Limited"
    assert issue.kind == kind
    board = mainboard(parsed, empty_bse())
    if kind == "ipo":
        assert len(board) == 1 and board[0].recovered is False and board[0].symbol == "EXFOODS"
    else:
        assert board == ()


def test_fpo_and_withdrawal_inside_the_name_stay_ordinary_words():
    for name in ("FPO Foods Limited", "Withdrawal Foods Limited", "Example Foods Issue Withdrawn"):
        issue = one(parse_past([[past_row(companyName=name)]], SINCE, TODAY))
        assert issue.kind == "ipo"
        assert issue.name == name
        assert "fpo" in name_key(name) or "withdrawal" in name_key(name) or "withdrawn" in name_key(name)


def test_an_upper_case_month_is_october_and_is_not_split_on_t():
    """14-OCT-2019 contains the letter T. Splitting the text on T leaves 14-OC, which is not 14 October."""
    issue = one(parse_past([[past_row()]], SINCE, TODAY))
    assert issue.opened == date(2019, 10, 14)
    assert issue.closed == date(2019, 10, 16)
    assert issue.listed == date(2019, 10, 24)
    assert issue.name == "Example Foods Limited"
    assert issue.symbol == "EXFOODS"
    assert issue.security_type == "EQ"
    assert issue.price == D("114")
    assert type(issue.price) is Decimal
    assert issue.price_low == D("108")
    assert issue.price_high == D("114")
    assert issue.kind == "ipo"
    no_float(issue)


def test_a_price_range_may_end_with_a_carriage_return():
    issue = one(parse_past([[past_row(priceRange="Rs.108 to Rs.114\r")]], SINCE, TODAY))
    assert issue.price_low == D("108")
    assert issue.price_high == D("114")


def test_a_blank_price_is_missing_and_a_real_zero_stays_zero():
    blank = one(parse_past([[past_row(issuePrice=" ###### ", priceRange="-")]], SINCE, TODAY))
    assert blank.price is None and blank.price_low is None and blank.price_high is None
    assert blank.kind == "ipo"
    zero = one(parse_past([[past_row(issuePrice="0")]], SINCE, TODAY))
    assert zero.price == D("0")
    assert type(zero.price) is Decimal
    whole = one(parse_past([[past_row(issuePrice=114)]], SINCE, TODAY))
    assert whole.price == D("114") and type(whole.price) is Decimal


def test_company_name_falls_back_to_company():
    issue = one(parse_past([[past_row(companyName=_DROP, company="Example Foods Limited - FPO")]], SINCE, TODAY))
    assert issue.name == "Example Foods Limited"
    assert issue.kind == "fpo"
    spaces = one(parse_past([[past_row(companyName="   ", company="Example Foods Limited")]], SINCE, TODAY))
    assert spaces.name == "Example Foods Limited"


def test_empty_lists():
    assert parse_past([], SINCE, TODAY) == PastList((), ())
    assert parse_past([[]], SINCE, TODAY) == PastList((), ())
    assert parse_past([[], []], SINCE, TODAY) == PastList((), ())
    assert parse_current([]) == CurrentList((), ())
    assert parse_current([[], []]) == CurrentList((), ())
    assert parse_bse_listings({"Table": []}) == BseListings((), ())
    assert parse_bse_count({"Table": []}) == BseCountList(None, ())


def test_rows_outside_the_period_are_left_out_and_the_edges_stay():
    early = past_row(symbol="EARLY", ipoStartDate="31-DEC-2018", ipoEndDate="02-JAN-2019", listingDate="10-JAN-2019")
    late = past_row(symbol="LATE", ipoStartDate="01-JAN-2027", ipoEndDate="04-JAN-2027", listingDate="12-JAN-2027")
    on_since = past_row(symbol="START", ipoStartDate="01-JAN-2019", ipoEndDate="03-JAN-2019", listingDate="10-JAN-2019")
    on_today = past_row(symbol="TODAY", ipoStartDate="31-DEC-2026", ipoEndDate="31-DEC-2026",
                        listingDate="31-DEC-2026")
    parsed = parse_past([[early, on_today, past_row(), late, on_since]], SINCE, TODAY)
    assert parsed.skipped == ()
    assert [issue.symbol for issue in parsed.issues] == ["START", "EXFOODS", "TODAY"]
    # A bad price is skipped even when the open date is also outside the period. It is not dropped quietly.
    unreadable = past_row(symbol="EARLY", ipoStartDate="31-DEC-2018", issuePrice="nope")
    bad = parse_past([[unreadable]], SINCE, TODAY)
    assert bad.issues == ()
    assert bad.skipped == (Skipped(unreadable, "price is not a number"),)
    only_ending = past_row(companyName="- FPO", company=_DROP)
    nameless = parse_past([[only_ending]], SINCE, TODAY)
    assert nameless.issues == () and nameless.skipped == (Skipped(only_ending, "name is missing"),)
    same_day = parse_past([[on_since]], date(2019, 1, 1), date(2019, 1, 1))
    assert [issue.symbol for issue in same_day.issues] == ["START"]


def test_rows_out_of_order_parse_to_the_same_issues():
    rows = [
        past_row(symbol="ZZZ", ipoStartDate="02-MAR-2019", ipoEndDate="05-MAR-2019", listingDate="12-MAR-2019"),
        past_row(symbol="MMM", ipoStartDate="01-FEB-2019", ipoEndDate="04-FEB-2019", listingDate="11-FEB-2019"),
        past_row(symbol="AAA", ipoStartDate="01-FEB-2019", ipoEndDate="04-FEB-2019", listingDate="11-FEB-2019"),
    ]
    forward = parse_past([rows], SINCE, TODAY)
    backward = parse_past([list(reversed(rows))], SINCE, TODAY)
    assert [issue.symbol for issue in forward.issues] == ["AAA", "MMM", "ZZZ"]
    assert forward == backward


def test_the_same_symbol_and_open_with_two_security_types_stays_two_issues():
    parsed = parse_past([[past_row(securityType="BE"), past_row(securityType="EQ")]], SINCE, TODAY)
    assert [(issue.security_type, issue.symbol) for issue in parsed.issues] == [("BE", "EXFOODS"), ("EQ", "EXFOODS")]


def test_two_copies_that_each_lack_a_different_field_fill_one_issue():
    """The copy with no listing closed in 2019. On its own, today would call it withdrawn. The other copy lists it."""
    priced = past_row(issuePrice="   114", listingDate=None, ipoEndDate=None, priceRange="Rs.108 to Rs.114\r")
    listed = past_row(issuePrice="######", listingDate="24-OCT-2019", ipoEndDate="16-OCT-2019", priceRange="-")
    first = parse_past([[priced, priced], [listed]], SINCE, TODAY)
    second = parse_past([[listed], [priced]], SINCE, TODAY)
    assert first == second
    assert first.skipped == ()
    issue = one(first)
    assert issue.price == D("114")
    assert issue.listed == date(2019, 10, 24)
    assert issue.closed == date(2019, 10, 16)
    assert issue.price_low == D("108")
    assert issue.price_high == D("114")
    assert issue.kind == "ipo"
    assert type(issue.price) is Decimal


def test_bond_signals_split_across_copies_are_a_bond_after_the_fill():
    price = past_row(issuePrice="10", priceRange="-", listingDate=None, ipoEndDate=None, ipoStartDate="18-DEC-2024")
    dates = past_row(issuePrice="######", priceRange="Rs 1000", ipoEndDate="23-DEC-2024", listingDate="22-SEP-2025",
                     ipoStartDate="18-DEC-2024")
    forward = parse_past([[price], [dates]], SINCE, TODAY)
    backward = parse_past([[dates, price]], SINCE, TODAY)
    assert forward == backward
    assert one(forward).kind == "bond"


def test_an_eq_row_priced_below_its_band_and_listed_the_next_september_is_a_bond():
    row = past_row(issuePrice="10", priceRange="Rs 1000", ipoStartDate="18-DEC-2024", ipoEndDate="23-DEC-2024",
                   listingDate="22-SEP-2025")
    issue = one(parse_past([[row]], SINCE, TODAY))
    assert issue.kind == "bond"
    assert issue.price == D("10")
    assert issue.price_low == D("1000")
    assert issue.price_high == D("1000")
    assert issue.closed == date(2024, 12, 23)
    assert issue.listed == date(2025, 9, 22)
    assert (issue.listed - issue.closed).days == 273
    assert mainboard(parse_past([[row]], SINCE, TODAY), empty_bse()) == ()


def test_the_bond_gap_is_more_than_60_days_and_the_price_has_to_be_below_the_low_end():
    def row(price, listed):
        return past_row(issuePrice=price, priceRange="Rs 1000", ipoStartDate="01-JAN-2024", ipoEndDate="01-JAN-2024",
                        listingDate=listed)
    # 1 January plus 60 days is 1 March 2024. That day is not more than 60 days, so it is not a bond.
    # The price is below the band and the bond rule does not apply, so the kind is other.
    assert one(parse_past([[row("10", "01-MAR-2024")]], SINCE, TODAY)).kind == "other"
    assert one(parse_past([[row("10", "02-MAR-2024")]], SINCE, TODAY)).kind == "bond"
    assert one(parse_past([[row("1000", "02-MAR-2024")]], SINCE, TODAY)).kind == "ipo"
    assert one(parse_past([[row("999", "02-MAR-2024")]], SINCE, TODAY)).kind == "bond"
    be = past_row(securityType="be", issuePrice="10", priceRange="Rs 1000", ipoStartDate="18-DEC-2024",
                  ipoEndDate="23-DEC-2024", listingDate="22-SEP-2025")
    assert one(parse_past([[be]], SINCE, TODAY)).kind == "bond"
    assert one(parse_past([[be]], SINCE, TODAY)).security_type == "BE"


def test_a_missing_listing_is_withdrawn_only_after_more_than_30_days():
    row = past_row(ipoStartDate="01-JAN-2024", ipoEndDate="01-JAN-2024", listingDate=None, issuePrice="114",
                   priceRange="Rs.100 to Rs.114")
    on_the_day = one(parse_past([[row]], date(2024, 1, 1), date(2024, 1, 31)))
    the_next = one(parse_past([[row]], date(2024, 1, 1), date(2024, 2, 1)))
    assert on_the_day.kind == "ipo"
    assert the_next.kind == "withdrawn"
    assert the_next.listed is None
    assert counts_by_year(parse_past([[row]], date(2024, 1, 1), date(2024, 2, 1))) == {}


def test_a_withdrawn_or_fpo_ending_beats_the_bond_heuristic():
    numbers = {
        "issuePrice": "10", "priceRange": "Rs 1000", "ipoStartDate": "18-DEC-2024",
        "ipoEndDate": "23-DEC-2024", "listingDate": "22-SEP-2025",
    }
    withdrawn = one(parse_past([[past_row(companyName="Example Foods Limited -Issue Withdrawn", **numbers)]],
                               SINCE, TODAY))
    fpo = one(parse_past([[past_row(companyName="Example Foods Limited - FPO", **numbers)]], SINCE, TODAY))
    assert withdrawn.kind == "withdrawn"
    assert fpo.kind == "fpo"
    assert withdrawn.name == "Example Foods Limited" and fpo.name == "Example Foods Limited"
    # One copy says FPO and the other says withdrawn. Either order is withdrawn, and the stored name has no ending.
    named_fpo = past_row(companyName="Example Foods Limited - FPO")
    named_withdrawn = past_row(companyName="Example Foods Limited -Issue Withdrawn")
    forward = parse_past([[named_fpo], [named_withdrawn]], SINCE, TODAY)
    backward = parse_past([[named_withdrawn], [named_fpo]], SINCE, TODAY)
    assert forward == backward
    assert one(forward).kind == "withdrawn"
    assert one(forward).name == "Example Foods Limited"


def test_a_withdrawn_issue_one_year_and_a_real_one_the_next_both_stay():
    withdrawn = past_row(
        companyName="Bright Loom Limited -Issue Withdrawn", symbol="BRLOOM", ipoStartDate="02-JAN-2019",
        ipoEndDate="04-JAN-2019", issuePrice="50", priceRange="Rs.45 to Rs.50", listingDate="15-JAN-2019",
    )
    real = past_row(
        companyName="Bright Loom Limited", symbol="BRLOOM", ipoStartDate="08-JAN-2020", ipoEndDate="10-JAN-2020",
        issuePrice="80", priceRange="Rs.75 to Rs.80", listingDate="20-JAN-2020",
    )
    parsed = parse_past([[real, withdrawn]], SINCE, TODAY)
    assert [(issue.opened.year, issue.kind, issue.name) for issue in parsed.issues] == [
        (2019, "withdrawn", "Bright Loom Limited"), (2020, "ipo", "Bright Loom Limited"),
    ]
    assert name_key(parsed.issues[0].name) == name_key(parsed.issues[1].name) == "bright loom"
    board = mainboard(parsed, empty_bse())
    assert [(issue.opened.year, issue.symbol, issue.recovered, issue.price) for issue in board] == [
        (2020, "BRLOOM", False, D("80")),
    ]


def test_iv_and_rr_keep_a_share_like_band_and_are_not_bonds_or_mainboard():
    trust = past_row(
        companyName="Example Trust Limited", symbol="EXTRUST", securityType="IV", issuePrice="10",
        priceRange="Rs.99 to Rs.100", ipoStartDate="01-JAN-2024", ipoEndDate="05-JAN-2024",
        listingDate="22-SEP-2025",
    )
    reit = past_row(
        companyName="Northwind Trust Limited", symbol="NWTRUST", securityType="RR", issuePrice="99",
        priceRange="Rs.99 to Rs.100", ipoStartDate="01-JUN-2024", ipoEndDate="05-JUN-2024",
        listingDate="14-JUN-2024",
    )
    parsed = parse_past([[trust, reit]], SINCE, TODAY)
    assert [issue.kind for issue in parsed.issues] == ["ipo", "ipo"]
    assert parsed.issues[0].price_low == D("99") and parsed.issues[0].price_high == D("100")
    bse = parse_bse_listings({"Table": [
        bse_row("Example Trust Ltd", 99.0, "2024-01-10T00:00:00", 101.0),
        bse_row("Northwind Trust Limited", 99.0, "2024-06-10T00:00:00", 102.0),
    ]})
    assert mainboard(parsed, bse) == ()


def test_a_lower_case_iv_is_the_same_trust_and_a_lower_case_eq_stays_the_share():
    trust = past_row(companyName="Example Trust Limited", symbol="EXTRUST", securityType="iv",
                     ipoStartDate="01-JAN-2024", ipoEndDate="05-JAN-2024", listingDate="10-JAN-2024")
    parsed = parse_past([[trust]], SINCE, TODAY)
    assert one(parsed).security_type == "IV"
    bse = parse_bse_listings({"Table": [bse_row("Example Trust Limited", 99.0, "2024-01-10T00:00:00", 101.0)]})
    assert mainboard(parsed, bse) == ()
    share = past_row(securityType="eq")
    got = parse_past([[share]], SINCE, TODAY)
    assert one(got).security_type == "EQ"
    listed = parse_bse_listings({"Table": [bse_row(price=200.00)]})
    board = mainboard(got, listed)
    assert len(board) == 1 and board[0].symbol == "EXFOODS" and board[0].recovered is False
    assert board[0].price == D("114")


def test_one_unreadable_row_is_returned_and_the_others_are_kept():
    good1 = past_row(symbol="AAA", ipoStartDate="02-JAN-2019", ipoEndDate="04-JAN-2019", listingDate="11-JAN-2019")
    bad_date = past_row(symbol="BAD", ipoStartDate="32-OCT-2019")
    leap = past_row(symbol="LEAP", ipoStartDate="29-FEB-2024", ipoEndDate="01-MAR-2024", listingDate="08-MAR-2024")
    not_leap = past_row(symbol="NOLEAP", ipoStartDate="29-FEB-2019")
    good2 = past_row(symbol="ZZZ", ipoStartDate="03-MAR-2019", ipoEndDate="06-MAR-2019", listingDate="14-MAR-2019")
    nameless = past_row(companyName=_DROP, company=_DROP, symbol="NONAME")
    parsed = parse_past([[good1, "nope", bad_date, not_leap, leap, nameless, good2]], SINCE, TODAY)
    assert [issue.symbol for issue in parsed.issues] == ["AAA", "ZZZ", "LEAP"]
    assert parsed.issues[2].opened == date(2024, 2, 29)
    assert parsed.skipped[0] == Skipped("nope", "row is not an object")
    assert parsed.skipped[1].row is bad_date and parsed.skipped[1].reason == "opened is not a date"
    assert parsed.skipped[2].row is not_leap and parsed.skipped[2].reason == "opened is not a date"
    assert parsed.skipped[3].row is nameless and parsed.skipped[3].reason == "name is missing"


@pytest.mark.parametrize("price", [114.0, True, False])
def test_a_float_or_bool_price_is_skipped_and_the_next_row_is_kept(price):
    bad = past_row(issuePrice=price)
    good = past_row(symbol="GOOD", ipoStartDate="02-JAN-2019", ipoEndDate="04-JAN-2019", listingDate="10-JAN-2019")
    parsed = parse_past([[bad, good]], SINCE, TODAY)
    assert [issue.symbol for issue in parsed.issues] == ["GOOD"]
    assert parsed.skipped == (Skipped(bad, "price is not a number"),)


def test_a_reversed_band_is_skipped_and_the_next_row_is_kept():
    bad = past_row(priceRange="Rs.114 to Rs.108")
    good = past_row(symbol="GOOD", ipoStartDate="02-JAN-2019", ipoEndDate="04-JAN-2019", listingDate="10-JAN-2019")
    parsed = parse_past([[good, bad]], SINCE, TODAY)
    assert [issue.symbol for issue in parsed.issues] == ["GOOD"]
    assert parsed.skipped == (Skipped(bad, "price range is not a band"),)


def test_past_input_that_is_not_a_list_of_lists_raises():
    with pytest.raises(ValueError, match="^replies is not a list$"):
        parse_past(past_row(), SINCE, TODAY)
    with pytest.raises(ValueError, match="^a reply is not a list$"):
        parse_past([past_row()], SINCE, TODAY)
    with pytest.raises(ValueError, match="^since is not a date$"):
        parse_past([], "2019-01-01", TODAY)
    with pytest.raises(ValueError, match="^today is not a date$"):
        parse_past([], SINCE, datetime(2026, 12, 31))


def test_the_current_sample_and_a_closed_issue_repeated_in_the_upcoming_list():
    issue = one(parse_current([[current_row()]]))
    assert issue.name == "Example Foods Limited"
    assert issue.symbol == "EXFOODS" and issue.series == "EQ" and issue.status == "Closed"
    assert issue.opened == date(2026, 10, 15) and issue.closed == date(2026, 10, 19)
    assert issue.price_low == D("665") and issue.price_high == D("700")
    assert issue.size == D("8526033")
    assert type(issue.size) is Decimal and type(issue.price_low) is Decimal
    no_float(issue)
    sized = current_row(issueEndDate=None, issuePrice=None, issueSize="8526033", status="Closed")
    priced = current_row(issueSize=None, status="Closed")
    forward = parse_current([[priced], [sized, sized]])
    backward = parse_current([[sized], [priced]])
    assert forward == backward
    assert one(forward).size == D("8526033")
    assert one(forward).closed == date(2026, 10, 19)
    assert one(forward).price_low == D("665")


def test_a_disagreed_status_keeps_closed_and_order_does_not_matter():
    active = current_row(status="Active", issueSize=None)
    closed = current_row(status="closed", issueEndDate=None, issuePrice=None, issueSize="8526033")
    forward = parse_current([[active], [closed]])
    backward = parse_current([[closed, active]])
    assert forward == backward
    issue = one(forward)
    assert issue.status == "Closed"
    assert issue.size == D("8526033")
    assert issue.closed == date(2026, 10, 19)
    forthcoming = one(parse_current([[current_row(status="Forthcoming", series="eq", issueEndDate=None)]]))
    assert forthcoming.status == "Forthcoming" and forthcoming.series == "EQ" and forthcoming.closed is None


def test_the_current_lists_leave_out_an_fpo_and_name_a_withdrawn_issue():
    fpo = current_row(symbol="EXFPO", companyName="Example Power Limited - FPO")
    gone = current_row(symbol="EXGONE", companyName="Example Works Limited - Issue Withdrawn")
    plain_copy = current_row(symbol="EXGONE", companyName="Example Works Limited", status="Active")
    kept = current_row(symbol="EXKEPT", companyName="Example Kept Limited - Special Withdrawal Option")
    parsed = parse_current([[fpo, gone, kept], [plain_copy]])
    assert [(i.symbol, i.name) for i in parsed.issues] == [("EXKEPT", "Example Kept Limited")]
    assert parsed.withdrawn == (("EXGONE", date(2026, 10, 15), "EQ"),)


def test_current_rows_out_of_order_and_one_bad_row():
    rows = [
        current_row(symbol="ZZZ", issueStartDate="02-Nov-2026", issueEndDate="04-Nov-2026"),
        current_row(symbol="AAA", issueStartDate="01-Oct-2026", issueEndDate="03-Oct-2026"),
    ]
    assert [issue.symbol for issue in parse_current([list(reversed(rows))]).issues] == ["AAA", "ZZZ"]
    bad = current_row(symbol="BAD", status="Paused")
    parsed = parse_current([[rows[1], "nope", bad, rows[0]]])
    assert [issue.symbol for issue in parsed.issues] == ["AAA", "ZZZ"]
    assert parsed.skipped == (Skipped("nope", "row is not an object"), Skipped(bad, "status is not known"))


def test_current_input_that_is_not_a_list_of_lists_raises():
    with pytest.raises(ValueError, match="^replies is not a list$"):
        parse_current({"companyName": "Example Foods Limited"})
    with pytest.raises(ValueError, match="^a reply is not a list$"):
        parse_current([current_row()])


def test_bse_prices_are_decimal_of_the_printed_float_and_the_t_is_only_the_time():
    """114.00 prints as 114.0. Decimal(114.00) prints as 114, so the text of the float has to be kept.
    10.1 is not a binary-exact value. 2019-10-24T00:00:00 is 24 October, from the digits, not from splitting on T
    before the month words have been read."""
    odd = bse_row("Odd Mills Limited", 10.0, "2020-01-15T00:00:00", 10.1)
    parsed = parse_bse_listings({"Table": [bse_row(), odd]})
    assert parsed.skipped == ()
    first, second = parsed.listings
    assert first.name == "Example Foods Limited"
    assert first.listed == date(2019, 10, 24)
    assert first.price == D("114.0") and str(first.price) == "114.0"
    assert first.listing_close == D("130.5") and str(first.listing_close) == "130.5"
    assert type(first.price) is Decimal and type(first.listing_close) is Decimal
    assert str(second.listing_close) == "10.1"
    assert str(second.listing_close) != str(D(10.1))
    no_float(parsed)
    missing = one_listing({"CompanyName": "Example Foods Limited", "ListedOn": "2019-10-24T00:00:00"})
    assert missing.price is None and missing.listing_close is None


def one_listing(row):
    parsed = parse_bse_listings({"Table": [row]})
    assert parsed.skipped == ()
    assert len(parsed.listings) == 1
    return parsed.listings[0]


def test_a_bad_bse_row_is_skipped_and_the_next_listing_is_kept():
    good = bse_row()
    missing = {"CompanyName": "Broken Mills Limited", "IssuePrice": 10.0}
    parsed = parse_bse_listings({"Table": [missing, "nope", good]})
    assert len(parsed.listings) == 1 and parsed.listings[0].name == "Example Foods Limited"
    assert parsed.skipped == (
        Skipped(missing, "listed is missing"), Skipped("nope", "row is not an object"),
    )


def test_bse_input_without_a_table_raises():
    with pytest.raises(ValueError, match="^no Table$"):
        parse_bse_listings([bse_row()])
    with pytest.raises(ValueError, match="^no Table$"):
        parse_bse_listings({})
    with pytest.raises(ValueError, match="^no Table$"):
        parse_bse_count({"NoOfIpo": 90})
    with pytest.raises(ValueError, match="^Table is not a list$"):
        parse_bse_listings({"Table": {}})
    with pytest.raises(ValueError, match="^Table is not a list$"):
        parse_bse_count({"Table": None})


def test_the_bse_count_and_a_float_count_keep_the_printed_number():
    got = parse_bse_count({"Table": [{"NoOfIpo": 90, "NoOfSMEIpo": 68}]})
    assert got == BseCountList(BseCount(D("90"), D("68")), ())
    assert type(got.count.ipo) is Decimal and type(got.count.sme) is Decimal
    odd = parse_bse_count({"Table": [{"NoOfIpo": 10.1, "NoOfSMEIpo": 68}]})
    assert str(odd.count.ipo) == "10.1" and str(odd.count.ipo) != str(D(10.1))
    missing = parse_bse_count({"Table": [{"NoOfIpo": 90}]})
    assert missing.count is None
    assert missing.skipped[0].reason == "sme count is missing"
    extra = parse_bse_count({"Table": [
        {"NoOfIpo": "many", "NoOfSMEIpo": 1},
        {"NoOfIpo": 90, "NoOfSMEIpo": 68},
        {"NoOfIpo": 1, "NoOfSMEIpo": 2},
    ]})
    assert extra.count == BseCount(D("90"), D("68"))
    assert [item.reason for item in extra.skipped] == ["ipo count is not a number", "extra count row"]


def test_an_eq_ipo_keeps_the_nse_price_when_bse_has_another_price():
    past = parse_past([[past_row(securityType="Be")]], SINCE, TODAY)
    assert one(past).security_type == "BE"
    bse = parse_bse_listings({"Table": [bse_row(price=200.00, close=210.0)]})
    board = mainboard(past, bse)
    assert mainboard(past.issues, bse.listings) == board
    assert len(board) == 1
    assert board[0].symbol == "EXFOODS" and board[0].recovered is False and board[0].security_type == "BE"
    assert board[0].price == D("114")
    assert board[0].listed == date(2019, 10, 24)


def test_a_bond_price_with_no_share_listing_in_the_window_is_not_recovered():
    bond = past_row(
        companyName="Example Foods Limited", symbol="EXFOODS30", securityType="N0", ipoStartDate="01-MAR-2024",
        ipoEndDate="05-MAR-2024", issuePrice="1000", priceRange="Rs.1000", listingDate="20-MAR-2024",
    )
    parsed = parse_past([[bond]], SINCE, TODAY)
    assert one(parsed).kind == "ipo"
    assert one(parsed).price == D("1000")
    assert one(parsed).price_low == D("1000")
    other = parse_bse_listings({"Table": [bse_row("Other Mills Limited", 1000.0, "2024-03-10T00:00:00", 1000.0)]})
    assert mainboard(parsed, other) == ()
    late = parse_bse_listings({"Table": [bse_row("Example Foods Limited", 114.0, "2024-04-05T00:00:00", 120.0)]})
    assert (date(2024, 4, 5) - date(2024, 3, 5)).days == 31
    assert mainboard(parsed, late) == ()


@pytest.mark.parametrize("listed,kept", [
    ("2020-06-01T00:00:00", True),
    ("2020-07-01T00:00:00", True),
    ("2020-07-02T00:00:00", False),
    ("2020-05-31T00:00:00", False),
])
def test_recovery_is_the_close_day_through_the_30th_day(listed, kept):
    past = parse_past([[misfile()]], SINCE, TODAY)
    bse = parse_bse_listings({"Table": [bse_row("The Paper Kite Company Pvt Ltd", 148.00, listed, 160.5)]})
    board = mainboard(past, bse)
    if not kept:
        assert board == ()
        return
    assert len(board) == 1
    issue = board[0]
    assert issue.recovered is True and issue.symbol is None and issue.kind == "ipo"
    assert issue.security_type == "N0"
    assert issue.name == "Paper Kite Limited"
    assert issue.opened == date(2020, 5, 20) and issue.closed == date(2020, 6, 1)
    assert issue.price == D("148.0") and str(issue.price) == "148.0"
    assert issue.price != D("1000")
    assert issue.price_low == D("140") and issue.price_high == D("150")
    assert issue.listed == date.fromisoformat(listed[:10])
    assert issue.listed != date(2021, 1, 15)
    no_float(issue)


def test_the_closer_bse_listing_wins_and_the_same_day_keeps_the_earlier_row():
    past = parse_past([[misfile()]], SINCE, TODAY)
    wide = parse_bse_listings({"Table": [
        bse_row("Paper Kite Ltd", 10.00, "2020-07-01T00:00:00", 11.0),
        bse_row("Paper Kite Ltd", 20.00, "2020-06-03T00:00:00", 21.0),
    ]})
    assert mainboard(past, wide)[0].price == D("20.0")
    assert mainboard(past, wide)[0].listed == date(2020, 6, 3)
    same_day = parse_bse_listings({"Table": [
        bse_row("Paper Kite Ltd", 10.00, "2020-06-03T00:00:00", 11.0),
        bse_row("Paper Kite Ltd", 20.00, "2020-06-03T00:00:00", 21.0),
    ]})
    assert mainboard(past, same_day)[0].price == D("10.0")


def test_the_same_company_and_opening_is_recovered_once_from_the_earlier_symbol():
    early = misfile(symbol="AAAA24", securityType="E1", ipoEndDate="01-JUN-2020")
    late = misfile(symbol="ZZZZ24", securityType="W1", ipoEndDate="01-AUG-2020")
    past = parse_past([[late, early]], SINCE, TODAY)
    bse = parse_bse_listings({"Table": [
        bse_row("Paper Kite Limited", 222.00, "2020-08-01T00:00:00", 230.0),
        bse_row("Paper Kite Limited", 111.00, "2020-06-01T00:00:00", 120.0),
    ]})
    board = mainboard(past, bse)
    assert len(board) == 1
    assert board[0].recovered is True and board[0].symbol is None
    assert board[0].price == D("111.0")
    assert board[0].security_type == "E1"
    assert board[0].closed == date(2020, 6, 1)
    reversed_board = mainboard(parse_past([[early, late]], SINCE, TODAY), bse)
    assert reversed_board == board
    # The earlier symbol has no listing in the window, so the later symbol is the one recovered.
    missed = misfile(symbol="AAAA24", securityType="E1", ipoEndDate="25-MAY-2020")
    caught = misfile(symbol="ZZZZ24", securityType="W1", ipoEndDate="01-AUG-2020")
    august = parse_bse_listings({"Table": [bse_row("Paper Kite Limited", 148.00, "2020-08-05T00:00:00", 150.0)]})
    once = mainboard(parse_past([[missed, caught]], SINCE, TODAY), august)
    assert len(once) == 1 and once[0].security_type == "W1" and once[0].price == D("148.0")


def test_an_eq_row_for_the_same_dates_blocks_recovery_and_another_year_does_not():
    equity = past_row(
        companyName="Paper Kite Limited", symbol="PKITE", ipoStartDate="20-MAY-2020", ipoEndDate="01-JUN-2020",
        issuePrice="150", priceRange="Rs.140 to Rs.150", listingDate="10-JUN-2020",
    )
    past = parse_past([[misfile(), equity]], SINCE, TODAY)
    bse = parse_bse_listings({"Table": [bse_row("Paper Kite Ltd", 148.00, "2020-06-05T00:00:00", 155.0)]})
    board = mainboard(past, bse)
    assert [(issue.symbol, issue.recovered, issue.price) for issue in board] == [("PKITE", False, D("150"))]
    later = past_row(
        companyName="Paper Kite Limited", symbol="PKITE", ipoStartDate="02-FEB-2021", ipoEndDate="05-FEB-2021",
        issuePrice="80", priceRange="Rs.70 to Rs.80", listingDate="15-FEB-2021",
    )
    both = parse_past([[later, misfile()]], SINCE, TODAY)
    recovered = mainboard(both, bse)
    assert [(issue.opened, issue.symbol, issue.recovered, issue.price) for issue in recovered] == [
        (date(2020, 5, 20), None, True, D("148.0")),
        (date(2021, 2, 2), "PKITE", False, D("80")),
    ]
    assert counts_by_year(recovered) == {2020: 1, 2021: 1}
    assert counts_by_year(both)[2021] == 2


def test_other_security_types_can_be_recovered_and_sme_cannot():
    other = misfile(securityType="Z9", symbol="PKITEZ")
    sme = past_row(
        companyName="Small Kite Limited", symbol="SKITE", securityType="SME", ipoStartDate="20-MAY-2020",
        ipoEndDate="01-JUN-2020", issuePrice="40", priceRange="Rs.35 to Rs.40", listingDate="10-JUN-2020",
    )
    past = parse_past([[sme, other]], SINCE, TODAY)
    bse = parse_bse_listings({"Table": [
        bse_row("Paper Kite Ltd", 148.00, "2020-06-05T00:00:00", 155.0),
        bse_row("Small Kite Ltd", 40.00, "2020-06-05T00:00:00", 44.0),
    ]})
    board = mainboard(past, bse)
    assert len(board) == 1
    assert board[0].recovered is True and board[0].security_type == "Z9" and board[0].symbol is None
    assert one(parse_past([[sme]], SINCE, TODAY)).kind == "ipo"


def test_a_recovered_listing_is_counted_in_the_bse_year():
    past = parse_past([[misfile()]], SINCE, TODAY)
    bse = parse_bse_listings({"Table": [bse_row("Paper Kite Ltd", 148.00, "2020-06-18T00:00:00", 160.0)]})
    board = mainboard(past, bse)
    assert counts_by_year(past) == {2021: 1}
    assert counts_by_year(board) == {2020: 1}
    assert counts_by_year(past) == counts_by_year(past.issues)
    opened = past_row(ipoStartDate="20-DEC-2019", ipoEndDate="24-DEC-2019", listingDate="06-JAN-2020")
    assert counts_by_year(parse_past([[opened]], SINCE, TODAY)) == {2020: 1}


def test_a_missing_close_is_not_recovered_and_an_equity_without_a_close_stays():
    bond = misfile(ipoEndDate=None)
    past = parse_past([[bond]], SINCE, TODAY)
    bse = parse_bse_listings({"Table": [bse_row("Paper Kite Ltd", 148.00, "2020-06-05T00:00:00", 155.0)]})
    assert mainboard(past, bse) == ()
    equity = one(parse_past([[past_row(ipoEndDate=None)]], SINCE, TODAY))
    assert equity.closed is None and equity.kind == "ipo"
    board = mainboard(parse_past([[past_row(ipoEndDate=None)]], SINCE, TODAY), empty_bse())
    assert len(board) == 1 and board[0].closed is None and board[0].symbol == "EXFOODS"


def test_count_gap_is_the_signed_decimal_fraction_of_bse():
    assert count_gap(5, 4) == D("0.25")
    assert count_gap(4, 4) == D("0")
    assert count_gap(0, 4) == D("-1")
    assert count_gap(D("10"), 8) == D("0.25")
    assert count_gap(1, 3) == (D(1) - D(3)) / D(3)
    assert count_gap(1, 3) != D((1 - 3) / 3)
    assert type(count_gap(1, 3)) is Decimal
    ours = counts_by_year(mainboard(
        parse_past([[past_row()]], SINCE, TODAY), empty_bse(),
    ))[2019]
    bse = parse_bse_count({"Table": [{"NoOfIpo": 4, "NoOfSMEIpo": 1}]}).count.ipo
    assert ours == 1
    assert count_gap(ours, bse) == D("-0.75")
    with pytest.raises(ValueError, match="^bse count is zero$"):
        count_gap(5, 0)
    with pytest.raises(ValueError, match="^bse count is zero$"):
        count_gap(D("5"), D("0"))
    with pytest.raises(ValueError, match="not a decimal"):
        count_gap(1.0, 4)
    with pytest.raises(ValueError, match="not a decimal"):
        count_gap(True, 4)


def test_results_are_frozen():
    issue = one(parse_past([[past_row()]], SINCE, TODAY))
    with pytest.raises(dataclasses.FrozenInstanceError):
        issue.price = D("1")
    skipped = parse_past([["nope"]], SINCE, TODAY).skipped[0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        skipped.reason = "other"
    board = mainboard(parse_past([[past_row()]], SINCE, TODAY), empty_bse())[0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        board.recovered = False


def test_a_price_below_the_band_is_other_when_the_bond_gap_does_not_apply():
    """450 against a band of 1000, listed 33 days after the close, is other. The bond gap is more than 60."""
    row = past_row(issuePrice="450", priceRange="Rs 1000", ipoStartDate="05-JAN-2026", ipoEndDate="08-JAN-2026",
                   listingDate="10-FEB-2026")
    issue = one(parse_past([[row]], SINCE, TODAY))
    assert (issue.listed - issue.closed).days == 33
    assert issue.kind == "other"
    assert issue.price == D("450") and issue.price_low == D("1000") and issue.price_high == D("1000")
    bse = parse_bse_listings({"Table": [bse_row("Example Foods Limited", 450.0, "2026-02-10T00:00:00", 460.0)]})
    assert mainboard(parse_past([[row]], SINCE, TODAY), bse) == ()
    be = past_row(securityType="be", issuePrice="450", priceRange="Rs 1000", ipoStartDate="05-JAN-2026",
                  ipoEndDate="08-JAN-2026", listingDate="10-FEB-2026")
    assert one(parse_past([[be]], SINCE, TODAY)).kind == "other"
    assert one(parse_past([[be]], SINCE, TODAY)).security_type == "BE"
    # The same price on the closing day is still other: the price rule does not wait for a later listing.
    on_close = past_row(issuePrice="450", priceRange="Rs 1000", ipoStartDate="05-JAN-2026",
                        ipoEndDate="08-JAN-2026", listingDate="08-JAN-2026")
    assert one(parse_past([[on_close]], SINCE, TODAY)).kind == "other"
    # A price equal to the low end is an ipo, including one listed on the closing day.
    at_low = past_row(issuePrice="1000", priceRange="Rs 1000", ipoStartDate="05-JAN-2026",
                      ipoEndDate="08-JAN-2026", listingDate="10-FEB-2026")
    assert one(parse_past([[at_low]], SINCE, TODAY)).kind == "ipo"
    at_low_today = past_row(issuePrice="615", priceRange="Rs.615 to Rs.650", ipoStartDate="24-MAR-2022",
                            ipoEndDate="28-MAR-2022", listingDate="28-MAR-2022")
    assert one(parse_past([[at_low_today]], SINCE, TODAY)).kind == "ipo"
    # More than 60 days below the band is still a bond, not other.
    bond = past_row(issuePrice="10", priceRange="Rs 1000", ipoStartDate="18-DEC-2024", ipoEndDate="23-DEC-2024",
                    listingDate="22-SEP-2025")
    assert one(parse_past([[bond]], SINCE, TODAY)).kind == "bond"
    assert (date(2025, 9, 22) - date(2024, 12, 23)).days == 273
    # No listing date yet, and today is still inside the 30 days, so a price below the band is other.
    waiting = past_row(issuePrice="34", priceRange="Rs.615 to Rs.650", ipoStartDate="01-JAN-2024",
                       ipoEndDate="01-JAN-2024", listingDate=None)
    assert one(parse_past([[waiting]], date(2024, 1, 1), date(2024, 1, 31))).kind == "other"
    # The day after that 30 is withdrawn, which wins over other.
    assert one(parse_past([[waiting]], date(2024, 1, 1), date(2024, 2, 1))).kind == "withdrawn"


def test_a_listing_before_the_close_is_other_and_the_close_day_stays_an_ipo():
    """Price 34, band 615 to 650, closed 28 March 2022, listed 2 January 2003, is other."""
    both = past_row(securityType="BE", issuePrice="34", priceRange="Rs.615 to Rs.650", ipoStartDate="24-MAR-2022",
                    ipoEndDate="28-MAR-2022", listingDate="02-JAN-2003")
    issue = one(parse_past([[both]], SINCE, TODAY))
    assert issue.kind == "other"
    assert issue.security_type == "BE"
    assert issue.price == D("34") and issue.price_low == D("615") and issue.price_high == D("650")
    assert issue.closed == date(2022, 3, 28) and issue.listed == date(2003, 1, 2)
    assert issue.listed < issue.closed
    # The date rule on its own: the price is the high end of the band, and the listing is still before the close.
    early = past_row(issuePrice="650", priceRange="Rs.615 to Rs.650", ipoStartDate="24-MAR-2022",
                     ipoEndDate="28-MAR-2022", listingDate="02-JAN-2003")
    assert one(parse_past([[early]], SINCE, TODAY)).kind == "other"
    bse = parse_bse_listings({"Table": [bse_row("Example Foods Limited", 650.0, "2022-04-07T00:00:00", 660.0)]})
    assert mainboard(parse_past([[early]], SINCE, TODAY), bse) == ()
    assert mainboard(parse_past([[both]], SINCE, TODAY), bse) == ()
    # A listing on the closing day, with a price inside the band, stays an ipo.
    same_day = past_row(issuePrice="650", priceRange="Rs.615 to Rs.650", ipoStartDate="24-MAR-2022",
                        ipoEndDate="28-MAR-2022", listingDate="28-MAR-2022")
    assert one(parse_past([[same_day]], SINCE, TODAY)).kind == "ipo"
    assert mainboard(parse_past([[same_day]], SINCE, TODAY), empty_bse())[0].recovered is False
    # IV is not an EQ or BE row, so a listing before the close does not make it other.
    trust = past_row(companyName="Example Trust Limited", symbol="EXTRUST", securityType="IV", issuePrice="650",
                     priceRange="Rs.615 to Rs.650", ipoStartDate="24-MAR-2022", ipoEndDate="28-MAR-2022",
                     listingDate="02-JAN-2003")
    assert one(parse_past([[trust]], SINCE, TODAY)).kind == "ipo"
    # A withdrawn or FPO ending wins over other. So does the bond gap.
    numbers = {"issuePrice": "34", "priceRange": "Rs.615 to Rs.650", "ipoStartDate": "24-MAR-2022",
               "ipoEndDate": "28-MAR-2022", "listingDate": "02-JAN-2003"}
    withdrawn = one(parse_past([[past_row(companyName="Example Foods Limited -Issue Withdrawn", **numbers)]],
                               SINCE, TODAY))
    fpo = one(parse_past([[past_row(companyName="Example Foods Limited - FPO", **numbers)]], SINCE, TODAY))
    assert withdrawn.kind == "withdrawn" and fpo.kind == "fpo"


def _cedar(**over):
    fields = {
        "companyName": "Cedar Mill Limited", "symbol": "CEDAR", "ipoStartDate": "12-MAR-2020",
        "ipoEndDate": "16-MAR-2020", "issuePrice": "######", "priceRange": "Rs.70 to Rs.80", "listingDate": None,
    }
    fields.update(over)
    return past_row(**fields)


_CEDAR_KEY = ("CEDAR", date(2020, 3, 12))


def test_a_fact_listed_on_1_january_2021_leaves_the_march_2020_issue_withdrawn():
    """Closed 16 March 2020. A fact listed 1 January 2021 is too late, so the issue stays withdrawn.

    The key is unused. The same symbol opened again in December 2020, with its own listing date, and is not touched.
    """
    march = _cedar(issuePrice="80")
    december = past_row(
        companyName="Cedar Mill Limited", symbol="CEDAR", ipoStartDate="10-DEC-2020", ipoEndDate="14-DEC-2020",
        issuePrice="90", priceRange="Rs.85 to Rs.90", listingDate="22-DEC-2020",
    )
    facts = {_CEDAR_KEY: Fact(date(2021, 1, 1), D("34"))}
    parsed = parse_past([[december, march]], SINCE, TODAY, facts)
    assert parsed.skipped == ()
    assert [(issue.opened, issue.kind, issue.listed, issue.price) for issue in parsed.issues] == [
        (date(2020, 3, 12), "withdrawn", None, D("80")),
        (date(2020, 12, 10), "ipo", date(2020, 12, 22), D("90")),
    ]
    assert parsed.unused == (_CEDAR_KEY,)
    assert (date(2021, 1, 1) - date(2020, 3, 16)).days == 291
    # The out-of-window fact is ignored completely, so a missing price stays missing.
    blank = parse_past([[_cedar()]], SINCE, TODAY, facts)
    assert one(blank).kind == "withdrawn" and one(blank).listed is None and one(blank).price is None
    assert blank.unused == (_CEDAR_KEY,)
    for listed in (date(2020, 3, 15), date(2020, 4, 16)):
        got = parse_past([[_cedar()]], SINCE, TODAY, {_CEDAR_KEY: Fact(listed, D("34"))})
        assert one(got).price is None and one(got).listed is None and one(got).kind == "withdrawn"
        assert got.unused == (_CEDAR_KEY,)
    assert (date(2020, 4, 16) - date(2020, 3, 16)).days == 31
    assert (date(2020, 3, 15) - date(2020, 3, 16)).days == -1


def test_a_fact_on_the_close_day_or_the_30th_day_makes_the_issue_an_ipo():
    row = _cedar(securityType="be")
    spare = ("OTHER", date(2020, 1, 2))
    on_close = {_CEDAR_KEY: Fact(date(2020, 3, 16), D("75")), spare: Fact(date(2020, 3, 16), D("1"))}
    parsed = parse_past([[row]], SINCE, TODAY, on_close)
    issue = one(parsed)
    assert issue.security_type == "BE" and issue.kind == "ipo"
    assert issue.listed == date(2020, 3, 16) and issue.price == D("75") and type(issue.price) is Decimal
    assert parsed.unused == (spare,)
    no_float(issue)
    # 15 April is 30 days after the close and 34 days after the open. The close is the clock, and the 30th day counts.
    assert (date(2020, 4, 15) - date(2020, 3, 16)).days == 30
    assert (date(2020, 4, 15) - date(2020, 3, 12)).days == 34
    filled = one(parse_past([[row]], SINCE, TODAY, {_CEDAR_KEY: Fact(date(2020, 4, 15), D("75"))}))
    assert filled.kind == "ipo" and filled.listed == date(2020, 4, 15) and filled.price == D("75")
    # A price the lists already have is kept. The fact is still used, because it supplied the listing date.
    kept = parse_past([[_cedar(issuePrice="80")]], SINCE, TODAY, {_CEDAR_KEY: Fact(date(2020, 3, 20), D("34"))})
    assert one(kept).price == D("80") and one(kept).listed == date(2020, 3, 20) and one(kept).kind == "ipo"
    assert kept.unused == ()
    # No closing date: the 0-to-30-day check cannot succeed, so the price is not taken either.
    missed = parse_past([[_cedar(ipoEndDate=None)]], SINCE, TODAY, {_CEDAR_KEY: Fact(date(2020, 3, 20), D("75"))})
    assert one(missed).price is None and one(missed).listed is None and missed.unused == (_CEDAR_KEY,)
    # A fact price of None still fills the listing. The kind is decided after that fill.
    dated = parse_past([[_cedar()]], SINCE, TODAY, {_CEDAR_KEY: Fact(date(2020, 3, 16), None)})
    assert one(dated).kind == "ipo" and one(dated).listed == date(2020, 3, 16) and one(dated).price is None
    assert dated.unused == ()
    # Price 10 against a band of 1000, filled from the fact 10 days after the close, is other, not withdrawn.
    below = parse_past([[_cedar(priceRange="Rs 1000")]], SINCE, TODAY, {_CEDAR_KEY: Fact(date(2020, 3, 26), D("10"))})
    assert (date(2020, 3, 26) - date(2020, 3, 16)).days == 10
    assert one(below).kind == "other" and one(below).price == D("10") and one(below).listed == date(2020, 3, 26)
    assert below.unused == ()


def test_a_fact_does_not_override_a_listing_date_the_lists_already_have():
    # 20 March is inside the window and earlier than the lists' 10 April. The lists' own date wins.
    facts = {_CEDAR_KEY: Fact(date(2020, 3, 20), D("34"))}
    parsed = parse_past([[_cedar(issuePrice="80", listingDate="10-APR-2020")]], SINCE, TODAY, facts)
    issue = one(parsed)
    assert issue.listed == date(2020, 4, 10) and issue.price == D("80") and issue.kind == "ipo"
    assert parsed.unused == (_CEDAR_KEY,)
    # One copy has the listing date and the other has the price. The fact fills neither, in either order.
    listed = _cedar(issuePrice="######", priceRange="-", listingDate="10-APR-2020")
    priced = _cedar(issuePrice="80", ipoEndDate=None, listingDate=None)
    forward = parse_past([[priced], [listed]], SINCE, TODAY, facts)
    backward = parse_past([[listed], [priced]], SINCE, TODAY, facts)
    assert forward == backward
    assert one(forward).listed == date(2020, 4, 10) and one(forward).price == D("80")
    assert forward.unused == (_CEDAR_KEY,)
    # A missing price stays missing: the fact is not consulted once any copy has a listing date.
    blank = parse_past([[_cedar(priceRange="-", listingDate="10-APR-2020")]], SINCE, TODAY, facts)
    assert one(blank).listed == date(2020, 4, 10) and one(blank).price is None and blank.unused == (_CEDAR_KEY,)
    trust = past_row(
        companyName="Example Trust Limited", symbol="EXTRUST", securityType="IV", ipoStartDate="12-MAR-2020",
        ipoEndDate="16-MAR-2020", issuePrice="######", priceRange="Rs.70 to Rs.80", listingDate=None,
    )
    trust_key = ("EXTRUST", date(2020, 3, 12))
    got = parse_past([[trust]], SINCE, TODAY, {trust_key: Fact(date(2020, 3, 20), D("75"))})
    assert one(got).kind == "withdrawn" and one(got).listed is None and one(got).price is None
    assert got.unused == (trust_key,)


def test_a_withdrawn_or_fpo_ending_still_wins_after_a_fact_fills_the_listing():
    facts = {_CEDAR_KEY: Fact(date(2020, 3, 20), D("75"))}
    withdrawn = parse_past([[_cedar(companyName="Cedar Mill Limited -Issue Withdrawn")]], SINCE, TODAY, facts)
    fpo = parse_past([[_cedar(companyName="Cedar Mill Limited - FPO")]], SINCE, TODAY, facts)
    assert one(withdrawn).kind == "withdrawn" and one(fpo).kind == "fpo"
    assert one(withdrawn).listed == date(2020, 3, 20) and one(withdrawn).price == D("75")
    assert one(fpo).name == "Cedar Mill Limited" and one(fpo).listed == date(2020, 3, 20)
    assert withdrawn.unused == () and fpo.unused == ()
    plain = parse_past([[_cedar(companyName="Cedar Mill Limited")]], SINCE, TODAY, facts)
    assert one(plain).kind == "ipo"
    alone = one(parse_past([[_cedar(companyName="Cedar Mill Limited")]], SINCE, TODAY))
    assert alone.kind == "withdrawn" and alone.listed is None


def test_a_fact_fills_every_unlisted_eq_or_be_issue_with_that_symbol_and_open_date():
    key = ("EXFOODS", date(2019, 10, 14))
    facts = {key: Fact(date(2019, 10, 16), D("50"))}
    eq = past_row(securityType="EQ", issuePrice="114", listingDate="24-OCT-2019")
    be = past_row(securityType="BE", issuePrice="######", priceRange="-", listingDate=None)
    parsed = parse_past([[be, eq]], SINCE, TODAY, facts)
    assert parsed.unused == ()
    by_type = {issue.security_type: issue for issue in parsed.issues}
    assert by_type["EQ"].listed == date(2019, 10, 24) and by_type["EQ"].price == D("114")
    assert by_type["BE"].listed == date(2019, 10, 16) and by_type["BE"].price == D("50") and by_type["BE"].kind == "ipo"
    both_blank = [
        past_row(securityType="EQ", issuePrice="######", priceRange="-", listingDate=None),
        past_row(securityType="BE", issuePrice="######", priceRange="-", listingDate=None),
    ]
    filled = parse_past([both_blank], SINCE, TODAY, facts)
    assert filled.unused == ()
    assert [(issue.security_type, issue.kind, issue.listed, issue.price) for issue in filled.issues] == [
        ("BE", "ipo", date(2019, 10, 16), D("50")),
        ("EQ", "ipo", date(2019, 10, 16), D("50")),
    ]


def test_facts_have_to_be_a_dict_of_symbol_open_date_and_fact():
    assert parse_past([[past_row()]], SINCE, TODAY).unused == ()
    assert parse_past([], SINCE, TODAY, {}).unused == ()
    opened = date(2019, 10, 14)
    good = Fact(date(2019, 10, 24), None)
    with pytest.raises(ValueError, match="^facts is not a dict$"):
        parse_past([], SINCE, TODAY, [good])
    with pytest.raises(ValueError, match="^fact key is not a symbol and an open date$"):
        parse_past([], SINCE, TODAY, {"EXFOODS": good})
    with pytest.raises(ValueError, match="^fact key is not a symbol and an open date$"):
        parse_past([], SINCE, TODAY, {("EXFOODS", datetime(2019, 10, 14)): good})
    with pytest.raises(ValueError, match="^fact is not a Fact$"):
        parse_past([], SINCE, TODAY, {("EXFOODS", opened): (date(2019, 10, 24), D("114"))})
    with pytest.raises(ValueError, match="^fact listed is not a date$"):
        parse_past([], SINCE, TODAY, {("EXFOODS", opened): Fact(datetime(2019, 10, 24), D("114"))})
    with pytest.raises(ValueError, match="^fact price is not a decimal$"):
        parse_past([], SINCE, TODAY, {("EXFOODS", opened): Fact(date(2019, 10, 24), 114.0)})
    with pytest.raises(ValueError, match="^fact price is not a decimal$"):
        parse_past([], SINCE, TODAY, {("EXFOODS", opened): Fact(date(2019, 10, 24), 114)})
    with pytest.raises(ValueError, match="^fact price is not a decimal$"):
        parse_past([], SINCE, TODAY, {("EXFOODS", opened): Fact(date(2019, 10, 24), True)})
    with pytest.raises(ValueError, match="^fact price is not a decimal$"):
        parse_past([], SINCE, TODAY, {("EXFOODS", opened): Fact(date(2019, 10, 24), D("NaN"))})
    unused = parse_past([], SINCE, TODAY, {
        ("ZZZ", date(2020, 5, 1)): Fact(date(2020, 5, 2), D("1")),
        ("AAA", date(2020, 5, 1)): Fact(date(2020, 5, 2), None),
        ("AAA", date(2019, 1, 1)): Fact(date(2019, 1, 2), D("2")),
    })
    assert unused.issues == () and unused.skipped == ()
    assert unused.unused == (
        ("AAA", date(2019, 1, 1)),
        ("AAA", date(2020, 5, 1)),
        ("ZZZ", date(2020, 5, 1)),
    )
    # A readable row outside the period is dropped, and its fact is unused rather than applied in silence.
    early = past_row(symbol="EARLY", ipoStartDate="31-DEC-2018", ipoEndDate="02-JAN-2019", listingDate=None)
    early_key = ("EARLY", date(2018, 12, 31))
    dropped = parse_past([[early]], SINCE, TODAY, {early_key: Fact(date(2019, 1, 10), D("10"))})
    assert dropped.issues == () and dropped.skipped == () and dropped.unused == (early_key,)
    with pytest.raises(dataclasses.FrozenInstanceError):
        good.listed = date(2019, 10, 25)


def test_an_equity_row_joins_the_eq_or_be_issue_and_the_two_fill_each_others_gaps():
    eq = past_row(securityType="EQ", issuePrice="######", priceRange="-", ipoEndDate=None, listingDate="24-OCT-2019")
    equity = past_row(securityType="EQUITY", issuePrice="114", priceRange="Rs.108 to Rs.114\r",
                      ipoEndDate="16-OCT-2019", listingDate=None)
    forward = parse_past([[eq, equity]], SINCE, TODAY)
    backward = parse_past([[equity, eq]], SINCE, TODAY)
    assert forward == backward and forward.skipped == ()
    issue = one(forward)
    assert issue.security_type == "EQ" and issue.kind == "ipo"
    assert issue.price == D("114") and issue.price_low == D("108") and issue.price_high == D("114")
    assert issue.closed == date(2019, 10, 16) and issue.listed == date(2019, 10, 24)
    # The EQUITY row is first, the partner is BE, and the stored type is BE.
    be = past_row(securityType="BE", issuePrice="######", priceRange="-", ipoEndDate=None, listingDate=None)
    alias = past_row(securityType="equity", issuePrice="114", priceRange="Rs.108 to Rs.114",
                     ipoEndDate="16-OCT-2019", listingDate="24-OCT-2019")
    joined = one(parse_past([[alias, be]], SINCE, TODAY))
    assert joined.security_type == "BE" and joined.kind == "ipo"
    assert joined.price == D("114") and joined.closed == date(2019, 10, 16) and joined.listed == date(2019, 10, 24)
    # When both an EQ and a BE issue exist, the EQUITY row joins the EQ issue.
    eq_gap = past_row(securityType="EQ", issuePrice="######", priceRange="-", listingDate=None)
    be_full = past_row(securityType="BE", issuePrice="50", priceRange="Rs.40 to Rs.50", listingDate="24-OCT-2019")
    both = parse_past([[
        past_row(securityType="Equity", issuePrice="114", listingDate="24-OCT-2019"), be_full, eq_gap,
    ]], SINCE, TODAY)
    by_type = {item.security_type: item for item in both.issues}
    assert set(by_type) == {"EQ", "BE"}
    assert by_type["EQ"].price == D("114") and by_type["EQ"].listed == date(2019, 10, 24)
    assert by_type["EQ"].kind == "ipo"
    assert by_type["EQ"].price_low == D("108") and by_type["BE"].price == D("50") and by_type["BE"].price_low == D("40")
    # A withdrawn ending on the EQUITY copy still wins, and the stored type is the partner's.
    named = parse_past([[
        past_row(securityType="EQ"),
        past_row(securityType="EQUITY", companyName="Example Foods Limited -Issue Withdrawn"),
    ]], SINCE, TODAY)
    assert one(named).kind == "withdrawn" and one(named).security_type == "EQ"
    assert one(named).name == "Example Foods Limited"
    # The EQ copy's listing date wins over a fact. The EQUITY copy does not open a second issue for that fact.
    listed = past_row(securityType="EQ", listingDate="24-OCT-2019", issuePrice="114")
    unlisted = past_row(securityType="EQUITY", listingDate=None, issuePrice="######", priceRange="-")
    key = ("EXFOODS", date(2019, 10, 14))
    kept = parse_past([[unlisted, listed]], SINCE, TODAY, {key: Fact(date(2019, 10, 20), D("50"))})
    assert one(kept).security_type == "EQ" and one(kept).listed == date(2019, 10, 24) and one(kept).price == D("114")
    assert kept.unused == (key,)


def test_an_equity_row_with_no_partner_is_stored_as_eq_and_is_not_recovered():
    issue = one(parse_past([[past_row(securityType="Equity")]], SINCE, TODAY))
    assert issue.security_type == "EQ" and issue.kind == "ipo" and issue.symbol == "EXFOODS"
    spaced = one(parse_past([[past_row(securityType=" equity ")]], SINCE, TODAY))
    assert spaced.security_type == "EQ"
    bare = past_row(securityType="EQUITY", issuePrice="######", priceRange="-", listingDate=None)
    full = past_row(securityType="equity", issuePrice="114", priceRange="Rs.108 to Rs.114", listingDate="24-OCT-2019")
    joined = one(parse_past([[bare, full]], SINCE, TODAY))
    assert joined.security_type == "EQ" and joined.price == D("114") and joined.listed == date(2019, 10, 24)
    # A later opening of the same symbol stays a second issue, stored as EQ.
    later = past_row(securityType="EQUITY", ipoStartDate="08-JAN-2020", ipoEndDate="10-JAN-2020",
                     listingDate="20-JAN-2020", issuePrice="80", priceRange="Rs.70 to Rs.80")
    separate = parse_past([[past_row(), later]], SINCE, TODAY)
    assert [(item.opened, item.security_type, item.price) for item in separate.issues] == [
        (date(2019, 10, 14), "EQ", D("114")),
        (date(2020, 1, 8), "EQ", D("80")),
    ]
    # No listing date of its own: once it is stored as EQ, a fact in the window can fill it.
    unlisted = past_row(securityType="EQUITY", issuePrice="######", priceRange="Rs.108 to Rs.114", listingDate=None)
    key = ("EXFOODS", date(2019, 10, 14))
    filled = parse_past([[unlisted]], SINCE, TODAY, {key: Fact(date(2019, 10, 24), D("114"))})
    assert one(filled).security_type == "EQ" and one(filled).kind == "ipo"
    assert one(filled).listed == date(2019, 10, 24) and one(filled).price == D("114")
    assert filled.unused == ()
    # The row can look like a bond misfile. It is still an EQ issue, so a BSE listing does not recover it.
    misfiled = past_row(
        companyName="Bright Loom Limited", symbol="BRLOOM", securityType="EQUITY", ipoStartDate="20-MAY-2020",
        ipoEndDate="01-JUN-2020", issuePrice="1000", priceRange="Rs.140 to Rs.150", listingDate="15-JAN-2021",
    )
    parsed = parse_past([[misfiled]], SINCE, TODAY)
    assert one(parsed).security_type == "EQ" and one(parsed).kind == "ipo" and one(parsed).price == D("1000")
    bse = parse_bse_listings({"Table": [bse_row("Bright Loom Ltd", 148.00, "2020-06-05T00:00:00", 155.0)]})
    board = mainboard(parsed, bse)
    assert len(board) == 1
    assert board[0].recovered is False and board[0].symbol == "BRLOOM" and board[0].security_type == "EQ"
    assert board[0].price == D("1000") and board[0].listed == date(2021, 1, 15)


def test_mainboard_order_follows_the_open_date_and_not_the_input_order():
    later = past_row(symbol="LATER", ipoStartDate="02-MAR-2020", ipoEndDate="05-MAR-2020", listingDate="12-MAR-2020")
    earlier = past_row(symbol="EARLY", ipoStartDate="02-JAN-2019", ipoEndDate="04-JAN-2019", listingDate="11-JAN-2019")
    forward = mainboard(parse_past([[later, earlier]], SINCE, TODAY), empty_bse())
    backward = mainboard(parse_past([[earlier, later]], SINCE, TODAY), empty_bse())
    assert forward == backward
    assert [issue.symbol for issue in forward] == ["EARLY", "LATER"]
