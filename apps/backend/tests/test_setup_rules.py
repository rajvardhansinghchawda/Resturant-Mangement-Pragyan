"""Pure rules behind Sprint 2: GSTIN (S8), business date (§6.4, S10), financial year and
document numbers (§10.2, S4), before/after diffs for audit."""

import re
from datetime import UTC, date, datetime, time

import pytest

from common.business_date import business_date
from common.changes import diff
from common.india import gstin_errors
from common.numbering import (
    MAX_NUMBER,
    MAX_NUMBER_LENGTH,
    PREFIX_MAX,
    default_prefixes,
    financial_year,
    format_number,
    prefix_errors,
)


@pytest.mark.parametrize(
    ("gstin", "state", "ok"),
    [
        ("23ABCDE1234F1Z5", "23", True),  # Madhya Pradesh
        ("27ABCDE1234F1Z5", "27", True),
        ("23ABCDE1234F1Z5", "27", False),  # wrong state (S8)
        ("23ABCDE1234F1X5", "23", False),  # 14th character must be Z
        ("23abcde1234f1z5", "23", False),  # lower case (callers upper-case first)
        ("23ABCDE1234F0Z5", "23", False),  # entity number can't be 0
        ("23ABCDE1234F1Z", "23", False),  # too short
    ],
)
def test_gstin(gstin, state, ok):
    assert (gstin_errors(gstin, state) == []) is ok


def test_gstin_state_message_names_the_state():
    assert "Maharashtra" in gstin_errors("23ABCDE1234F1Z5", "27")[0]


IST = "Asia/Kolkata"


def _utc(ist_hour, ist_minute=0, day=10):
    # IST = UTC + 5:30
    total = ist_hour * 60 + ist_minute - 330
    d = day
    if total < 0:
        total += 24 * 60
        d -= 1
    return datetime(2026, 12, d, total // 60, total % 60, tzinfo=UTC)


@pytest.mark.parametrize(
    ("hour", "minute", "expected_day"),
    [(3, 59, 9), (4, 0, 10), (23, 59, 10), (0, 30, 9), (12, 0, 10)],
)
def test_business_date_uses_the_cutoff(hour, minute, expected_day):
    assert business_date(_utc(hour, minute), IST, time(4, 0)) == date(2026, 12, expected_day)


def test_business_date_midnight_cutoff_is_the_calendar_date():
    assert business_date(_utc(0, 30), IST, time(0, 0)) == date(2026, 12, 10)


def test_business_date_needs_an_aware_datetime():
    with pytest.raises(ValueError):
        business_date(datetime(2026, 12, 10, 12), IST)


@pytest.mark.parametrize(
    ("day", "fy"),
    [
        (date(2026, 3, 31), "2025-26"),
        (date(2026, 4, 1), "2026-27"),
        (date(2027, 3, 31), "2026-27"),
        (date(2099, 12, 31), "2099-00"),
    ],
)
def test_financial_year(day, fy):
    assert financial_year(day) == fy


def test_document_number_format():
    assert format_number("DRV", "2026-27", 123) == "DRV/2627/00123"
    assert format_number("DRVC", "2026-27", 7) == "DRVC/2627/00007"
    assert format_number("DRV", "2099-00", 1) == "DRV/9900/00001"


def test_the_longest_number_fits_gst_rule_46():
    """CGST Rule 46(b): at most 16 characters (ADR 0012)."""
    longest = format_number("A" * PREFIX_MAX, "2026-27", MAX_NUMBER)
    assert longest == "AAAAA/2627/99999"
    assert len(longest) == MAX_NUMBER_LENGTH == 16
    assert re.fullmatch(r"[A-Za-z0-9/-]{1,16}", longest)


@pytest.mark.parametrize(
    ("prefix", "ok"),
    [
        ("DRV", True),
        ("DRVC", True),
        ("A1", True),
        ("MAIN-", True),
        ("ABCDE", True),
        ("ABCDEF", False),  # 6 characters would make 17
        ("DRV-CN", False),
        ("-X", False),
        ("dr", False),
        ("", False),
    ],
)
def test_prefix_rules(prefix, ok):
    assert (prefix_errors(prefix) == []) is ok


@pytest.mark.parametrize(
    ("stem", "expected"),
    [
        ("MAIN", ("MAIN", "MAINC")),
        ("CITY", ("CITY", "CITYC")),
        ("VIJAYNAGAR", ("VIJAY", "VIJAC")),
        ("DRV-CN", ("DRV", "DRVC")),
        ("MAIN-CN", ("MAIN", "MAINC")),
        ("ab-cd-ef", ("AB-CD", "AB-CC")),
        ("ABCDC", ("ABCDC", "ABCDR")),  # the two must differ
        ("C", ("C", "CC")),
        ("###", ("INV", "INVC")),
    ],
)
def test_default_prefixes(stem, expected):
    invoice, credit = default_prefixes(stem)
    assert (invoice, credit) == expected
    assert prefix_errors(invoice) == [] and prefix_errors(credit) == []


def test_diff_keeps_only_changed_fields():
    assert diff({"a": 1, "b": 2}, {"a": 1, "b": 3}) == {"before": {"b": 2}, "after": {"b": 3}}
