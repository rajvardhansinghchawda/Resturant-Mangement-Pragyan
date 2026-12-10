"""A report as a CSV file (build plan §13.3): the same rows and totals as the screen,
synchronous up to 5,000 rows."""

from __future__ import annotations

import csv
import io
from decimal import Decimal, InvalidOperation
from typing import Any

from django.http import HttpResponse

from apps.tenant.outlets.models import Outlet
from apps.tenant.reports.catalog import Report, local_time
from common.errors import ApiError, ErrorCode

MAX_ROWS = 5000
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: Any) -> str:
    """Spreadsheet programs run text starting with = + - @ as a formula (a customer name
    or a reason could be one). Numbers are left alone; other such text gets a quote."""
    text = "" if value is None else str(value)
    if not text.startswith(FORMULA_STARTS):
        return text
    try:
        Decimal(text)
    except InvalidOperation:
        return "'" + text
    return text


def check_size(report: Report) -> None:
    if len(report.rows) > MAX_ROWS:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            f"That is more than {MAX_ROWS:,} rows. Narrow the date range.",
            details={"rows": len(report.rows), "max_rows": MAX_ROWS},
        )


def response(report: Report, outlet: Outlet, filename: str) -> HttpResponse:
    check_size(report)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([safe_cell(c.label) for c in report.columns])
    for row in report.rows[0 : len(report.rows)]:
        writer.writerow(
            [
                safe_cell(
                    local_time(outlet, row[c.key]) if c.kind == "datetime" else row.get(c.key)
                )
                for c in report.columns
            ]
        )
    if report.totals:
        cells = [safe_cell(report.totals.get(c.key, "")) for c in report.columns]
        if not cells[0]:
            cells[0] = "Total"
        writer.writerow(cells)
    # The BOM makes Excel read the file as UTF-8 (Hindi names).
    found = HttpResponse("﻿" + out.getvalue(), content_type="text/csv; charset=utf-8")
    found["Content-Disposition"] = f'attachment; filename="{filename}"'
    return found
