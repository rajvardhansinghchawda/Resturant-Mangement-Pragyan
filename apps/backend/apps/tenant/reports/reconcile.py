"""Do the stored bill totals add up? (build plan §17 "Reconciliation").

Every report is a sum over invoices, so these invariants are what make the reports true:
lines add up to the bill, payments and credit notes add up to what the bill says was
paid and credited. Run nightly and by ``manage.py check_billing_totals``.
"""

from __future__ import annotations

from collections.abc import Iterator

from django.db.models import DecimalField, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from apps.tenant.billing.models import (
    CreditNote,
    Invoice,
    InvoiceLine,
    InvoiceTax,
    Payment,
    PaymentAllocation,
)
from common.money import ZERO

MONEY: DecimalField = DecimalField(max_digits=16, decimal_places=2)


def _sum_of(model: type, field: str, **filters: object) -> Coalesce:
    rows = (
        model.objects.filter(invoice=OuterRef("pk"), **filters)  # type: ignore[attr-defined]
        .order_by()
        .values("invoice")
        .annotate(total=Sum(field))
        .values("total")
    )
    return Coalesce(Subquery(rows, output_field=MONEY), Value(ZERO, output_field=MONEY))


def problems() -> Iterator[str]:
    """One line per invoice figure that doesn't match its parts. In the tenant schema."""
    invoices = Invoice.objects.annotate(
        lines_taxable=_sum_of(InvoiceLine, "taxable"),
        taxes_amount=_sum_of(InvoiceTax, "amount"),
        paid_sum=_sum_of(PaymentAllocation, "amount", payment__status=Payment.Status.COMPLETED),
        credited_sum=_sum_of(CreditNote, "total"),
    ).order_by("id")
    for bill in invoices.iterator(chunk_size=500):
        checks = [
            ("lines", bill.lines_taxable, bill.taxable_total),
            ("taxes", bill.taxes_amount, bill.tax_total),
            ("payments", bill.paid_sum, bill.amount_paid),
            ("credit notes", bill.credited_sum, bill.amount_credited),
            (
                "total",
                bill.taxable_total + bill.service_charge + bill.tax_total + bill.round_off,
                bill.grand_total,
            ),
        ]
        for what, found, stored in checks:
            if found != stored:
                yield f"{bill.invoice_no}: {what} add up to {found}, the bill says {stored}"
