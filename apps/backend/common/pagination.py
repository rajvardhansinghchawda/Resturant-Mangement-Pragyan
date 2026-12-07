"""Pagination (PRD §15.3, build plan §6.7). No list endpoint is ever unbounded.

- StandardPagination: page numbers, 25 default / 100 max. Orders, invoices, menu, ...
- LedgerCursorPagination: cursor on (created_at, id), 50 default / 200 max. Stock
  movements, audit events, kitchen history.

A ``page_size`` above the max is clamped to the max (DRF behaviour), never an error.
tests/test_pagination.py walks every registered list route to prove each one paginates.
"""

from rest_framework.pagination import CursorPagination, PageNumberPagination


class StandardPagination(PageNumberPagination):
    page_size = 25
    max_page_size = 100
    page_size_query_param = "page_size"


class LedgerCursorPagination(CursorPagination):
    page_size = 50
    max_page_size = 200
    page_size_query_param = "page_size"
    ordering = ("-created_at", "-id")
