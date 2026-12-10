"""Bill calculation: discounts, GST, service charge and round-off (build plan §10.3).

This module is pure arithmetic: no database, no request, no clock. The invoice service
(Sprint 4.2) loads the order, the tax configuration and rates *effective at issue time*
(B5), builds a ``BillInput`` and stores the ``BillResult`` as the invoice snapshot. The
POS cart preview and the credit-note maths use the same function, so every number the
system shows comes from one place.

Calculation order, per bill:

1. ``gross = round(unit_price x qty)``. ``unit_price`` already includes variant and
   modifier deltas.
2. The line discount comes off first. Then the order-level discount is shared across
   lines in proportion to what is left of each line. Each share is rounded to paise;
   the leftover paisa (positive or negative) goes to the largest line, first on a tie
   (vector V4).
3. Tax per line:
   - prices exclude tax: ``taxable = discounted``; each component
     ``= round(taxable x rate)``;
   - prices include tax (ADR 0005, change from PRD): each component
     ``= round(discounted x rate / (1 + total_rate))`` and
     ``taxable = discounted - Σ components``, so the line total equals the menu price
     exactly (vector V3).
   Intra-state supply → CGST + SGST (+ cess). Inter-state → IGST (+ cess).
   A composition dealer charges no GST: no components, bill of supply (vector V6).
4. Service charge (when on) = ``round(pct x Σ taxable)``, taxed on top with its own
   rates (vector V7). Under composition it carries no tax either.
5. ``total_before_round = Σ taxable + Σ tax + service charge + service-charge tax``.
6. Round-off to ``NONE`` / ``0.50`` / ``1.00`` half-up;
   ``round_off = grand_total - total_before_round`` (may be negative).

Every amount is a ``Decimal`` rounded ``ROUND_HALF_UP`` to paise (common/money.py).
Invalid input (a negative price, a discount bigger than the line) raises the standard
``400 validation_error`` (vector V10).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from common.errors import ApiError
from common.money import ZERO, DecimalInput, round_money, round_to_step, to_decimal
from common.validation import field_error

HUNDRED = Decimal("100")


class BillType(StrEnum):
    TAX_INVOICE = "TAX_INVOICE"
    BILL_OF_SUPPLY = "BILL_OF_SUPPLY"


class DiscountKind(StrEnum):
    PERCENT = "PERCENT"
    FLAT = "FLAT"


class Rounding(StrEnum):
    """Same values as ``OutletSettings.Rounding``."""

    NONE = "NONE"
    HALF = "0.50"
    RUPEE = "1.00"


class Component(StrEnum):
    CGST = "CGST"
    SGST = "SGST"
    IGST = "IGST"
    CESS = "CESS"


# --- Input ----------------------------------------------------------------------------


class _RateRow(Protocol):
    """Anything shaped like ``restaurant.TaxRate``: percentages, e.g. 2.5000."""

    @property
    def cgst(self) -> DecimalInput: ...
    @property
    def sgst(self) -> DecimalInput: ...
    @property
    def igst(self) -> DecimalInput: ...
    @property
    def cess(self) -> DecimalInput: ...


@dataclass(frozen=True)
class Rates:
    """Tax percentages for one tax category, e.g. ``Rates(cgst=2.5, sgst=2.5, igst=5)``."""

    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    igst: Decimal = ZERO
    cess: Decimal = ZERO

    @classmethod
    def of(
        cls,
        cgst: DecimalInput = 0,
        sgst: DecimalInput = 0,
        igst: DecimalInput = 0,
        cess: DecimalInput = 0,
    ) -> Rates:
        return cls(to_decimal(cgst), to_decimal(sgst), to_decimal(igst), to_decimal(cess))

    @classmethod
    def from_row(cls, row: _RateRow) -> Rates:
        return cls.of(row.cgst, row.sgst, row.igst, row.cess)

    def components(self, *, inter_state: bool) -> list[tuple[Component, Decimal]]:
        """The components that apply to this supply, zero rates left out."""
        if inter_state:
            pairs = [(Component.IGST, self.igst), (Component.CESS, self.cess)]
        else:
            pairs = [
                (Component.CGST, self.cgst),
                (Component.SGST, self.sgst),
                (Component.CESS, self.cess),
            ]
        return [(name, rate) for name, rate in pairs if rate != 0]


NO_TAX = Rates()


@dataclass(frozen=True)
class Discount:
    kind: DiscountKind
    value: Decimal

    @classmethod
    def percent(cls, value: DecimalInput) -> Discount:
        return cls(DiscountKind.PERCENT, to_decimal(value))

    @classmethod
    def flat(cls, value: DecimalInput) -> Discount:
        return cls(DiscountKind.FLAT, to_decimal(value))


@dataclass(frozen=True)
class LineInput:
    key: str  # caller's id for the line (order item public_id); echoed in the result
    qty: Decimal
    unit_price: Decimal
    rates: Rates = NO_TAX
    discount: Discount | None = None


@dataclass(frozen=True)
class ServiceCharge:
    pct: Decimal
    rates: Rates = NO_TAX


@dataclass(frozen=True)
class BillInput:
    lines: Sequence[LineInput]
    order_discount: Discount | None = None
    prices_include_tax: bool = False
    composition: bool = False  # registration_type == COMPOSITION → bill of supply
    inter_state: bool = False  # place of supply differs from the outlet state → IGST
    service_charge: ServiceCharge | None = None
    rounding: Rounding = Rounding.RUPEE


# --- Output ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TaxAmount:
    component: Component
    rate: Decimal  # percent
    amount: Decimal


@dataclass(frozen=True)
class LineResult:
    key: str
    gross: Decimal
    line_discount: Decimal
    order_discount: Decimal  # this line's share of the order discount
    discounted: Decimal  # gross - both discounts; the amount tax is worked out on
    taxable: Decimal
    taxes: tuple[TaxAmount, ...]
    total: Decimal  # taxable + tax

    @property
    def tax(self) -> Decimal:
        return sum((t.amount for t in self.taxes), ZERO)

    @property
    def discount(self) -> Decimal:
        return self.line_discount + self.order_discount


@dataclass(frozen=True)
class TaxSummaryRow:
    """One "CGST @ 2.5% on ₹648.00 = ₹16.20" row for the bill (§10.9)."""

    component: Component
    rate: Decimal
    taxable: Decimal
    amount: Decimal


@dataclass(frozen=True)
class BillResult:
    bill_type: BillType
    lines: tuple[LineResult, ...]
    gross_total: Decimal  # "subtotal" on the bill
    line_discount_total: Decimal
    order_discount_total: Decimal
    taxable_total: Decimal  # lines only
    line_tax_total: Decimal
    service_charge: Decimal
    service_charge_taxes: tuple[TaxAmount, ...]
    tax_total: Decimal  # lines + service charge
    total_before_round: Decimal
    round_off: Decimal
    grand_total: Decimal
    tax_summary: tuple[TaxSummaryRow, ...] = field(default=())

    @property
    def discount_total(self) -> Decimal:
        return self.line_discount_total + self.order_discount_total


# --- Calculation ----------------------------------------------------------------------


def compute_bill(bill: BillInput) -> BillResult:
    if not bill.lines:
        raise field_error("lines", "There is nothing to bill.")  # B19

    grosses = [_gross(i, line) for i, line in enumerate(bill.lines)]
    line_discounts = [
        _line_discount(i, line.discount, gross)
        for i, (line, gross) in enumerate(zip(bill.lines, grosses, strict=True))
    ]
    after_line = [g - d for g, d in zip(grosses, line_discounts, strict=True)]
    shares = _share_order_discount(bill.order_discount, after_line)

    lines: list[LineResult] = []
    for line, gross, line_disc, base, share in zip(
        bill.lines, grosses, line_discounts, after_line, shares, strict=True
    ):
        discounted = base - share
        taxable, taxes = _line_tax(line.rates, discounted, bill)
        lines.append(
            LineResult(
                key=line.key,
                gross=gross,
                line_discount=line_disc,
                order_discount=share,
                discounted=discounted,
                taxable=taxable,
                taxes=taxes,
                total=taxable + sum((t.amount for t in taxes), ZERO),
            )
        )

    taxable_total = sum((ln.taxable for ln in lines), ZERO)
    line_tax_total = sum((ln.tax for ln in lines), ZERO)

    service_charge = ZERO
    sc_taxes: tuple[TaxAmount, ...] = ()
    if bill.service_charge is not None:
        pct = _check_percent("service_charge", bill.service_charge.pct)
        service_charge = round_money(taxable_total * pct / HUNDRED)
        if not bill.composition:
            sc_taxes = tuple(
                TaxAmount(name, rate, round_money(service_charge * rate / HUNDRED))
                for name, rate in bill.service_charge.rates.components(inter_state=bill.inter_state)
            )
    sc_tax_total = sum((t.amount for t in sc_taxes), ZERO)

    total_before_round = taxable_total + line_tax_total + service_charge + sc_tax_total
    grand_total = (
        total_before_round
        if bill.rounding == Rounding.NONE
        else round_to_step(total_before_round, bill.rounding.value)
    )

    return BillResult(
        bill_type=BillType.BILL_OF_SUPPLY if bill.composition else BillType.TAX_INVOICE,
        lines=tuple(lines),
        gross_total=sum(grosses, ZERO),
        line_discount_total=sum(line_discounts, ZERO),
        order_discount_total=sum(shares, ZERO),
        taxable_total=taxable_total,
        line_tax_total=line_tax_total,
        service_charge=service_charge,
        service_charge_taxes=sc_taxes,
        tax_total=line_tax_total + sc_tax_total,
        total_before_round=total_before_round,
        round_off=grand_total - total_before_round,
        grand_total=grand_total,
        tax_summary=_summarise(lines, service_charge, sc_taxes),
    )


def _gross(index: int, line: LineInput) -> Decimal:
    if line.qty <= 0:
        raise field_error(f"lines[{index}].qty", "Quantity must be more than zero.")
    if line.unit_price < 0:
        raise field_error(f"lines[{index}].unit_price", "Price can't be negative.")
    return round_money(line.unit_price * line.qty)


def _check_percent(field_name: str, value: Decimal) -> Decimal:
    if not ZERO <= value <= HUNDRED:
        raise field_error(field_name, "A percentage must be between 0 and 100.")
    return value


def _discount_amount(field_name: str, discount: Discount, base: Decimal) -> Decimal:
    if discount.kind == DiscountKind.PERCENT:
        return round_money(base * _check_percent(field_name, discount.value) / HUNDRED)
    if discount.value < 0:
        raise field_error(field_name, "A discount can't be negative.")
    if round_money(discount.value) != discount.value:
        raise field_error(field_name, "A discount can't have fractions of a paisa.")
    if discount.value > base:  # V10: a discount can't make a line or bill negative
        raise field_error(field_name, f"The discount is more than the amount ({base}).")
    return discount.value


def _line_discount(index: int, discount: Discount | None, gross: Decimal) -> Decimal:
    if discount is None:
        return ZERO
    return _discount_amount(f"lines[{index}].discount", discount, gross)


def _share_order_discount(discount: Discount | None, bases: list[Decimal]) -> list[Decimal]:
    """Split the order discount in proportion to each line's amount after line discounts.
    The rounding leftover goes to the largest line (first on a tie)."""
    total_base = sum(bases, ZERO)
    if discount is None:
        return [ZERO] * len(bases)
    amount = _discount_amount("order_discount", discount, total_base)
    if amount == 0:
        return [ZERO] * len(bases)

    shares = [round_money(base * amount / total_base) for base in bases]
    leftover = amount - sum(shares, ZERO)
    if leftover:
        largest = max(range(len(bases)), key=lambda i: (bases[i], -i))
        shares[largest] += leftover
    if any(share < 0 or share > base for share, base in zip(shares, bases, strict=True)):
        # Can't happen with sane input (leftover is at most half a paisa per line), but
        # a negative line must never reach an invoice.
        raise _unshareable()
    return shares


def _unshareable() -> ApiError:
    return field_error("order_discount", "The discount can't be shared across these lines.")


def _line_tax(
    rates: Rates, discounted: Decimal, bill: BillInput
) -> tuple[Decimal, tuple[TaxAmount, ...]]:
    if bill.composition:
        return discounted, ()
    components = rates.components(inter_state=bill.inter_state)
    if bill.prices_include_tax:
        divisor = HUNDRED + sum((rate for _, rate in components), ZERO)
        taxes = tuple(
            TaxAmount(name, rate, round_money(discounted * rate / divisor))
            for name, rate in components
        )
        return discounted - sum((t.amount for t in taxes), ZERO), taxes
    taxes = tuple(
        TaxAmount(name, rate, round_money(discounted * rate / HUNDRED)) for name, rate in components
    )
    return discounted, taxes


def _summarise(
    lines: list[LineResult], service_charge: Decimal, sc_taxes: tuple[TaxAmount, ...]
) -> tuple[TaxSummaryRow, ...]:
    """Group tax by (component, rate) for the bill footer. Order: CGST, SGST, IGST, CESS,
    then rate ascending."""
    groups: dict[tuple[Component, Decimal], tuple[Decimal, Decimal]] = {}

    def add(tax: TaxAmount, taxable: Decimal) -> None:
        key = (tax.component, tax.rate.normalize())
        base, amount = groups.get(key, (ZERO, ZERO))
        groups[key] = (base + taxable, amount + tax.amount)

    for ln in lines:
        for tax in ln.taxes:
            add(tax, ln.taxable)
    for tax in sc_taxes:
        add(tax, service_charge)

    order = list(Component)
    return tuple(
        TaxSummaryRow(component, rate, taxable, amount)
        for (component, rate), (taxable, amount) in sorted(
            groups.items(), key=lambda kv: (order.index(kv[0][0]), kv[0][1])
        )
    )
