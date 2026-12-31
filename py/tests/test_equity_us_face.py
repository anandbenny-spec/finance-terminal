"""The filed balance sheet's cash and debt (ft/equity/face.py): the reader, the reading and the load check.

Each sheet below is an excerpt of the company's balance sheet for the quarter to 30 Sep 2026 (Coca-Cola: 2 Oct 2026),
as SEC renders it (R page): the elements, members, captions and figures of the cash and debt lines, in USD millions.
Read from the 10-Qs on 31 Dec 2026 (the figures also on each sheet's rendered page); the loader had these blank or
wrong."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from ft.equity import face
from ft.equity import metrics as mx
from ft.equity import us_inputs as ui
from ft.jobs.tasks.equity_us_filings import UsFilings

END = date(2026, 9, 30)
FP, MPE = "cat_FinancialProductsMember", "cat_MachineryPowerEnergyMember"
RULES = face.load_rules()


def M(n):
    return Decimal(n) * 1_000_000


def page(rows, title="Consolidated Balance Sheet - USD ($) $ in Millions", footnotes=False, end="Sep. 30, 2026") -> bytes:
    """An R page: `rows` of (element "taxonomy_Name", caption, figure or None), or ("axis", axis, member) headers."""
    note = '<td class="th"><sup></sup></td>' if footnotes else ""
    head = (f'<table class="report"><tr><th class="tl"><div><strong>{title}</strong></div></th>'
            f'<th class="th"><div>{end}</div></th><th class="th"><div>Dec. 31, 2025</div></th></tr>')
    out = [head]
    for row in rows:
        if row[0] == "axis":
            _, axis, member = row
            ref, caption, cells = f"{axis}={member}", member, '<td class="text">&#160;</td><td class="text">&#160;</td>'
        else:
            ref, caption, v = row
            shown = "" if v is None else f"$ {v:,}"
            cells = f'<td class="nump">{shown}<span></span></td><td class="nump">1<span></span></td>'
        out.append(f'<tr><td class="pl "><a class="a" href="javascript:void(0);" onclick="Show.showAR( this, '
                   f"'defref_{ref}', window );\">{caption}</a></td>{note}{cells}</tr>")
    return ("<html><body>" + "".join(out) + "</table></body></html>").encode()


SHEETS = {
    "CAT": page([
        ("us-gaap_CashAndCashEquivalentsAtCarryingValue", "Cash and cash equivalents", 7929),
        ("us-gaap_NotesAndLoansReceivableNetCurrent", "Receivables – finance", 11051),
        ("axis", "srt_ProductOrServiceAxis", FP),
        ("us-gaap_ShortTermBorrowings", "Short-term borrowings", 4855),
        ("us-gaap_LongTermDebtAndCapitalLeaseObligationsCurrent", "Long-term debt due within one year", 8144),
        ("us-gaap_LongTermDebtAndCapitalLeaseObligations", "Long-term debt due after one year", 21552),
        ("axis", "srt_ProductOrServiceAxis", MPE),
        ("us-gaap_LongTermDebtAndCapitalLeaseObligationsCurrent", "Long-term debt due within one year", 36),
        ("us-gaap_LongTermDebtAndCapitalLeaseObligations", "Long-term debt due after one year", 10614),
    ]),
    "GS": page([
        ("us-gaap_CashAndCashEquivalentsAtCarryingValue", "Cash and cash equivalents", 176767),
        ("us-gaap_OtherSecuredFinancings", "Other secured financings (includes $33,111 at fair value)", 33355),
        ("gs_UnsecuredShortTermBorrowingsIncludingCurrentPortionOfUnsecuredLongTermBorrowings",
         "Unsecured short-term borrowings (includes $80,742 and $59,758 at fair value)", 92346),
        ("us-gaap_UnsecuredLongTermDebt", "Unsecured long-term borrowings (includes $143,897 at fair value)", 352470),
    ]),
    "JPM": page([
        ("us-gaap_CashAndDueFromBanks", "Cash and due from banks", 21259),
        ("us-gaap_InterestBearingDepositsInBanks", "Deposits with banks", 305012),
        ("us-gaap_ShortTermBorrowings", "Short-term borrowings (included $29,251 and $32,460 at fair value)", 71339),
        ("us-gaap_LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
         "Long-term debt (included $159,396 and $134,559 at fair value)", 460160),
    ], footnotes=True),
    "AXP": page([
        ("us-gaap_CashAndDueFromBanks", "Cash and due from banks", 3669),
        ("us-gaap_CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
         "Total cash and cash equivalents (includes restricted cash: 2026, $166; 2025, $169)", 43203),
        ("us-gaap_ShortTermBorrowings", "Short-term borrowings", 1415),
        ("us-gaap_LongTermDebt", "Long-term debt (includes debt issued by consolidated VIEs: 2026, $12,177)", 58538),
    ]),
    "TRV": page([
        ("us-gaap_Cash", "Cash (including restricted cash of $87 and $84)", 766),
        ("us-gaap_DebtLongtermAndShorttermCombinedAmount", "Debt", 9813),
    ]),
    "CVX": page([
        ("cvx_CashAndCashEquivalentsExcludingTimeDeposits", "Cash and cash equivalents", 12804),
        ("us-gaap_ShortTermBorrowings", "Short-term debt", 731),
        ("us-gaap_LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "Long-term debt", 32803),
    ], footnotes=True),
    "KO": page([
        ("us-gaap_CashAndCashEquivalentsAtCarryingValue", "Cash and cash equivalents", 13454),
        ("us-gaap_CashCashEquivalentsAndShortTermInvestments", "Total Cash, Cash Equivalents and Short-Term Investments",
         13685),
        ("us-gaap_NotesAndLoansPayable", "Loans and notes payable", 73),
        ("us-gaap_LongTermDebtAndCapitalLeaseObligationsCurrent", "Current maturities of long-term debt", 4923),
        ("us-gaap_LongTermDebtAndCapitalLeaseObligations", "Long-term debt", 36623),
    ]),
}

# ticker: (what the loader had from company facts, what the sheet says), USD millions
CASES = {
    "CAT": ({"cash": 7929},
            {"cash": 7929, "borrowings_current": 4855 + 8144 + 36, "borrowings_noncurrent": 21552 + 10614}),
    "GS": ({"cash": 176767},
           {"cash": 176767, "borrowings_current": 92346, "borrowings_noncurrent": 352470}),
    "JPM": ({"cash": 326271, "borrowings_current": 71339},
            {"cash": 326271, "borrowings_current": 71339, "borrowings_noncurrent": 460160}),
    "AXP": ({"cash": 43203, "borrowings_current": 1415},
            {"cash": 43203, "borrowings_current": 1415, "borrowings_noncurrent": 58538}),
    "TRV": ({"cash": 766}, {"cash": 766, "borrowings_total": 9813}),
    "CVX": ({"cash": 13919, "borrowings_current": 731},
            {"cash": 12804, "borrowings_current": 731, "borrowings_noncurrent": 32803}),
    "KO": ({"cash": 13454, "borrowings_current": 4923, "borrowings_noncurrent": 36623},
           {"cash": 13454, "borrowings_current": 4996, "borrowings_noncurrent": 36623}),
}


def fixed(ticker):
    values = {k: M(v) for k, v in CASES[ticker][0].items()}
    tags: dict = {}
    face.apply(values, tags, face.parse(SHEETS[ticker]), RULES, ticker)
    return values, tags


@pytest.mark.parametrize("ticker", CASES)
def test_the_load_check_fails_on_what_the_loader_had(ticker):
    stored = {k: M(v) for k, v in CASES[ticker][0].items()}
    assert face.check(face.parse(SHEETS[ticker]), stored)


@pytest.mark.parametrize("ticker", CASES)
def test_cash_and_debt_are_the_balance_sheets(ticker):
    values, _ = fixed(ticker)
    assert values == {k: M(v) for k, v in CASES[ticker][1].items()}
    assert face.check(face.parse(SHEETS[ticker]), values) == []


def test_the_tags_say_what_was_read_and_added():
    _, cat = fixed("CAT")
    assert cat["borrowings_noncurrent"] == ("LongTermDebtAndCapitalLeaseObligations (FinancialProducts + "
                                            "MachineryPowerEnergy: the sum of the filed segment lines)")
    _, ko = fixed("KO")
    assert ko["borrowings_current"].endswith("(the sum of the balance sheet's lines)")
    _, trv = fixed("TRV")
    assert trv["borrowings_current"].startswith("in borrowings_total")
    _, cvx = fixed("CVX")
    assert cvx["cash"] == "cvx:CashAndCashEquivalentsExcludingTimeDeposits"


def test_a_title_that_gives_the_share_scale_first_keeps_the_money_scale():
    sheet = face.parse(page([("us-gaap_DebtCurrent", "Debt", 5)],
                            title="Balance Sheets - USD ($) shares in Millions, $ in Millions"))
    assert sheet.lines[0].value == M(5) and sheet.end == END


def test_a_segment_split_is_added_only_for_a_company_named_for_it():
    got = face.debt(face.parse(SHEETS["CAT"]), RULES, "XYZ")
    assert got["borrowings_current"].value is None and "only by segment" in got["borrowings_current"].how


def test_a_borrowing_line_no_list_names_holds_the_debt_and_never_reads_as_none():
    sheet = face.parse(page([("us-gaap_DebtCurrent", "Short-term debt", 5),
                             ("zz_FundingNotes", "Borrowings under funding notes", 7)]))
    values, tags = {"borrowings_current": M(5)}, {}
    face.apply(values, tags, sheet, RULES, "XYZ")
    assert "borrowings_current" not in values and tags["borrowings_current"].startswith("held: ")
    f = mx.Fin(1, "consolidated", "instant", None, END, {"total_equity": M(1)}, tags, "us_gaap")
    with pytest.raises(mx.Held, match="wasn't read"):
        ui.debt(ui.UsCalc(), f)


def test_a_sheet_that_cant_be_read_holds_cash_and_debt():
    values, tags = {"cash": M(1), "borrowings_current": M(2), "total_equity": M(3)}, {}
    face.unread(values, tags)
    assert values == {"total_equity": M(3)}
    assert {tags[c] for c in ("cash", *face.DEBT)} == {"held: the filed balance sheet couldn't be read"}


@pytest.mark.parametrize("change, problem", [
    ({"borrowings_current": 1}, "debt is less than"),
    ({"borrowings_current": 100_000_000}, "debt is more than"),
    ({"cash": 1}, "cash differs"),
    ({"cash": None}, "cash is blank"),
])
def test_the_load_check_catches_a_row_that_is_broken(change, problem):
    values, _ = fixed("KO")
    for k, v in change.items():
        values[k] = None if v is None else M(v)
    got = face.check(face.parse(SHEETS["KO"]), values)
    assert len(got) == 1 and got[0].startswith(problem)


def test_an_older_cash_caption_is_still_the_balance_sheet_s_cash():
    cat = face.parse(page([("us-gaap_CashCashEquivalentsAndShortTermInvestments", "Cash and short-term investments", 8)]))
    assert face.cash(cat, RULES, M(8)).value == M(8)
    assert face.cash(cat, RULES, M(9)).value is None              # another figure isn't that line: held
    assert face.cash(cat, RULES, M(9), "CAT").value == M(8)       # Caterpillar's is its cash line, whatever was read
    pg = face.parse(page([("us-gaap_CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
                           "Cash, Cash Equivalents, Restricted Cash and Restricted Cash Equivalents", 7)]))
    assert face.cash(pg, RULES, M(7)).value == M(7)


def test_a_current_section_keeps_the_notes_current_debt_beside_a_long_term_line():
    rows = [("us-gaap_LongTermDebt", "Long-term debt", 50)]
    unclassified = face.debt(face.parse(page(rows)), RULES, "XYZ")
    assert unclassified["borrowings_current"].value is None and "files one line" in unclassified["borrowings_current"].how
    classified = face.debt(face.parse(page([("us-gaap_LiabilitiesCurrent", "Total current liabilities", 9), *rows])),
                           RULES, "XYZ")
    assert "borrowings_current" not in classified and classified["borrowings_noncurrent"].value == M(50)


def test_the_balance_sheet_is_found_in_the_filing_summary():
    summary = (b"<FilingSummary><MyReports>"
               b"<Report><LongName>1 - Document - Cover</LongName><ShortName>Cover</ShortName><HtmlFileName>R1.htm</HtmlFileName></Report>"
               b"<Report><LongName>2 - Statement - Consolidated Financial Position (Parenthetical)</LongName>"
               b"<ShortName>Consolidated Financial Position (Parenthetical)</ShortName><HtmlFileName>R3.htm</HtmlFileName></Report>"
               b"<Report><LongName>3 - Statement - Consolidated Statement of Financial Position</LongName>"
               b"<ShortName>Consolidated Statement of Financial Position</ShortName><HtmlFileName>R4.htm</HtmlFileName></Report>"
               b"</MyReports></FilingSummary>")
    assert face.balance_report(summary) == "R4.htm"
    with pytest.raises(face.FaceError):
        face.balance_report(b"<FilingSummary/>")


def test_a_total_beside_its_own_lines_isnt_counted_twice():
    rows = [("us-gaap_ShortTermBorrowings", "Short-term debt", 10), ("us-gaap_LongTermDebtNoncurrent", "Long-term debt", 20),
            ("zz_TotalDebt", "Total debt", 30)]
    sheet = face.parse(page(rows))
    assert face.check(sheet, {"borrowings_current": M(10), "borrowings_noncurrent": M(20)}) == []
    three = face.parse(page([("us-gaap_LiabilitiesCurrent", "Total current liabilities", 99),
                             ("us-gaap_LongTermDebt", "Long-term debt", 50),
                             ("us-gaap_LongTermDebtCurrent", "Current portion of long-term debt", 5),
                             ("us-gaap_LongTermDebtNoncurrent", "Long-term debt, less current portion", 45)]))
    got = face.debt(three, RULES, "XYZ")
    assert (got["borrowings_current"].value, got["borrowings_noncurrent"].value) == (M(5), M(45))
    assert face.check(three, {c: f.value for c, f in got.items()}) == []
    one_line = face.parse(page([("us-gaap_LongTermDebtNoncurrent", "Long-term debt", 20),
                                ("zz_TotalDebt", "Total debt", 20)]))
    assert face.check(one_line, {"borrowings_noncurrent": M(20)}) == []


@pytest.mark.parametrize("caption", ["Senior notes", "Debentures", "Convertible notes", "Subordinated notes",
                                     "Senior secured notes, net", "Senior unsecured notes", "Debenture"])
def test_notes_and_debentures_the_lists_dont_name_hold_the_debt(caption):
    got = face.debt(face.parse(page([("zz_Other", caption, 7)])), RULES, "XYZ")
    assert got["borrowings_noncurrent"].value is None and got["borrowings_noncurrent"].how.startswith("held: ")


def test_a_cash_line_under_an_unknown_caption_is_held_not_absent():
    sheet = face.parse(page([("us-gaap_CashAndDueFromBanks", "Cash on hand", 4)]))
    assert face.cash(sheet, face.Rules(*[()] * len(face.Rules.__dataclass_fields__)), None).value is None
    no_cash_line = face.parse(page([("us-gaap_DebtCurrent", "Debt", 1)]))
    assert face.cash(no_cash_line, RULES, None) is None
    assert face.cash(no_cash_line, RULES, M(3)) is None           # the filed figure stands


def test_the_loader_names_a_balance_sheet_it_couldnt_read():
    values, tags = {"cash": M(1), "total_assets": M(9)}, {}
    built = SimpleNamespace(period_end=END, filing=SimpleNamespace(cik=1, accn="0000000001-26-000001"),
                            rows=[SimpleNamespace(period_kind="instant", values=values, tags=tags)])
    x = SimpleNamespace(c=SimpleNamespace(ticker="XYZ"), sheets={}, unrendered=[], unreadable=[], uncompared={})
    f = SimpleNamespace(get=lambda url, **kw: SimpleNamespace(status=200, body=b"<FilingSummary/>"))
    UsFilings()._sheets(f, "ua", x, [built])
    assert x.unreadable == ["XYZ 2026-09-30: FilingSummary.xml lists no balance sheet statement"]
    assert "cash" not in values and tags["cash"].startswith("held: ")


def test_a_cash_or_debt_figure_that_cant_be_read_is_not_taken_for_a_blank():
    for row in (("us-gaap_CashAndCashEquivalentsAtCarryingValue", "Cash and cash equivalents", 777),
                ("us-gaap_DebtCurrent", "Short-term debt", 777)):
        with pytest.raises(face.FaceError, match="cash or debt line"):
            face.parse(page([row]).replace(b"$ 777", b"$ 777 [a]"))
    other = face.parse(page([("us-gaap_Goodwill", "Goodwill", 777)]).replace(b"$ 777", b"n/a"))
    assert other.lines[0].value is None


def test_a_held_debt_column_makes_a_debt_disagreement_a_warning():
    sheet = face.parse(page([("us-gaap_DebtCurrent", "Short-term debt", 5)]))
    stored = (None, None, None, None)                            # cash and the three debt columns
    tags = {"borrowings_noncurrent": "held: the balance sheet's cash line wasn't read"}
    tx = SimpleNamespace(execute=lambda *a: SimpleNamespace(fetchall=lambda: [("a", END, *stored, tags)]))
    x = SimpleNamespace(c=SimpleNamespace(ticker="XYZ"), entity_id=1, sheets={"a": sheet}, unrendered=[],
                        unreadable=[], uncompared={"b": "XYZ 2020-06-30"})
    lines, unread = UsFilings._balance_sheet_lines(tx, [x])
    assert lines.passed and not unread.passed
    assert "held: XYZ 2026-09-30" in unread.detail and "company facts give it: XYZ 2020-06-30" in unread.detail
