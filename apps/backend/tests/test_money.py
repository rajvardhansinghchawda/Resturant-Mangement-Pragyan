from decimal import Decimal

import pytest

from common.money import (
    format_inr,
    money_str,
    round_money,
    round_qty,
    round_to_step,
    to_decimal,
)


def test_floats_are_rejected():
    with pytest.raises(TypeError):
        to_decimal(0.1)  # type: ignore[arg-type]  # the runtime guard is under test
    with pytest.raises(TypeError):
        round_money(280.0)  # type: ignore[arg-type]


def test_bools_are_rejected():
    with pytest.raises(TypeError):
        to_decimal(True)


@pytest.mark.parametrize("bad", ["abc", "", "NaN", "Infinity"])
def test_non_numbers_are_rejected(bad):
    with pytest.raises(ValueError):
        to_decimal(bad)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2.345", "2.35"),  # half-up, not banker's rounding
        ("2.355", "2.36"),
        ("2.344", "2.34"),
        ("-2.345", "-2.35"),
        (Decimal("2.3571428"), "2.36"),  # tax vector V3 component
        (5, "5.00"),
    ],
)
def test_round_money_half_up(value, expected):
    assert round_money(value) == Decimal(expected)


def test_round_qty_three_places():
    assert round_qty("12.33333") == Decimal("12.333")
    assert round_qty("0.0005") == Decimal("0.001")


@pytest.mark.parametrize(
    ("value", "step", "expected"),
    [
        ("680.40", "1.00", "680.00"),  # vector V1
        ("714.42", "1.00", "714.00"),  # vector V7
        ("680.50", "1.00", "681.00"),
        ("680.24", "0.50", "680.00"),
        ("680.25", "0.50", "680.50"),
        ("0.40", "1.00", "0.00"),  # edge case B11
    ],
)
def test_round_to_step(value, step, expected):
    assert round_to_step(value, step) == Decimal(expected)


def test_round_to_step_rejects_zero_step():
    with pytest.raises(ValueError):
        round_to_step("10", "0")


def test_money_str_is_api_format():
    assert money_str("280") == "280.00"
    assert money_str(Decimal("1840.5")) == "1840.50"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0", "₹0.00"),
        ("999", "₹999.00"),
        ("1000", "₹1,000.00"),
        ("123456", "₹1,23,456.00"),
        ("1234567.5", "₹12,34,567.50"),
        ("9999999999.99", "₹9,99,99,99,999.99"),  # numeric(12,2) max (edge case B22)
        ("-1234.5", "-₹1,234.50"),
    ],
)
def test_format_inr_indian_grouping(value, expected):
    assert format_inr(value) == expected
