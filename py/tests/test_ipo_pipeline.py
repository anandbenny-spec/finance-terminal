"""The SEBI processing-status reader. Every company here is invented. Nothing in this file is a SEBI row."""
from datetime import date
from io import BytesIO

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from ft.ipo.pipeline import LayoutError, Row, Status, fragments, parse_status, rows_from

AS_ON = date(2026, 10, 16)
RECEIVED = date(2025, 12, 29)
LAST = date(2026, 1, 8)
HEAD_I = "I. Draft Offer Document under process in SEBI:"
HEAD_II = "II. Clarifications are sought by SEBI and response from LM is awaited:"
HEAD_III = "III) In-principle approval from Exchanges are awaited:"
HEAD_VI = "VI) Observations issued during the week:"


def piece(page, x, y, text):
    return (page, x, y, text)


def base(*extra):
    """An as-on line and the under-process heading, then whatever the test adds."""
    return [piece(1, 300, 40, "As on October 16, 2026"), piece(1, 40, 80, HEAD_I), *extra]


def cells(page, y, number, company="Example Foods Limited", lead="North Bridge Capital",
          issue="IPO (Fresh + OFS)", received="29 December 2025", last="8 January 2026",
          company_x=78.6, lead_x=197.5):
    return [
        piece(page, 56, y, str(number)),
        piece(page, company_x, y, company),
        piece(page, lead_x, y, lead),
        piece(page, 320, y, issue),
        piece(page, 392, y, received),
        piece(page, 463, y, last),
    ]


def row(section, position, company="Example Foods Limited", lead="North Bridge Capital",
        issue="IPO (Fresh + OFS)", received=RECEIVED, last_text=None, last_on=LAST):
    return Row(section, position, company, lead, issue, received, last_text, last_on)


def test_a_three_line_lead_manager_and_a_two_line_type_join_around_the_number():
    parts = base(
        piece(1, 56, 200, "1"),
        piece(1, 78.6, 200, "Example Foods"),
        piece(1, 78.6, 216, "Limited"),
        piece(1, 197.5, 188, "Alpha"),
        piece(1, 222, 188, "Capital"),
        piece(1, 197.5, 200, "Advisors"),
        piece(1, 197.5, 212, "Limited"),
        piece(1, 320, 194, "IPO (Fresh +"),
        piece(1, 320, 206, "OFS)"),
        piece(1, 392, 200, "29 December 2025"),
        piece(1, 463, 200, "8 January 2026"),
        piece(1, 100, 140, "Notes. See II. clarifications in the circular."),
    )
    status = rows_from(parts)
    assert status == Status(AS_ON, (row(
        "under_process", 1, "Example Foods Limited", "Alpha Capital Advisors Limited", "IPO (Fresh + OFS)",
    ),))


def test_a_hyphenated_type_on_one_line_stays_one_word():
    parts = base(*cells(1, 200, 1, issue=""))
    parts = [part for part in parts if part[1] != 320]
    parts.extend((
        piece(1, 320, 200, "Pre"),
        piece(1, 333.4, 200, "-"),
        piece(1, 336.8, 200, "filing"),
    ))
    assert rows_from(parts).rows[0].issue_type == "Pre-filing"


def test_a_section_runs_on_over_the_page_break_and_numbers_keep_going():
    parts = base(
        *cells(1, 200, 1, company="Example Foods Limited"),
        *cells(2, 120, 2, company="Example Drinks Limited"),
    )
    status = rows_from(parts)
    assert [row.section for row in status.rows] == ["under_process", "under_process"]
    assert [row.position for row in status.rows] == [1, 2]
    assert status.rows[1].company == "Example Drinks Limited"


def test_an_empty_section_has_no_row_and_the_next_section_starts_at_1():
    parts = base(
        *cells(1, 200, 1),
        # Ten points below the row, so distance alone would pull this heading into the company.
        piece(1, 78.6, 210, HEAD_II),
        piece(1, 40, 400, HEAD_III),
        *cells(1, 460, 1, company="Example Metals Limited"),
    )
    status = rows_from(parts)
    assert status.rows == (
        row("under_process", 1),
        row("exchange_approval", 1, "Example Metals Limited"),
    )


def test_a_heading_stored_after_its_table_still_owns_the_rows_above_it_in_the_file():
    # The heading is last in the list and first on the page. Position, not storage order, decides.
    parts = [
        *cells(1, 200, 1),
        piece(1, 300, 40, "As on October 16, 2026"),
        piece(1, 40, 80, HEAD_I),
    ]
    assert rows_from(parts).rows[0].section == "under_process"


def test_a_company_that_starts_more_than_6_points_from_the_row_above_is_rejected():
    parts = base(
        *cells(1, 200, 1),
        *cells(1, 240, 2, company_x=85.1),
    )
    with pytest.raises(LayoutError) as caught:
        rows_from(parts)
    assert caught.value.page == 1
    assert "company column" in caught.value.detail


def test_a_lead_manager_that_starts_more_than_6_points_from_the_row_above_is_rejected():
    parts = base(
        *cells(1, 200, 1),
        *cells(2, 120, 2, lead_x=204),
    )
    with pytest.raises(LayoutError) as caught:
        rows_from(parts)
    assert caught.value.page == 2
    assert "lead manager column" in caught.value.detail


def test_a_column_start_exactly_6_points_from_the_row_above_is_kept():
    parts = base(
        *cells(1, 200, 1),
        *cells(1, 240, 2, company_x=84.6, lead_x=203.5),
    )
    assert [item.position for item in rows_from(parts).rows] == [1, 2]


def test_a_skipped_number_is_rejected_on_its_page():
    parts = base(
        *cells(1, 200, 1),
        *cells(2, 120, 3),
    )
    with pytest.raises(LayoutError) as caught:
        rows_from(parts)
    assert caught.value.page == 2
    assert "do not run 1, 2, 3" in caught.value.detail


def test_each_section_starts_its_numbers_at_1():
    parts = base(
        *cells(1, 200, 1),
        *cells(1, 240, 2),
        piece(1, 40, 300, HEAD_II),
        *cells(1, 360, 1, company="Example Metals Limited"),
    )
    status = rows_from(parts)
    assert [(item.section, item.position) for item in status.rows] == [
        ("under_process", 1), ("under_process", 2), ("clarification", 1),
    ]


def test_no_as_on_date_is_rejected():
    with pytest.raises(LayoutError) as caught:
        rows_from([piece(1, 40, 80, HEAD_I), *cells(1, 200, 1)])
    assert caught.value.page == 1
    assert caught.value.detail == "no as on date"


@pytest.mark.parametrize("drop", (78.6, 197.5, 320, 392))
def test_a_row_that_lacks_a_field_is_rejected(drop):
    parts = [part for part in base(*cells(1, 200, 1)) if part[1] != drop]
    with pytest.raises(LayoutError) as caught:
        rows_from(parts)
    assert caught.value.page == 1
    assert "lacks" in caught.value.detail


def test_a_company_that_has_crossed_into_the_lead_manager_column_is_a_missing_company():
    parts = base(*cells(1, 200, 1, company_x=197.5, lead_x=320))
    with pytest.raises(LayoutError) as caught:
        rows_from(parts)
    assert caught.value.page == 1
    assert "lacks a company" in caught.value.detail


def test_a_piece_on_a_boundary_belongs_to_the_column_that_starts_there():
    parts = base(
        piece(1, 56, 200, "1"),
        piece(1, 70, 200, "Example Foods Limited"),
        piece(1, 190, 200, "North Bridge Capital"),
        piece(1, 318, 200, "IPO (Fresh + OFS)"),
        piece(1, 385, 200, "29 December 2025"),
        piece(1, 455, 200, "8 January 2026"),
    )
    assert rows_from(parts).rows == (row("under_process", 1),)


def test_sept_and_a_three_letter_month_are_dates():
    parts = base(*cells(1, 200, 1, received="29 Sept 2025", last="8 Jan 2026"))
    found = rows_from(parts).rows[0]
    assert found.received_on == date(2025, 9, 29)
    assert found.last_on == date(2026, 1, 8)


def test_a_date_that_is_not_a_real_day_is_a_layout_error():
    parts = base(*cells(1, 200, 1, received="31 September 2025"))
    with pytest.raises(LayoutError) as caught:
        rows_from(parts)
    assert caught.value.page == 1
    assert "received date" in caught.value.detail


def test_two_as_on_dates_are_rejected():
    parts = base(*cells(1, 200, 1), piece(1, 300, 500, "As on November 1, 2026"))
    with pytest.raises(LayoutError) as caught:
        rows_from(parts)
    assert "more than one as on date" in caught.value.detail


def test_observations_keep_the_sentence_and_the_date_it_ends_with():
    parts = [
        piece(1, 300, 40, "As on October 16, 2026"),
        piece(1, 40, 80, HEAD_VI),
        *cells(1, 200, 1, last="Observations issued during the Week on 13-10-2026"),
    ]
    found = rows_from(parts).rows[0]
    assert found.section == "observations"
    assert found.last_text == "Observations issued during the Week on 13-10-2026"
    assert found.last_on == date(2026, 10, 13)
    assert found.received_on == RECEIVED


def test_a_piece_16_points_away_is_kept_and_one_further_is_not():
    # "Limited" is exactly 16 points below the number. HEADERWORD is 16.01 points above it.
    parts = base(
        piece(1, 56, 200, "1"),
        piece(1, 78.6, 200, "Example Foods"),
        piece(1, 78.6, 216, "Limited"),
        piece(1, 78.6, 183.99, "HEADERWORD"),
        piece(1, 197.5, 200, "North Bridge Capital"),
        piece(1, 320, 200, "IPO (OFS Only)"),
        piece(1, 392, 200, "29 December 2025"),
        piece(1, 463, 200, "8 January 2026"),
    )
    assert rows_from(parts).rows[0].company == "Example Foods Limited"


def _pdf(placed, shift=(0.0, 0.0), width=595, height=842) -> bytes:
    """One page. `placed` is user-space (x, y from the bottom, text). `shift` is the current matrix."""
    dx, dy = shift
    commands = [f"q\n1 0 0 1 {dx} {dy} cm"]
    for x, y, text in placed:
        shown = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"BT /F1 10 Tf 1 0 0 1 {x - dx} {y - dy} Tm ({shown}) Tj ET")
    commands.append("Q")
    content = "\n".join(commands).encode()
    writer = PdfWriter()
    writer.add_blank_page(width=width, height=height)
    page = writer.pages[0]
    stream = DecodedStreamObject()
    stream.set_data(content)
    page[NameObject("/Contents")] = stream
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_fragments_use_both_matrices_and_measure_y_from_the_top():
    # The current matrix adds (10, 20). The text matrix alone would say (68.6, 700).
    data = _pdf([(78.6, 720, "Example Co")], shift=(10, 20))
    found = fragments(data)
    assert len(found) == 1
    page, x, y, text = found[0]
    assert page == 1
    assert text == "Example Co"
    assert x == pytest.approx(78.6)
    assert y == pytest.approx(122)


def test_parse_status_reads_a_pdf_whose_text_was_shifted_by_both_matrices():
    placed = [
        (300, 802, "As on October 16, 2026"),
        (40, 762, HEAD_I),
        (56, 642, "1"),
        (78.6, 642, "Example Foods Limited"),
        (197.5, 642, "North Bridge Capital"),
        (320, 642, "IPO (Fresh + OFS)"),
        (392, 642, "29 December 2025"),
        (463, 642, "8 January 2026"),
    ]
    status = parse_status(_pdf(placed, shift=(10, 5)))
    assert status == Status(AS_ON, (row("under_process", 1),))


def test_a_piece_stays_with_the_number_on_its_own_page_when_the_heights_almost_match():
    # Page 2's number is one point lower. Its company sits on page 1's height, so ignoring the page
    # would hand that company to page 1 and leave page 2 without one.
    parts = base(
        *cells(1, 200, 1, company="Example Foods Limited"),
        piece(2, 56, 201, "2"),
        piece(2, 78.6, 200, "Example Drinks Limited"),
        piece(2, 197.5, 201, "North Bridge Capital"),
        piece(2, 320, 201, "IPO (Fresh + OFS)"),
        piece(2, 392, 201, "29 December 2025"),
        piece(2, 463, 201, "8 January 2026"),
    )
    found = rows_from(parts).rows
    assert [item.company for item in found] == ["Example Foods Limited", "Example Drinks Limited"]
    assert [item.position for item in found] == [1, 2]


def test_a_heading_low_on_page_1_owns_the_rows_at_the_top_of_page_2():
    # Comparing height alone would leave the page 2 row in section I: 90 is below y=80 and above y=700.
    parts = base(
        *cells(1, 200, 1, company="Example Foods Limited"),
        piece(1, 40, 700, HEAD_II),
        *cells(1, 760, 1, company="Example Metals Limited"),
        *cells(2, 90, 2, company="Example Drinks Limited"),
    )
    found = rows_from(parts).rows
    assert [(item.section, item.position, item.company) for item in found] == [
        ("under_process", 1, "Example Foods Limited"),
        ("clarification", 1, "Example Metals Limited"),
        ("clarification", 2, "Example Drinks Limited"),
    ]


def test_a_piece_the_same_distance_from_two_numbers_goes_to_the_higher_one():
    # The lower number is stored first. "Capital" is 10 points from each, so the higher number wins.
    parts = base(
        piece(1, 56, 220, "2"),
        piece(1, 78.6, 220, "Example Drinks Limited"),
        piece(1, 197.5, 220, "South Bridge Capital"),
        piece(1, 320, 220, "IPO (OFS Only)"),
        piece(1, 392, 220, "29 December 2025"),
        piece(1, 463, 220, "8 January 2026"),
        piece(1, 56, 200, "1"),
        piece(1, 78.6, 200, "Example Foods Limited"),
        piece(1, 197.5, 200, "North Bridge"),
        piece(1, 197.5, 210, "Capital"),
        piece(1, 320, 200, "IPO (Fresh + OFS)"),
        piece(1, 392, 200, "29 December 2025"),
        piece(1, 463, 200, "8 January 2026"),
    )
    found = rows_from(parts).rows
    assert found[0].lead_manager == "North Bridge Capital"
    assert found[1].lead_manager == "South Bridge Capital"


def test_a_wrapped_second_line_indented_by_more_than_6_points_is_kept():
    # The first line starts where the row above starts. The second line is 6.5 points further right.
    parts = base(
        *cells(1, 200, 1, company="Example Foods Limited"),
        piece(1, 56, 240, "2"),
        piece(1, 78.6, 240, "Example Drinks"),
        piece(1, 85.1, 252, "Limited"),
        piece(1, 197.5, 240, "North Bridge Capital"),
        piece(1, 320, 240, "IPO (Fresh + OFS)"),
        piece(1, 392, 240, "29 December 2025"),
        piece(1, 463, 240, "8 January 2026"),
    )
    found = rows_from(parts).rows
    assert found[1].company == "Example Drinks Limited"
    assert found[1].position == 2


def test_header_words_within_16_points_of_the_first_number_stay_out_of_the_row():
    # "withdrawn / returned" is 15.3 points above the number and 5.3 points below "S.No".
    parts = [
        piece(1, 300, 40, "As on October 16, 2026"),
        piece(1, 40, 80, HEAD_VI),
        piece(1, 56.4, 658.3, "S.No"),
        piece(1, 465.7, 653.1, "Observation letter issued /"),
        piece(1, 473.7, 663.6, "withdrawn / returned"),
        piece(1, 61.8, 678.9, "1"),
        piece(1, 78.6, 678.9, "Example Foods Limited"),
        piece(1, 197.5, 678.9, "North Bridge Capital"),
        piece(1, 320, 678.9, "IPO (Fresh + OFS)"),
        piece(1, 392, 678.9, "29 December 2025"),
        piece(1, 466.1, 674.1, "Observations issued during"),
        piece(1, 469.9, 683.0, "the Week on 13-10-2026"),
    ]
    found = rows_from(parts).rows[0]
    assert found.last_text == "Observations issued during the Week on 13-10-2026"
    assert found.last_on == date(2026, 10, 13)
    assert found.section == "observations"


def test_a_company_nearer_the_header_than_its_number_goes_to_the_header():
    # The header is 16 points above the number. The name is 10 points above the number,
    # which is 6 points below the header, so the header is nearer.
    parts = base(
        piece(1, 56, 184, "S.No"),
        piece(1, 78.6, 190, "Header Mills Limited"),
        *cells(1, 200, 1, company="Example Foods Limited"),
    )
    assert rows_from(parts).rows[0].company == "Example Foods Limited"


def test_a_piece_exactly_16_points_from_a_header_and_a_number_goes_to_the_header():
    # Both are exactly 16 points away. The header is higher, so the name stays out of the row.
    parts = base(
        piece(1, 56, 180, "S.No"),
        piece(1, 78.6, 196, "Header Mills Limited"),
        *cells(1, 212, 1, company="Example Foods Limited"),
    )
    assert rows_from(parts).rows[0].company == "Example Foods Limited"


@pytest.mark.parametrize("mark", ("S. No.", "SNo", "Sr. No."))
def test_a_number_column_header_of_either_spelling_keeps_its_line(mark):
    # The extra words are 6 points below the header and 10 points above the number.
    parts = base(
        piece(1, 56, 184, mark),
        piece(1, 463, 190, "withdrawn / returned"),
        *cells(1, 200, 1),
    )
    found = rows_from(parts).rows[0]
    assert found.last_text is None
    assert found.last_on == LAST


def test_a_header_repeated_at_the_top_of_a_new_page_stays_out_of_that_row():
    parts = base(
        piece(1, 56, 184, "S.No"),
        piece(1, 463, 190, "withdrawn / returned"),
        *cells(1, 200, 1),
        piece(2, 56, 104, "S. No."),
        piece(2, 463, 110, "withdrawn / returned"),
        *cells(2, 120, 2, company="Example Drinks Limited"),
    )
    found = rows_from(parts).rows
    assert [item.company for item in found] == ["Example Foods Limited", "Example Drinks Limited"]
    assert [item.last_text for item in found] == [None, None]
    assert [item.last_on for item in found] == [LAST, LAST]


def _open_last(heading, section):
    parts = [
        piece(1, 300, 40, "As on October 16, 2026"),
        piece(1, 40, 80, heading),
        *[part for part in cells(1, 200, 1) if part[1] != 463],
    ]
    found = rows_from(parts).rows[0]
    assert found.section == section
    assert found.company == "Example Foods Limited"
    assert found.lead_manager == "North Bridge Capital"
    assert found.issue_type == "IPO (Fresh + OFS)"
    assert found.received_on == RECEIVED
    assert found.last_text is None
    assert found.last_on is None


@pytest.mark.parametrize(("heading", "section"), (
    (HEAD_I, "under_process"),
    (HEAD_II, "clarification"),
    (HEAD_VI, "observations"),
))
def test_an_empty_last_cell_leaves_the_text_and_the_date_open(heading, section):
    _open_last(heading, section)


def test_observations_keep_a_last_cell_that_does_not_end_with_a_date():
    parts = [
        piece(1, 300, 40, "As on October 16, 2026"),
        piece(1, 40, 80, HEAD_VI),
        *cells(1, 200, 1, last="Letter returned to the lead manager"),
    ]
    found = rows_from(parts).rows[0]
    assert found.last_text == "Letter returned to the lead manager"
    assert found.last_on is None
    assert found.received_on == RECEIVED


def test_a_last_cell_that_is_not_a_date_is_rejected_outside_observations():
    parts = base(*cells(1, 200, 1, last="Letter returned to the lead manager"))
    with pytest.raises(LayoutError) as caught:
        rows_from(parts)
    assert caught.value.page == 1
    assert "last date" in caught.value.detail


@pytest.mark.parametrize(("drop", "detail"), (
    (78.6, "company"),
    (197.5, "lead manager"),
    (320, "type"),
    (392, "received date"),
))
def test_an_empty_last_cell_does_not_excuse_a_missing_field(drop, detail):
    parts = [part for part in base(*cells(1, 200, 1)) if part[1] not in (drop, 463)]
    with pytest.raises(LayoutError) as caught:
        rows_from(parts)
    assert caught.value.page == 1
    assert detail in caught.value.detail


def test_an_observations_date_that_is_not_a_real_day_is_rejected():
    parts = [
        piece(1, 300, 40, "As on October 16, 2026"),
        piece(1, 40, 80, HEAD_VI),
        *cells(1, 200, 1, last="Observations issued during the Week on 31-02-2026"),
    ]
    with pytest.raises(LayoutError) as caught:
        rows_from(parts)
    assert caught.value.page == 1
    assert "not a real day" in caught.value.detail


# ---------------------------------------------------------------------------------------------- the 24 Dec 2026 layout
# SEBI's report of 24 December 2026 moved to a landscape page: the columns start at about 62 to 65 (number), 89.8,
# 299.9, 509.9, 607 to 620 and 704 to 717, and its observations table at 89.8, 263.8, 437.9, 532.7 and 624.6. Its
# headings read "Section I: ...", and its date "As on 24 December 2026". Every company below is invented.
WIDE = (89.8, 299.9, 509.9, 612.9, 708.7)
WIDE_VI = (89.8, 263.8, 437.9, 532.7, 624.6)
SEC_I = "Section I: Draft offer document under process in SEBI"
SEC_VI = "Section VI: Draft offer document in relation to which observations are issued or issue is withdrawn"


def wide_header(page, y, starts=WIDE, last=("Last Date of", "Communication")):
    """A table's header row: S.No, then five labels, the last one over two lines 6.2 points apart."""
    return [
        piece(page, 57.4, y, "S.No"),
        piece(page, starts[0], y, "Name of the Issuer Company"),
        piece(page, starts[1], y, "Coordinating LM"),
        piece(page, starts[2], y, "Type of Issue"),
        piece(page, starts[3], y, "Date of Receipt"),
        piece(page, starts[4] + 8.2, y - 6.2, last[0]),
        piece(page, starts[4], y + 6.2, last[1]),
    ]


def wide_cells(page, y, number, starts=WIDE, company="Example Foods Limited", lead="North Bridge Capital",
               issue="IPO (Fresh + OFS)", received="29 December 2025", last="8 January 2026", lead_shift=0.0):
    return [
        piece(page, 65.1, y, str(number)),
        piece(page, starts[0], y, company),
        piece(page, starts[1] + lead_shift, y, lead),
        piece(page, starts[2], y, issue),
        piece(page, starts[3] + 6, y, received),
        piece(page, starts[4] - 4.6, y, last),
    ]


def wide(*extra, as_on="As on 24 December 2026"):
    return [piece(1, 360.6, 103, as_on), piece(1, 61, 225, SEC_I), *wide_header(1, 253.8), *extra]


def test_a_landscape_table_takes_its_columns_from_its_own_header():
    parts = wide(*wide_cells(1, 280.2, 1), *wide_cells(1, 300.1, 2, company="Example Drinks Limited"))
    status = rows_from(parts)
    assert status.as_on == date(2026, 12, 24)
    assert status.rows == (row("under_process", 1), row("under_process", 2, company="Example Drinks Limited"))


def test_without_its_header_a_landscape_row_is_read_at_the_16_october_columns_and_fails():
    parts = [piece(1, 360.6, 103, "As on 24 December 2026"), piece(1, 61, 225, SEC_I), *wide_cells(1, 280.2, 1)]
    with pytest.raises(LayoutError, match="lacks a type"):
        rows_from(parts)


def test_a_header_with_fewer_than_five_labels_keeps_the_16_october_columns():
    parts = base(piece(1, 56, 184, "S.No"), piece(1, 120, 184, "Name of the Issue"), *cells(1, 200, 1))
    assert rows_from(parts).rows == (row("under_process", 1),)


def test_a_table_with_its_own_header_moves_the_columns_and_the_6_point_check_starts_again():
    vi_last = "Observations issued on 22-12-2026"
    parts = wide(
        *wide_cells(1, 280.2, 1),
        piece(1, 61, 330, SEC_VI),
        *wide_header(1, 358.6, WIDE_VI, last=("Date of Observation / Withdrawal /", "Return")),
        *wide_cells(1, 385, 1, WIDE_VI, company="Example Steel Limited", last=vi_last),
        *wide_cells(1, 405, 2, WIDE_VI, company="Example Ports Limited", last=vi_last),
    )
    got = rows_from(parts).rows
    assert [(r.section, r.position, r.company, r.lead_manager) for r in got] == [
        ("under_process", 1, "Example Foods Limited", "North Bridge Capital"),
        ("observations", 1, "Example Steel Limited", "North Bridge Capital"),
        ("observations", 2, "Example Ports Limited", "North Bridge Capital")]
    assert got[1].last_text == vi_last and got[1].last_on == date(2026, 12, 22)


def test_inside_one_table_a_lead_manager_that_moves_more_than_6_points_is_still_rejected():
    parts = wide(*wide_cells(1, 280.2, 1), *wide_cells(1, 300.1, 2, lead_shift=7))
    with pytest.raises(LayoutError, match="lead manager column does not start within 6 points"):
        rows_from(parts)


def test_a_header_on_an_earlier_page_carries_over_to_a_page_without_one():
    parts = wide(*wide_cells(1, 280.2, 1), *wide_cells(2, 90, 2, company="Example Drinks Limited"))
    assert [r.company for r in rows_from(parts).rows] == ["Example Foods Limited", "Example Drinks Limited"]


@pytest.mark.parametrize("text", ("As on 24 December 2026", "As on 24 Dec 2026", "As on December 24, 2026"))
def test_the_as_on_date_may_put_the_day_or_the_month_first(text):
    assert rows_from(wide(*wide_cells(1, 280.2, 1), as_on=text)).as_on == date(2026, 12, 24)


@pytest.mark.parametrize("heading, section", [
    ("Section II: Draft offer document in relation to which clarifications are sought by SEBI", "clarification"),
    ("Section III: Draft offer document in relation to which in - principle approval from Exchanges is awaited",
     "exchange_approval"),
    ("Section IV: Draft offer document in relation to which comments are sought from other regulators",
     "other_regulators"),
    ("Section V: Draft offer document in relation to which issuance of observations is kept in abeyance", "abeyance"),
    (SEC_VI, "observations"),
])
def test_a_heading_may_read_section_numeral_and_colon(heading, section):
    parts = [piece(1, 360.6, 103, "As on 24 December 2026"), piece(1, 61, 225, heading), *wide_header(1, 253.8),
             *wide_cells(1, 280.2, 1, last="" if section == "observations" else "8 January 2026")]
    parts = [p for p in parts if p[3] != ""]
    assert rows_from(parts).rows[0].section == section


def test_parse_status_reads_a_landscape_pdf():
    top = 595
    placed = [(x, top - y, text) for _, x, y, text in wide(*wide_cells(1, 280.2, 1))]
    status = parse_status(_pdf(placed, width=842, height=595))
    assert status == Status(date(2026, 12, 24), (row("under_process", 1),))


def test_an_observations_sentence_may_end_with_a_written_out_date():
    sentence = "Observations issued on 18 December 2026"
    parts = wide(piece(1, 61, 330, SEC_VI),
                 *wide_header(1, 358.6, WIDE_VI, last=("Date of Observation / Withdrawal /", "Return")),
                 *wide_cells(1, 385, 1, WIDE_VI, last=sentence))
    found = rows_from(parts).rows[0]
    assert (found.section, found.last_text, found.last_on) == ("observations", sentence, date(2026, 12, 18))


def test_a_label_more_than_9_points_from_the_number_mark_is_not_part_of_the_header():
    # A row's wrapped line can sit 10 to 16 points from the header; only pieces within 9 points are its labels. Here
    # the type label is 10 points down, so the two lines of the last label would have to be two columns: refused.
    header = [p if p[3] != "Type of Issue" else piece(1, p[1], p[2] + 10, p[3]) for p in wide_header(1, 253.8)]
    parts = [piece(1, 360.6, 103, "As on 24 December 2026"), piece(1, 61, 225, SEC_I), *header,
             *wide_cells(1, 290, 1)]
    with pytest.raises(LayoutError, match="doesn't name five columns"):
        rows_from(parts)


def test_a_second_label_inside_one_column_stays_in_that_column():
    header = [*wide_header(1, 253.8), piece(1, 520, 253.8, "(as filed)")]       # 10 points into Type of Issue
    parts = [piece(1, 360.6, 103, "As on 24 December 2026"), piece(1, 61, 225, SEC_I), *header,
             *wide_cells(1, 280.2, 1)]
    assert rows_from(parts).rows == (row("under_process", 1),)
