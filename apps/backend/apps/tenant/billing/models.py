"""Invoices (tenant schema). Build plan §10, PRD §14.4.

- ``Invoice``: the bill for one order, issued once. Everything printed on it is copied
  ("snapshot") at issue: the restaurant's legal details, the outlet, the order, every
  line, every tax amount. Later changes to the menu, the tax rates or the profile never
  alter an issued invoice. It gets its number (``DRV/2627/00123``) only when issued,
  from the outlet's locked ``InvoiceSeries`` row, so there are no gaps.
  An issued invoice is never deleted or edited: corrections are a void (number kept,
  status VOIDED) or a credit note (Sprint 4.4).
- ``InvoiceLine``: one billed order line with its share of the discount, its taxable
  value and each tax component.
- ``InvoiceTax``: the tax summary printed at the foot of the bill, one row per tax
  component and rate ("CGST 2.5% on 648.00 = 16.20"), service charge included.
- ``Payment`` + ``PaymentAllocation`` (Sprint 4.3): money received, always inside the
  receiver's open ``CashierSession``. A payment is never deleted; a failed UPI payment is
  REVERSED (B8).
- ``CreditNote`` + ``CreditNoteLine`` (Sprint 4.4): a refund, full or partial, with its own
  number from the outlet's credit-note series. The original invoice is never edited.
- ``CashierSession`` + ``CashMovement`` (Sprint 4.5, build plan §11): the cash drawer from
  opening cash to the counted close.

``amount_due`` is stored and changed in the same transaction as every payment or credit
note: ``grand_total - amount_paid - amount_credited + amount_refunded`` (build plan
§10.6). A check constraint keeps the stored value equal to that formula.
"""

from __future__ import annotations

import uuid

from django.db import models
from django.db.models import Q

from common.money import MoneyField, QuantityField, RateField


class InvoiceStatus(models.TextChoices):
    ISSUED = "ISSUED", "Issued"
    PARTIALLY_PAID = "PARTIALLY_PAID", "Partly paid"
    PAID = "PAID", "Paid"
    VOIDED = "VOIDED", "Voided"


LIVE_STATUSES = (InvoiceStatus.ISSUED, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.PAID)
UNPAID_STATUSES = (InvoiceStatus.ISSUED, InvoiceStatus.PARTIALLY_PAID)


class BillType(models.TextChoices):
    TAX_INVOICE = "TAX_INVOICE", "Tax Invoice"
    BILL_OF_SUPPLY = "BILL_OF_SUPPLY", "Bill of Supply"  # composition dealer


class DiscountKind(models.TextChoices):
    PERCENT = "PERCENT", "Percent"
    FLAT = "FLAT", "Flat amount"


class Invoice(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="invoices")
    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="invoices")

    # Number
    series = models.ForeignKey(
        "restaurant.InvoiceSeries", on_delete=models.PROTECT, related_name="+"
    )
    fy = models.CharField(max_length=7)  # "2026-27"
    number = models.PositiveIntegerField()
    invoice_no = models.CharField(max_length=16, unique=True)  # "DRV/2627/00123"
    business_date = models.DateField()  # the trading day it was issued on
    issued_at = models.DateTimeField()
    issued_by_id = models.BigIntegerField(null=True, blank=True)
    device_id = models.UUIDField(null=True, blank=True)

    bill_type = models.CharField(max_length=14, choices=BillType.choices)
    status = models.CharField(
        max_length=14, choices=InvoiceStatus.choices, default=InvoiceStatus.ISSUED
    )

    # How it was calculated (common/tax_engine.py)
    prices_include_tax = models.BooleanField()
    place_of_supply = models.CharField(max_length=2, blank=True)  # GST state code, "23"
    inter_state = models.BooleanField(default=False)
    rounding = models.CharField(max_length=4)  # NONE / 0.50 / 1.00

    # Order-level discount, as asked for (the amount per line is on InvoiceLine)
    discount_kind = models.CharField(max_length=7, choices=DiscountKind.choices, blank=True)
    discount_value = MoneyField(default=0)  # percent (12.50) or rupees
    discount_reason = models.CharField(max_length=200, blank=True)
    discount_approved_by_id = models.BigIntegerField(null=True, blank=True)

    # Amounts (all rupees, 2 decimals)
    subtotal = MoneyField()  # Σ qty x price
    line_discount_total = MoneyField()
    order_discount_total = MoneyField()
    discount_total = MoneyField()
    taxable_total = MoneyField()  # lines only
    service_charge_pct = RateField(default=0)
    service_charge = MoneyField()
    service_charge_tax = MoneyField()
    # The service charge's own tax per component (part of the *_total fields below), so a
    # partial refund can reverse it exactly (Sprint 4.4).
    service_charge_cgst = MoneyField()
    service_charge_sgst = MoneyField()
    service_charge_igst = MoneyField()
    service_charge_cess = MoneyField()
    cgst_total = MoneyField()
    sgst_total = MoneyField()
    igst_total = MoneyField()
    cess_total = MoneyField()
    tax_total = MoneyField()  # lines + service charge
    total_before_round = MoneyField()
    round_off = MoneyField()  # may be negative
    grand_total = MoneyField()
    amount_due = MoneyField()
    amount_paid = MoneyField()  # completed payments allocated to this invoice
    amount_credited = MoneyField()  # credit notes
    amount_refunded = MoneyField()  # of those credit notes, money paid back to the guest

    # Complimentary bill (Sprint 4.4)
    is_complimentary = models.BooleanField(default=False)
    comp_reason = models.CharField(max_length=200, blank=True)
    comp_approved_by_id = models.BigIntegerField(null=True, blank=True)

    # Void (Sprint 4.4)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by_id = models.BigIntegerField(null=True, blank=True)
    void_approved_by_id = models.BigIntegerField(null=True, blank=True)
    void_reason = models.CharField(max_length=200, blank=True)

    printed_count = models.PositiveSmallIntegerField(default=0)

    # Snapshot of who sold and to whom (build plan §10.9 "Bill must show")
    seller = models.JSONField(default=dict)  # legal/brand name, GSTIN, FSSAI, address, phone
    outlet_name = models.CharField(max_length=120)
    order_no = models.PositiveIntegerField(null=True, blank=True)
    order_type = models.CharField(max_length=10)
    table_code = models.CharField(max_length=20, blank=True)
    guests = models.PositiveSmallIntegerField(null=True, blank=True)
    customer_name = models.CharField(max_length=120, blank=True)
    customer_phone = models.CharField(max_length=20, blank=True)
    delivery_address = models.CharField(max_length=300, blank=True)
    cashier_name = models.CharField(max_length=150, blank=True)
    footer_text = models.CharField(max_length=300, blank=True)

    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-issued_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["series", "number"], name="billing_unique_number"),
            # §10.2: one live invoice per order; a voided one may be followed by another.
            models.UniqueConstraint(
                fields=["order"],
                condition=~Q(status="VOIDED"),
                name="billing_one_live_invoice_per_order",
            ),
            models.CheckConstraint(condition=Q(grand_total__gte=0), name="billing_total_gte_0"),
            models.CheckConstraint(condition=Q(amount_due__gte=0), name="billing_due_gte_0"),
            models.CheckConstraint(
                condition=Q(amount_due__lte=models.F("grand_total")),
                name="billing_due_lte_total",
            ),
            models.CheckConstraint(
                condition=Q(
                    amount_due=models.F("grand_total")
                    - models.F("amount_paid")
                    - models.F("amount_credited")
                    + models.F("amount_refunded")
                ),
                name="billing_due_formula",
            ),
            models.CheckConstraint(
                condition=Q(amount_refunded__lte=models.F("amount_credited"))
                & Q(amount_refunded__lte=models.F("amount_paid"))
                & Q(amount_credited__lte=models.F("grand_total")),
                name="billing_refund_limits",
            ),
        ]
        indexes = [
            models.Index(fields=["outlet", "business_date"]),
            models.Index(fields=["outlet", "status"]),
        ]

    def __str__(self) -> str:
        return self.invoice_no

    @property
    def is_live(self) -> bool:
        return self.status != InvoiceStatus.VOIDED


class InvoiceLine(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="lines")
    order_item = models.ForeignKey("orders.OrderItem", on_delete=models.PROTECT, related_name="+")
    line_no = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=120)
    variant_name = models.CharField(max_length=60, blank=True)
    modifiers = models.JSONField(default=list, blank=True)  # as on OrderItem
    food_type = models.CharField(max_length=10, blank=True)
    hsn_sac = models.CharField(max_length=8, blank=True)
    tax_category_name = models.CharField(max_length=80)
    quantity = QuantityField()
    unit_price = MoneyField()
    gross = MoneyField()
    line_discount = MoneyField()
    order_discount = MoneyField()  # this line's share of the order discount
    taxable = MoneyField()
    cgst_rate = RateField(default=0)
    cgst = MoneyField()
    sgst_rate = RateField(default=0)
    sgst = MoneyField()
    igst_rate = RateField(default=0)
    igst = MoneyField()
    cess_rate = RateField(default=0)
    cess = MoneyField()
    tax = MoneyField()
    total = MoneyField()  # taxable + tax

    class Meta:
        ordering = ["invoice_id", "line_no"]
        constraints = [
            models.UniqueConstraint(fields=["invoice", "line_no"], name="billing_unique_line_no"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="billing_line_qty_gt_0"),
            models.CheckConstraint(condition=Q(taxable__gte=0), name="billing_line_taxable_gte_0"),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} x {self.name}"


class InvoiceTax(models.Model):
    class Component(models.TextChoices):
        CGST = "CGST", "CGST"
        SGST = "SGST", "SGST"
        IGST = "IGST", "IGST"
        CESS = "CESS", "Cess"

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="taxes")
    component = models.CharField(max_length=4, choices=Component.choices)
    rate = RateField()
    taxable = MoneyField()
    amount = MoneyField()
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["invoice_id", "sort_order"]

    def __str__(self) -> str:
        return f"{self.component} {self.rate}%: {self.amount}"


# --- Sprint 4.3-4.5: payments, credit notes, the cash drawer --------------------------------


class PaymentMethod(models.TextChoices):
    """Payment methods (build plan §10.6). Recorded, never processed: no gateway."""

    CASH = "CASH", "Cash"
    UPI = "UPI", "UPI"
    CARD = "CARD", "Card"
    OTHER = "OTHER", "Other"


class CashierSession(models.Model):
    """One person's cash drawer at one outlet, from opening cash to the counted close
    (build plan §11). One OPEN session per user per outlet. Payments and cash refunds
    belong to the session of whoever took them; expected cash is worked out from them."""

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        CLOSED = "CLOSED", "Closed"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey(
        "outlets.Outlet", on_delete=models.PROTECT, related_name="cashier_sessions"
    )
    user_id = models.BigIntegerField()  # the cashier (shared-schema user)
    device_id = models.UUIDField(null=True, blank=True)
    business_date = models.DateField()  # the day it was opened on (C5)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.OPEN)
    opened_at = models.DateTimeField()
    opening_cash = MoneyField()
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by_id = models.BigIntegerField(null=True, blank=True)
    # Filled at close; frozen from then on.
    expected_cash = MoneyField()
    expected_by_method = models.JSONField(default=dict, blank=True)  # {"UPI": "540.00", …}
    counted_cash = MoneyField(null=True, blank=True)
    variance = MoneyField(null=True, blank=True)  # counted - expected; negative = short
    variance_approved_by_id = models.BigIntegerField(null=True, blank=True)
    notes = models.CharField(max_length=500, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-opened_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["outlet", "user_id"],
                condition=Q(status="OPEN"),
                name="billing_one_open_session_per_user_outlet",
            ),
            models.CheckConstraint(
                condition=Q(opening_cash__gte=0), name="billing_session_opening_gte_0"
            ),
        ]
        indexes = [models.Index(fields=["outlet", "business_date"])]

    def __str__(self) -> str:
        return f"Session {self.public_id} ({self.status})"


class CashMovement(models.Model):
    """Petty cash in or out of the drawer: change brought in, a vendor paid (§11)."""

    class Kind(models.TextChoices):
        PAY_IN = "PAY_IN", "Pay in"
        PAY_OUT = "PAY_OUT", "Pay out"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    session = models.ForeignKey(CashierSession, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=7, choices=Kind.choices)
    amount = MoneyField()
    reason = models.CharField(max_length=200)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="billing_movement_gt_0")
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.amount}"


class Payment(models.Model):
    """Money received (build plan §10.6). ``amount`` is what counts towards the bill; for
    cash, ``tendered`` is what the guest handed over and ``change`` what went back."""

    class Status(models.TextChoices):
        COMPLETED = "COMPLETED", "Completed"
        REVERSED = "REVERSED", "Reversed"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    session = models.ForeignKey(CashierSession, on_delete=models.PROTECT, related_name="payments")
    method = models.CharField(max_length=5, choices=PaymentMethod.choices)
    amount = MoneyField()
    tendered = MoneyField(null=True, blank=True)  # cash only
    change = MoneyField()
    reference = models.CharField(max_length=60, blank=True)  # UPI txn id, card last 4
    note = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.COMPLETED)
    business_date = models.DateField()  # the trading day it was taken on (C5)
    received_at = models.DateTimeField()
    received_by_id = models.BigIntegerField(null=True, blank=True)
    device_id = models.UUIDField(null=True, blank=True)
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversed_by_id = models.BigIntegerField(null=True, blank=True)
    reverse_approved_by_id = models.BigIntegerField(null=True, blank=True)
    reverse_reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["received_at", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="billing_payment_gt_0"),
            models.CheckConstraint(condition=Q(change__gte=0), name="billing_change_gte_0"),
            models.CheckConstraint(
                condition=Q(tendered__isnull=True) | Q(method="CASH"),
                name="billing_tendered_cash_only",
            ),
        ]
        indexes = [
            models.Index(fields=["outlet", "received_at", "method"]),
            models.Index(fields=["outlet", "business_date"]),  # reports and day-end
        ]

    def __str__(self) -> str:
        return f"{self.method} {self.amount}"


class PaymentAllocation(models.Model):
    """Which invoice a payment settles (PRD §14.4). In Phase 1 each payment settles one
    invoice in full; the table lets a later phase pay several bills at once."""

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="allocations")
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="allocations")
    amount = MoneyField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="billing_allocation_gt_0"),
            models.UniqueConstraint(fields=["payment", "invoice"], name="billing_unique_alloc"),
        ]

    def __str__(self) -> str:
        return f"{self.amount} to invoice {self.invoice_id}"


class CreditNote(models.Model):
    """A refund against an issued invoice (build plan §10.7), full or partial, with tax
    reversed in the same proportion as the original. Numbered from the outlet's
    credit-note series of the year it is issued in (B13). ``refund_paid`` is the money
    given back (0 when the credit only lowers what the guest still owes)."""

    class Mode(models.TextChoices):
        FULL = "FULL", "Everything not yet refunded"
        LINES = "LINES", "Chosen lines and quantities"
        AMOUNT = "AMOUNT", "An amount"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="credit_notes")
    series = models.ForeignKey(
        "restaurant.InvoiceSeries", on_delete=models.PROTECT, related_name="+"
    )
    fy = models.CharField(max_length=7)
    number = models.PositiveIntegerField()
    credit_note_no = models.CharField(max_length=16, unique=True)  # "DRVC/2627/00007"
    business_date = models.DateField()  # its own day, not the invoice's (§10.7)
    issued_at = models.DateTimeField()
    issued_by_id = models.BigIntegerField(null=True, blank=True)
    approved_by_id = models.BigIntegerField(null=True, blank=True)
    mode = models.CharField(max_length=6, choices=Mode.choices)
    reason = models.CharField(max_length=200)
    # Amounts credited
    taxable_total = MoneyField()  # lines
    service_charge = MoneyField()
    cgst_total = MoneyField()
    sgst_total = MoneyField()
    igst_total = MoneyField()
    cess_total = MoneyField()
    tax_total = MoneyField()
    round_off = MoneyField()
    total = MoneyField()
    # Money given back
    refund_method = models.CharField(max_length=5, choices=PaymentMethod.choices, blank=True)
    refund_paid = MoneyField()
    refund_reference = models.CharField(max_length=60, blank=True)
    session = models.ForeignKey(
        CashierSession,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="refunds",
    )
    printed_count = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-issued_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["series", "number"], name="billing_unique_cn_number"),
            models.CheckConstraint(condition=Q(total__gt=0), name="billing_cn_total_gt_0"),
            models.CheckConstraint(
                condition=Q(refund_paid=0) | Q(refund_paid=models.F("total")),
                name="billing_cn_refund_all_or_nothing",
            ),
        ]
        indexes = [models.Index(fields=["outlet", "business_date"])]

    def __str__(self) -> str:
        return self.credit_note_no


class CreditNoteLine(models.Model):
    """What one credit note takes back from one part of the invoice: a line (with the
    quantity, for line refunds), the service charge, or the round-off."""

    class Part(models.TextChoices):
        LINE = "LINE", "Line"
        SERVICE_CHARGE = "SERVICE_CHARGE", "Service charge"
        ROUND_OFF = "ROUND_OFF", "Round-off"

    credit_note = models.ForeignKey(CreditNote, on_delete=models.CASCADE, related_name="lines")
    part = models.CharField(max_length=14, choices=Part.choices)
    invoice_line = models.ForeignKey(
        InvoiceLine, on_delete=models.PROTECT, null=True, blank=True, related_name="credits"
    )
    quantity = QuantityField(default=0)  # 0 for an amount refund (value only)
    taxable = MoneyField()
    cgst = MoneyField()
    sgst = MoneyField()
    igst = MoneyField()
    cess = MoneyField()
    total = MoneyField()

    class Meta:
        ordering = ["credit_note_id", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=0), name="billing_cnl_qty_gte_0"),
            models.CheckConstraint(
                condition=Q(part="LINE", invoice_line__isnull=False)
                | (~Q(part="LINE") & Q(invoice_line__isnull=True)),
                name="billing_cnl_line_part",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.part} {self.total}"


# Choice sets used by request serializers (named in the API schema, config/settings/base.py)
REFUND_METHOD_CHOICES = [("", "No money paid back"), *PaymentMethod.choices]
AFTER_VOID_CHOICES = [
    ("REBILL", "Keep the order open to bill again"),
    ("END", "End the order too"),
]
