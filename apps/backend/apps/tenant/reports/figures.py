"""The sums every report is built from (build plan §13.1), all done in the database.

The dashboard, the reports and the day-end all call these, so the same word always means
the same number:

    Gross sales   line value before discounts, excluding tax
    Discounts     line + allocated order discounts (complimentary bills shown separately)
    Net sales     Gross - discounts - complimentary = the taxable value of the lines
    Tax           CGST + SGST + IGST + cess (service charge tax included)
    Total billed  Net + tax + service charge + round-off
    Collections   payments received, by method, on the day they were taken
    Refunds       credit notes, on the credit note's own business date
    Outstanding   what is still due on unpaid and partly paid bills
    AOV           Net sales / number of PAID bills

Voided bills are left out of every sales figure.

With tax-inclusive prices a discount is given on the price including tax, so its
tax-free part is worked out per line from the line's tax rate. Gross is then net plus
discounts, which keeps ``gross - discounts = net`` exact for every bill.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from django.db.models import Case, Count, DecimalField, F, Q, QuerySet, Sum, Value, When
from django.db.models.functions import Coalesce, Round

from apps.tenant.billing.models import (
    CreditNote,
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    InvoiceTax,
    Payment,
    PaymentMethod,
)
from apps.tenant.outlets.models import Outlet
from common.money import ZERO, round_money

MONEY: DecimalField = DecimalField(max_digits=16, decimal_places=2)
ZERO_M = Value(ZERO, output_field=MONEY)

_DISCOUNT = F("line_discount") + F("order_discount")
_RATE = F("cgst_rate") + F("sgst_rate") + F("igst_rate") + F("cess_rate")
# One line's discount without tax.
DISCOUNT_EX_TAX = Case(
    When(
        invoice__prices_include_tax=True,
        then=Round(_DISCOUNT * Value(Decimal("100")) / (Value(Decimal("100")) + _RATE), 2),
    ),
    default=_DISCOUNT,
    output_field=MONEY,
)


def total(expression: Any, **kwargs: Any) -> Coalesce:
    return Coalesce(Sum(expression, output_field=MONEY, **kwargs), ZERO_M)


def live_invoices(outlet: Outlet, start: date, end: date) -> QuerySet[Invoice]:
    return Invoice.objects.filter(outlet=outlet, business_date__range=(start, end)).exclude(
        status=InvoiceStatus.VOIDED
    )


def live_lines(outlet: Outlet, start: date, end: date) -> QuerySet[InvoiceLine]:
    return InvoiceLine.objects.filter(
        invoice__outlet=outlet, invoice__business_date__range=(start, end)
    ).exclude(invoice__status=InvoiceStatus.VOIDED)


def line_sums() -> dict[str, Any]:
    """Annotations over invoice lines: net, discounts, complimentary."""
    return {
        "net": total("taxable"),
        "discounts": total(DISCOUNT_EX_TAX, filter=Q(invoice__is_complimentary=False)),
        "complimentary": total(DISCOUNT_EX_TAX, filter=Q(invoice__is_complimentary=True)),
    }


def invoice_sums() -> dict[str, Any]:
    return {
        "invoices": Count("id"),
        "paid_invoices": Count("id", filter=Q(status=InvoiceStatus.PAID)),
        "tax": total("tax_total"),
        "service_charge_total": total("service_charge"),
        "round_off_total": total("round_off"),
        "total_billed": total("grand_total"),
        "outstanding": total("amount_due"),
        "outstanding_count": Count("id", filter=Q(amount_due__gt=0)),
    }


def sales(outlet: Outlet, start: date, end: date) -> dict[str, Any]:
    lines = live_lines(outlet, start, end).aggregate(**line_sums())
    bills = live_invoices(outlet, start, end).aggregate(**invoice_sums())
    net = round_money(lines["net"])
    discounts = round_money(lines["discounts"])
    complimentary = round_money(lines["complimentary"])
    paid = bills["paid_invoices"]
    return {
        "gross": net + discounts + complimentary,
        "discounts": discounts,
        "complimentary": complimentary,
        "net": net,
        "tax": round_money(bills["tax"]),
        "service_charge": round_money(bills["service_charge_total"]),
        "round_off": round_money(bills["round_off_total"]),
        "total_billed": round_money(bills["total_billed"]),
        "outstanding": round_money(bills["outstanding"]),
        "outstanding_count": bills["outstanding_count"],
        "invoices": bills["invoices"],
        "paid_invoices": paid,
        "aov": round_money(net / paid) if paid else ZERO,
    }


def completed_payments(outlet: Outlet, start: date, end: date) -> QuerySet[Payment]:
    return Payment.objects.filter(
        outlet=outlet, business_date__range=(start, end), status=Payment.Status.COMPLETED
    )


def credit_notes(outlet: Outlet, start: date, end: date) -> QuerySet[CreditNote]:
    return CreditNote.objects.filter(outlet=outlet, business_date__range=(start, end))


def payments_by_method(outlet: Outlet, start: date, end: date) -> list[dict[str, Any]]:
    """One row per payment method that moved money: received, paid back, net."""
    received = {
        row["method"]: row["amount_sum"]
        for row in completed_payments(outlet, start, end)
        .values("method")
        .annotate(amount_sum=total("amount"))
    }
    refunded = {
        row["refund_method"]: row["amount_sum"]
        for row in credit_notes(outlet, start, end)
        .filter(refund_paid__gt=0)
        .values("refund_method")
        .annotate(amount_sum=total("refund_paid"))
    }
    rows = []
    for method in PaymentMethod.values:
        got = round_money(received.get(method, ZERO))
        back = round_money(refunded.get(method, ZERO))
        if got or back:
            rows.append({"method": method, "received": got, "refunded": back, "net": got - back})
    return rows


def refunds(outlet: Outlet, start: date, end: date) -> dict[str, Any]:
    found = credit_notes(outlet, start, end).aggregate(count=Count("id"), amount=total("total"))
    return {"count": found["count"], "total": round_money(found["amount"])}


def tax_rows(outlet: Outlet, start: date, end: date) -> list[dict[str, Any]]:
    """Tax on bills by component and rate."""
    rows = (
        InvoiceTax.objects.filter(
            invoice__outlet=outlet, invoice__business_date__range=(start, end)
        )
        .exclude(invoice__status=InvoiceStatus.VOIDED)
        .values("component", "rate")
        .annotate(taxable_sum=total("taxable"), amount_sum=total("amount"))
        .order_by("component", "rate")
    )
    return [
        {
            "component": r["component"],
            "rate": r["rate"],
            "taxable": round_money(r["taxable_sum"]),
            "amount": round_money(r["amount_sum"]),
        }
        for r in rows
    ]


def top_items(outlet: Outlet, start: date, end: date, limit: int = 5) -> list[dict[str, Any]]:
    """Best sellers by quantity. Grouped by menu item, shown with its current name (RP5)."""
    rows = (
        live_lines(outlet, start, end)
        .values("order_item__menu_item_id", "order_item__menu_item__name")
        .annotate(quantity_sum=Sum("quantity"), net_sum=total("taxable"))
        .order_by("-quantity_sum", "-net_sum", "order_item__menu_item__name")[:limit]
    )
    return [
        {
            "name": r["order_item__menu_item__name"],
            "quantity": r["quantity_sum"],
            "net": round_money(r["net_sum"]),
        }
        for r in rows
    ]
