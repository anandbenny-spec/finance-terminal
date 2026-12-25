"""IPO detail replies: pure readers for one issue (detail.py). No database and no network."""

from ft.ipo.detail import (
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

__all__ = [
    "Amount",
    "Book",
    "BookRow",
    "Detail",
    "IssueSize",
    "number",
    "parse_book",
    "parse_detail",
    "parse_issue_size",
]
