"""Money and quantity helpers (build plan §6.1).

Rules:
- ``Decimal`` only, rounded ``ROUND_HALF_UP``. Floats are rejected, never converted.
- DB precision: money numeric(12,2), quantity numeric(14,3), rates numeric(7,4).
- Over the API, money is a string with two decimals: ``"280.00"``.
- Display uses Indian digit grouping: ``₹1,23,456.00``.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from django.db import models

MONEY_PLACES = Decimal("0.01")
QTY_PLACES = Decimal("0.001")
RATE_PLACES = Decimal("0.0001")

MONEY_MAX_DIGITS, MONEY_DECIMALS = 12, 2
QTY_MAX_DIGITS, QTY_DECIMALS = 14, 3
RATE_MAX_DIGITS, RATE_DECIMALS = 7, 4

ZERO = Decimal("0.00")

DecimalInput = Decimal | int | str


def to_decimal(value: DecimalInput) -> Decimal:
    """Convert to Decimal. Floats raise TypeError: 0.1 + 0.2 must never reach a bill."""
    if isinstance(value, bool | float):
        raise TypeError(f"Use Decimal, int or str for money/quantity, not {type(value).__name__}")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, str):
        try:
            result = Decimal(value.strip())
        except InvalidOperation as exc:
            raise ValueError(f"Not a number: {value!r}") from exc
    else:
        raise TypeError(f"Unsupported type for money/quantity: {type(value).__name__}")
    if not result.is_finite():
        raise ValueError(f"Not a finite number: {value!r}")
    return result


def round_money(value: DecimalInput) -> Decimal:
    return to_decimal(value).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


def round_qty(value: DecimalInput) -> Decimal:
    return to_decimal(value).quantize(QTY_PLACES, rounding=ROUND_HALF_UP)


def round_rate(value: DecimalInput) -> Decimal:
    return to_decimal(value).quantize(RATE_PLACES, rounding=ROUND_HALF_UP)


def round_to_step(value: DecimalInput, step: DecimalInput) -> Decimal:
    """Round half-up to a multiple of ``step`` (bill round-off: 0.50 or 1.00)."""
    amount, step_d = to_decimal(value), to_decimal(step)
    if step_d <= 0:
        raise ValueError("step must be positive")
    units = (amount / step_d).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return round_money(units * step_d)


def money_str(value: DecimalInput) -> str:
    """API representation: two decimals, no grouping, no symbol."""
    return f"{round_money(value):.2f}"


def _group_indian(digits: str) -> str:
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    pairs: list[str] = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    if head:
        pairs.insert(0, head)
    return ",".join([*pairs, tail])


def format_inr(value: DecimalInput, *, symbol: bool = True) -> str:
    """Display: ₹1,23,456.00 (negative: -₹1,234.50)."""
    amount = round_money(value)
    sign = "-" if amount < 0 else ""
    integer, fraction = f"{abs(amount):.2f}".split(".")
    return f"{sign}{'₹' if symbol else ''}{_group_indian(integer)}.{fraction}"


# --- Model field factories (so every model uses the same precision) -------------------


def MoneyField(**kwargs: Any) -> models.DecimalField:
    kwargs.setdefault("default", ZERO)
    return models.DecimalField(max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMALS, **kwargs)


def QuantityField(**kwargs: Any) -> models.DecimalField:
    return models.DecimalField(max_digits=QTY_MAX_DIGITS, decimal_places=QTY_DECIMALS, **kwargs)


def RateField(**kwargs: Any) -> models.DecimalField:
    return models.DecimalField(max_digits=RATE_MAX_DIGITS, decimal_places=RATE_DECIMALS, **kwargs)
