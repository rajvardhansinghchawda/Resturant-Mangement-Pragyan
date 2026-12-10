"""Voids and credit notes (build plan §10.7, edge cases B7, B13-B16; Sprint 4.4).

Void: an issued bill with no money on it (no completed payments; reverse today's
payments first, B16) and no credit notes. Its number is kept, its status becomes VOIDED,
and the order either stays open to be billed again (B7) or ends: cancelled if the
kitchen hasn't started, voided if it has ("was the food made?").

Credit note: a refund of a PAID or PARTIALLY_PAID bill. The original invoice is never
edited. Its amounts are taken from what is still refundable on the invoice, so the
credit notes of one bill can never add up to more than the bill:

- FULL: everything not yet refunded.
- LINES: chosen quantities of chosen lines (B15: until the refunded quantity reaches the
  billed quantity). Each line gives back its discounted amount with its own tax (B14),
  plus its share of the service charge.
- AMOUNT: a rupee amount, taken from every part of the bill in proportion; the paisa
  left over by rounding sits in the credit note's round-off.

Tax is reversed in the same proportion as it was charged: each component of each part
is credited separately. The number comes from the outlet's credit-note series of the
year the credit note is issued in (B13), so a refund in April of a March bill gets the
new year's number and names the old bill.

``refund_method`` says how the money goes back (cash, UPI, card, other: taken from the
refunder's open cash drawer) or is empty when the credit only lowers what the guest
still owes. Money paid back can't exceed what was paid and not yet refunded.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import Sum
from django.http import HttpRequest
from django.utils import timezone

from apps.tenant.access.approvals import Approval
from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from apps.tenant.billing.cash import (
    AMOUNT_FIELDS,
    _session_not_open,
    _user_id,
    apply_amounts,
    lock_invoice,
    open_session_for,
)
from apps.tenant.billing.models import (
    CreditNote,
    CreditNoteLine,
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    Payment,
)
from apps.tenant.orders.models import OrderStatus
from apps.tenant.orders.services import cancel_order, reopen_if_closed, void_order
from apps.tenant.restaurant.models import InvoiceSeries
from apps.tenant.restaurant.services import allocate_number
from common.business_date import outlet_business_date
from common.errors import ApiError, ErrorCode
from common.money import ZERO, round_money
from common.validation import field_error

COMPONENTS = ("cgst", "sgst", "igst", "cess")
Part = CreditNoteLine.Part


# --- Void -------------------------------------------------------------------------------------


class AfterVoid:
    REBILL = "REBILL"  # the order stays open; bill it again (B7)
    END = "END"  # the order ends too


@transaction.atomic
def void_invoice(
    request: HttpRequest,
    public_id: Any,
    *,
    reason: str,
    then: str,
    food_made: bool,
    approval: Approval,
) -> Invoice:
    if not reason.strip():
        raise field_error("reason", "Say why the bill is voided.")
    invoice = lock_invoice(public_id)
    if invoice.status == InvoiceStatus.VOIDED:
        raise ApiError(ErrorCode.INVALID_TRANSITION, "This bill is already voided.")
    if invoice.credit_notes.exists():
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "This bill has credit notes, so it can't be voided. Refund the rest instead.",
        )
    if invoice.allocations.filter(payment__status=Payment.Status.COMPLETED).exists():
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "Money has been taken on this bill. Reverse today's payments first, or refund it "
            "with a credit note.",
        )
    now = timezone.now()
    user_id = _user_id(request)
    invoice.status = InvoiceStatus.VOIDED
    invoice.voided_at = now
    invoice.voided_by_id = user_id
    invoice.void_approved_by_id = approval.approver_user_id
    invoice.void_reason = reason.strip()
    invoice.version += 1
    invoice.save()
    order = invoice.order
    reopen_if_closed(order, actor_user_id=user_id, reason="bill voided")
    record_event(
        actions.INVOICE_VOIDED,
        request=request,
        approver_user_id=approval.approver_user_id,
        outlet_id=invoice.outlet_id,
        target_type="invoice",
        target_id=invoice.public_id,
        data={
            "invoice_no": invoice.invoice_no,
            "grand_total": str(invoice.grand_total),
            "reason": invoice.void_reason,
            "then": then,
        },
    )
    if then == AfterVoid.END:
        order.refresh_from_db()
        if order.status in (OrderStatus.PLACED, OrderStatus.ACCEPTED):
            cancel_order(
                request,
                order.public_id,
                reason=reason,
                approval=approval,
                expected_status=order.status,
            )
        else:
            void_order(
                request, order.public_id, reason=reason, food_made=food_made, approval=approval
            )
    return invoice


# --- Credit notes: what is left to refund ------------------------------------------------------


@dataclass
class Bucket:
    """One part of an invoice and how much of it is still refundable."""

    part: str
    line: InvoiceLine | None
    quantity: Decimal  # lines: quantity not yet refunded
    taxable: Decimal
    tax: dict[str, Decimal]

    @property
    def total(self) -> Decimal:
        return self.taxable + sum(self.tax.values(), ZERO)


@dataclass
class CreditPart:
    part: str
    line: InvoiceLine | None
    quantity: Decimal
    taxable: Decimal
    tax: dict[str, Decimal]
    total: Decimal

    @property
    def is_empty(self) -> bool:
        return self.total == 0 and self.taxable == 0 and not any(self.tax.values())


@dataclass
class CreditPlan:
    invoice: Invoice
    mode: str
    parts: list[CreditPart] = field(default_factory=list)
    refundable: Decimal = ZERO  # what was refundable before this credit note

    def _sum(self, pred: Any, attr: str) -> Decimal:
        return sum((getattr(p, attr) for p in self.parts if pred(p)), ZERO)

    @property
    def taxable_total(self) -> Decimal:
        return self._sum(lambda p: p.part == Part.LINE, "taxable")

    @property
    def service_charge(self) -> Decimal:
        return self._sum(lambda p: p.part == Part.SERVICE_CHARGE, "taxable")

    def component(self, name: str) -> Decimal:
        return sum((p.tax[name] for p in self.parts if p.part != Part.ROUND_OFF), ZERO)

    @property
    def tax_total(self) -> Decimal:
        return sum((self.component(c) for c in COMPONENTS), ZERO)

    @property
    def round_off(self) -> Decimal:
        return self._sum(lambda p: p.part == Part.ROUND_OFF, "total")

    @property
    def total(self) -> Decimal:
        return sum((p.total for p in self.parts), ZERO)


def remaining(invoice: Invoice) -> list[Bucket]:
    """Every part of the invoice with what hasn't been credited yet."""
    credited: dict[tuple[str, int | None], dict[str, Decimal]] = defaultdict(
        lambda: defaultdict(lambda: ZERO)
    )
    rows = (
        CreditNoteLine.objects.filter(credit_note__invoice=invoice)
        .values("part", "invoice_line_id")
        .annotate(
            quantity=Sum("quantity"),
            taxable=Sum("taxable"),
            total=Sum("total"),
            **{c: Sum(c) for c in COMPONENTS},
        )
    )
    for row in rows:
        values: dict[str, Any] = dict(row)
        bucket = credited[(values["part"], values["invoice_line_id"])]
        for name in ("quantity", "taxable", "total", *COMPONENTS):
            bucket[name] = values[name] or ZERO
    buckets: list[Bucket] = []
    for line in invoice.lines.all():
        done = credited[(Part.LINE, line.pk)]
        buckets.append(
            Bucket(
                part=Part.LINE,
                line=line,
                quantity=line.quantity - done["quantity"],
                taxable=line.taxable - done["taxable"],
                tax={c: getattr(line, c) - done[c] for c in COMPONENTS},
            )
        )
    done = credited[(Part.SERVICE_CHARGE, None)]
    buckets.append(
        Bucket(
            part=Part.SERVICE_CHARGE,
            line=None,
            quantity=ZERO,
            taxable=invoice.service_charge - done["taxable"],
            tax={c: getattr(invoice, f"service_charge_{c}") - done[c] for c in COMPONENTS},
        )
    )
    done = credited[(Part.ROUND_OFF, None)]
    buckets.append(
        Bucket(
            part=Part.ROUND_OFF,
            line=None,
            quantity=ZERO,
            taxable=invoice.round_off - done["total"],  # round-off has no tax
            tax={c: ZERO for c in COMPONENTS},
        )
    )
    return buckets


def _take(bucket: Bucket, fraction: Decimal | None, quantity: Decimal = ZERO) -> CreditPart:
    """Credit ``fraction`` of what is left in the bucket (None = all of it)."""
    if fraction is None:
        taxable, tax = bucket.taxable, dict(bucket.tax)
    else:
        taxable = round_money(bucket.taxable * fraction)
        tax = {c: round_money(v * fraction) for c, v in bucket.tax.items()}
    if bucket.part == Part.ROUND_OFF:
        return CreditPart(bucket.part, None, ZERO, ZERO, {c: ZERO for c in COMPONENTS}, taxable)
    return CreditPart(
        bucket.part, bucket.line, quantity, taxable, tax, taxable + sum(tax.values(), ZERO)
    )


@dataclass(frozen=True)
class CreditRequest:
    mode: str
    lines: tuple[tuple[int, Decimal], ...] = ()  # (line_no, quantity)
    amount: Decimal | None = None
    reason: str = ""
    refund_method: str = ""  # "" = no money paid back
    refund_reference: str = ""


def plan_credit(invoice: Invoice, req: CreditRequest) -> CreditPlan:
    buckets = remaining(invoice)
    refundable = sum((b.total for b in buckets), ZERO)
    plan = CreditPlan(invoice=invoice, mode=req.mode, refundable=refundable)
    if refundable <= 0:
        raise ApiError(ErrorCode.INVALID_TRANSITION, "Everything on this bill has been refunded.")

    if req.mode == CreditNote.Mode.FULL:
        plan.parts = [_take(b, None, b.quantity) for b in buckets]
    elif req.mode == CreditNote.Mode.AMOUNT:
        amount = round_money(req.amount or ZERO)
        if amount <= 0:
            raise field_error("amount", "Enter an amount above zero.")
        if amount > refundable:
            raise ApiError(
                ErrorCode.VALIDATION_ERROR,
                f"₹{amount} is more than the ₹{refundable} still refundable on this bill.",
                status_code=409,
                details={"refundable": str(refundable)},
            )
        if amount == refundable:
            plan.parts = [_take(b, None, b.quantity) for b in buckets]
        else:
            fraction = amount / refundable
            plan.parts = [_take(b, fraction) for b in buckets]
            leftover = amount - plan.total  # rounding: into the round-off part
            rounding = next(p for p in plan.parts if p.part == Part.ROUND_OFF)
            rounding.total += leftover
    elif req.mode == CreditNote.Mode.LINES:
        if not req.lines:
            raise field_error("lines", "Choose what to refund.")
        by_no = {b.line.line_no: b for b in buckets if b.line is not None}
        lines_left = sum((b.taxable for b in buckets if b.part == Part.LINE), ZERO)
        taken_taxable = ZERO
        fully = set()
        seen = set()
        for index, (line_no, quantity) in enumerate(req.lines):
            bucket = by_no.get(line_no)
            if bucket is None or line_no in seen:
                raise field_error(f"lines[{index}].line_no", "That line isn't on this bill.")
            seen.add(line_no)
            if quantity <= 0:
                raise field_error(f"lines[{index}].quantity", "Enter a quantity above zero.")
            if quantity > bucket.quantity:  # B15
                name = bucket.line.name if bucket.line else "this line"
                raise ApiError(
                    ErrorCode.INVALID_TRANSITION,
                    f"Only {bucket.quantity.normalize():f} of {name} can still be refunded.",
                    details={"line_no": line_no, "refundable_quantity": str(bucket.quantity)},
                )
            whole = quantity == bucket.quantity
            part = _take(bucket, None if whole else quantity / bucket.quantity, quantity)
            plan.parts.append(part)
            taken_taxable += part.taxable
            if whole:
                fully.add(line_no)
        everything = all(
            b.line is not None and (b.line.line_no in fully or b.quantity == 0)
            for b in buckets
            if b.part == Part.LINE
        )
        for bucket in buckets:
            if bucket.part == Part.SERVICE_CHARGE:
                share = None if everything or not lines_left else taken_taxable / lines_left
                plan.parts.append(_take(bucket, share))
            elif bucket.part == Part.ROUND_OFF and everything:
                plan.parts.append(_take(bucket, None))
    else:
        raise field_error("mode", "Choose FULL, LINES or AMOUNT.")

    plan.parts = [p for p in plan.parts if not p.is_empty]
    if plan.total <= 0:
        raise ApiError(ErrorCode.INVALID_TRANSITION, "There is nothing left to refund there.")
    return plan


def _check_payout(invoice: Invoice, plan: CreditPlan, req: CreditRequest) -> Decimal:
    if req.refund_method:
        payout = plan.total
        can_pay = invoice.amount_paid - invoice.amount_refunded
        if payout > can_pay:
            raise ApiError(
                ErrorCode.VALIDATION_ERROR,
                f"₹{payout} is more than the ₹{can_pay} the guest has paid and not had back.",
                status_code=409,
                details={"refundable_money": str(can_pay)},
            )
        return payout
    if plan.total > invoice.amount_due:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "The guest has paid for this. Choose how the money goes back to them.",
            status_code=409,
            details={"amount_due": str(invoice.amount_due)},
        )
    return ZERO


def _refundable_invoice(invoice: Invoice) -> None:
    if invoice.status == InvoiceStatus.VOIDED:
        raise ApiError(ErrorCode.INVALID_TRANSITION, "This bill was voided.")
    if invoice.status == InvoiceStatus.ISSUED:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "Nothing has been paid on this bill. Void it instead of refunding.",
        )


def preview_credit(public_id: Any, req: CreditRequest) -> tuple[CreditPlan, Decimal]:
    invoice = Invoice.objects.filter(public_id=public_id).first()
    if invoice is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    _refundable_invoice(invoice)
    plan = plan_credit(invoice, req)
    return plan, _check_payout(invoice, plan, req)


@transaction.atomic
def issue_credit_note(
    request: HttpRequest | None, public_id: Any, req: CreditRequest, *, approval: Approval
) -> CreditNote:
    if not req.reason.strip():
        raise field_error("reason", "Say why the money is refunded.")
    invoice = lock_invoice(public_id)
    _refundable_invoice(invoice)
    plan = plan_credit(invoice, req)
    payout = _check_payout(invoice, plan, req)
    user_id = _user_id(request)
    session = None
    if payout:
        session = open_session_for(invoice.outlet_id, user_id)
        if session is None:
            raise _session_not_open(invoice.outlet)
    now = timezone.now()
    allocated = allocate_number(invoice.outlet, InvoiceSeries.Kind.CREDIT_NOTE, now)
    note = CreditNote.objects.create(
        outlet=invoice.outlet,
        invoice=invoice,
        series=allocated.series,
        fy=allocated.series.fy,
        number=allocated.number,
        credit_note_no=allocated.text,
        business_date=outlet_business_date(invoice.outlet, now),
        issued_at=now,
        issued_by_id=user_id,
        approved_by_id=approval.approver_user_id,
        mode=req.mode,
        reason=req.reason.strip(),
        taxable_total=plan.taxable_total,
        service_charge=plan.service_charge,
        cgst_total=plan.component("cgst"),
        sgst_total=plan.component("sgst"),
        igst_total=plan.component("igst"),
        cess_total=plan.component("cess"),
        tax_total=plan.tax_total,
        round_off=plan.round_off,
        total=plan.total,
        refund_method=req.refund_method,
        refund_paid=payout,
        refund_reference=req.refund_reference.strip(),
        session=session,
    )
    CreditNoteLine.objects.bulk_create(
        CreditNoteLine(
            credit_note=note,
            part=p.part,
            invoice_line=p.line,
            quantity=p.quantity,
            taxable=p.taxable,
            total=p.total,
            **{c: p.tax[c] for c in COMPONENTS},
        )
        for p in plan.parts
    )
    invoice.amount_credited += note.total
    invoice.amount_refunded += payout
    apply_amounts(invoice)
    invoice.save(update_fields=[*AMOUNT_FIELDS, "updated_at"])
    record_event(
        actions.CREDIT_NOTE_ISSUED,
        request=request,
        approver_user_id=approval.approver_user_id,
        outlet_id=invoice.outlet_id,
        target_type="invoice",
        target_id=invoice.public_id,
        data={
            "credit_note_no": note.credit_note_no,
            "invoice_no": invoice.invoice_no,
            "mode": note.mode,
            "total": str(note.total),
            "tax": str(note.tax_total),
            "refund_method": note.refund_method,
            "refund_paid": str(payout),
            "reason": note.reason,
        },
    )
    return note


@transaction.atomic
def print_credit_note(request: HttpRequest | None, public_id: Any) -> tuple[CreditNote, bool]:
    note = CreditNote.objects.select_for_update().filter(public_id=public_id).first()
    if note is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    duplicate = note.printed_count > 0
    note.printed_count += 1
    note.save(update_fields=["printed_count"])
    if duplicate:
        record_event(
            actions.CREDIT_NOTE_REPRINTED,
            request=request,
            outlet_id=note.outlet_id,
            target_type="credit_note",
            target_id=note.public_id,
            data={"credit_note_no": note.credit_note_no, "times_printed": note.printed_count},
        )
    return note, duplicate
