"""Payments and the cash drawer (build plan §10.6, §11; Sprint 4.3 and 4.5).

Every payment is taken inside the receiver's OPEN ``CashierSession`` at the invoice's
outlet (``409 session_not_open`` otherwise, edge case C3). One request records one or
more payments (a split bill, B9) in one transaction, under an Idempotency-Key (B3).

Locks, in the order used everywhere: the order, then the invoice, then the session.
Two cashiers settling one bill at once (B4): the second waits for the first, then sees
the new ``amount_due``; a payment that would now be too much is ``409 payment_exceeds_due``.

Only cash may be more than what is due: the guest hands over ₹2,000 for ₹1,840, the
payment counts 1,840, ``tendered`` is 2,000 and ``change`` 160 (B10).

Expected cash in a drawer (§11) = opening cash + cash payments - cash refunds + pay-ins
- pay-outs. Reversed payments don't count. UPI and card are totalled for matching
against the UPI app and the card machine, not counted.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.http import HttpRequest
from django.utils import timezone

from apps.tenant.access.context import get_access
from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from apps.tenant.billing.models import (
    CashierSession,
    CashMovement,
    CreditNote,
    Invoice,
    InvoiceStatus,
    Payment,
    PaymentAllocation,
    PaymentMethod,
)
from apps.tenant.orders.services import close_if_settled, lock_order, reopen_if_closed
from apps.tenant.outlets.models import Outlet
from apps.tenant.restaurant.services import settings_for
from common.business_date import outlet_business_date
from common.errors import ApiError, ErrorCode
from common.money import ZERO, round_money
from common.validation import field_error

MANAGE_SESSIONS = "cash_session.manage"
OWN_SESSION = "cash_session.own"


def _user_id(request: HttpRequest | None) -> int | None:
    access = get_access(request) if request is not None else None
    return access.user_id if access else None


# --- Invoice amounts ------------------------------------------------------------------------


def apply_amounts(invoice: Invoice) -> None:
    """Recalculate ``amount_due`` and the status from the stored totals (§10.6). The
    caller saves. A voided invoice keeps its status."""
    invoice.amount_due = (
        invoice.grand_total
        - invoice.amount_paid
        - invoice.amount_credited
        + invoice.amount_refunded
    )
    if invoice.amount_due < 0:  # the services check first; the database checks too
        raise ApiError(ErrorCode.VALIDATION_ERROR, "That would leave the bill below zero.")
    if invoice.status == InvoiceStatus.VOIDED:
        return
    if invoice.amount_due == 0:
        invoice.status = InvoiceStatus.PAID
    elif invoice.amount_paid - invoice.amount_refunded > 0:
        invoice.status = InvoiceStatus.PARTIALLY_PAID
    else:
        invoice.status = InvoiceStatus.ISSUED


AMOUNT_FIELDS = ["amount_due", "amount_paid", "amount_credited", "amount_refunded", "status"]


def lock_invoice(public_id: Any) -> Invoice:
    """Lock the invoice's order, then the invoice (the lock order of the whole app)."""
    found = Invoice.objects.filter(public_id=public_id).select_related("order").first()
    if found is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    lock_order(found.order.public_id)
    return Invoice.objects.select_for_update().select_related("order", "outlet").get(pk=found.pk)


# --- Sessions ---------------------------------------------------------------------------------


def open_session_for(outlet_id: int, user_id: int | None) -> CashierSession | None:
    if user_id is None:
        return None
    return CashierSession.objects.filter(
        outlet_id=outlet_id, user_id=user_id, status=CashierSession.Status.OPEN
    ).first()


def _session_not_open(outlet: Outlet) -> ApiError:
    return ApiError(
        ErrorCode.SESSION_NOT_OPEN,
        f"Open your cash drawer at {outlet.name} before taking money (enter the opening "
        "cash; ₹0 is fine).",
        details={"outlet": str(outlet.public_id)},
    )


@transaction.atomic
def open_session(
    request: HttpRequest, outlet: Outlet, *, opening_cash: Decimal, device_id: Any = None
) -> CashierSession:
    user_id = _user_id(request)
    if user_id is None:
        raise ApiError(ErrorCode.NOT_AUTHENTICATED, "Please log in.")
    existing = open_session_for(outlet.pk, user_id)
    if existing is not None:
        raise _already_open(existing)
    now = timezone.now()
    try:
        with transaction.atomic():
            session = CashierSession.objects.create(
                outlet=outlet,
                user_id=user_id,
                device_id=device_id,
                business_date=outlet_business_date(outlet, now),
                opened_at=now,
                opening_cash=round_money(opening_cash),
            )
    except IntegrityError:  # opened at the same moment on another device
        existing = open_session_for(outlet.pk, user_id)
        if existing is None:
            raise
        raise _already_open(existing) from None
    record_event(
        actions.SESSION_OPENED,
        request=request,
        outlet_id=outlet.pk,
        target_type="cash_session",
        target_id=session.public_id,
        data={
            "opening_cash": str(session.opening_cash),
            "business_date": str(session.business_date),
        },
    )
    return session


def _already_open(session: CashierSession) -> ApiError:
    # C1: yesterday's forgotten drawer must be closed before a new one opens.
    return ApiError(
        ErrorCode.INVALID_TRANSITION,
        f"You already have a cash drawer open here, opened for {session.business_date:%d %b %Y}."
        " Close it first.",
        details={"session": str(session.public_id), "business_date": str(session.business_date)},
    )


@dataclass
class MethodTotal:
    method: str
    payments: Decimal = ZERO
    refunds: Decimal = ZERO

    @property
    def net(self) -> Decimal:
        return self.payments - self.refunds


@dataclass
class SessionTotals:
    opening_cash: Decimal
    pay_ins: Decimal
    pay_outs: Decimal
    payment_count: int
    by_method: dict[str, MethodTotal] = field(default_factory=dict)

    @property
    def cash(self) -> MethodTotal:
        return self.by_method[PaymentMethod.CASH]

    @property
    def expected_cash(self) -> Decimal:
        return self.opening_cash + self.cash.net + self.pay_ins - self.pay_outs


def session_totals(session: CashierSession) -> SessionTotals:
    by_method = {m: MethodTotal(m) for m in PaymentMethod.values}
    payments = (
        Payment.objects.filter(session=session, status=Payment.Status.COMPLETED)
        .values("method")
        .annotate(total=Sum("amount"))
    )
    for row in payments:
        by_method[row["method"]].payments = row["total"] or ZERO
    count = Payment.objects.filter(session=session, status=Payment.Status.COMPLETED).count()
    refunds = (
        CreditNote.objects.filter(session=session, refund_paid__gt=0)
        .values("refund_method")
        .annotate(total=Sum("refund_paid"))
    )
    for refund in refunds:
        by_method[refund["refund_method"]].refunds = refund["total"] or ZERO
    moves: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for move in session.movements.values("kind").annotate(total=Sum("amount")):
        moves[move["kind"]] = move["total"] or ZERO
    return SessionTotals(
        opening_cash=session.opening_cash,
        pay_ins=moves[CashMovement.Kind.PAY_IN],
        pay_outs=moves[CashMovement.Kind.PAY_OUT],
        payment_count=count,
        by_method=by_method,
    )


def lock_session(public_id: Any) -> CashierSession:
    session = (
        CashierSession.objects.select_for_update()
        .select_related("outlet")
        .filter(public_id=public_id)
        .first()
    )
    if session is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    return session


def _must_be_open(session: CashierSession) -> None:
    if session.status != CashierSession.Status.OPEN:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "This cash drawer is already closed.",
            details={"current_status": session.status},
        )


@transaction.atomic
def add_movement(
    request: HttpRequest, public_id: Any, *, kind: str, amount: Decimal, reason: str
) -> CashMovement:
    session = lock_session(public_id)
    _must_be_open(session)
    if not reason.strip():
        raise field_error("reason", "Say what the money was for.")
    movement = CashMovement.objects.create(
        session=session,
        kind=kind,
        amount=round_money(amount),
        reason=reason.strip(),
        created_by_id=_user_id(request),
    )
    record_event(
        actions.CASH_MOVEMENT,
        request=request,
        outlet_id=session.outlet_id,
        target_type="cash_session",
        target_id=session.public_id,
        data={"kind": kind, "amount": str(movement.amount), "reason": movement.reason},
    )
    return movement


def variance_needs_approval(session: CashierSession, variance: Decimal) -> bool:
    return abs(variance) > settings_for(session.outlet).cash_variance_approval


@transaction.atomic
def close_session(
    request: HttpRequest,
    public_id: Any,
    *,
    counted_cash: Decimal,
    notes: str,
    variance_approved: bool,
    approver_user_id: int | None = None,
) -> CashierSession:
    """Count the drawer and close it. ``variance_approved``: the view has established
    that whoever closes may accept a variance above the outlet's threshold (they hold
    ``cash_session.manage``, or a manager typed their PIN). Re-checked here under the
    lock, because a payment may have landed in between."""
    session = lock_session(public_id)
    _must_be_open(session)
    totals = session_totals(session)
    counted = round_money(counted_cash)
    variance = counted - totals.expected_cash
    if variance_needs_approval(session, variance):
        if not notes.strip():
            raise field_error(
                "notes", "Explain the difference between the count and what was expected."
            )
        if not variance_approved:
            raise ApiError(
                ErrorCode.APPROVAL_REQUIRED,
                "The difference is above the limit. A manager must approve it with their PIN.",
                details={"permission": MANAGE_SESSIONS, "variance": str(variance)},
            )
    now = timezone.now()
    session.status = CashierSession.Status.CLOSED
    session.closed_at = now
    session.closed_by_id = _user_id(request)
    session.expected_cash = totals.expected_cash
    session.expected_by_method = {
        m: str(t.net) for m, t in totals.by_method.items() if m != PaymentMethod.CASH
    }
    session.counted_cash = counted
    session.variance = variance
    session.variance_approved_by_id = approver_user_id
    session.notes = notes.strip()
    session.version += 1
    session.save()
    record_event(
        actions.SESSION_CLOSED,
        request=request,
        approver_user_id=approver_user_id,
        outlet_id=session.outlet_id,
        target_type="cash_session",
        target_id=session.public_id,
        data={
            "expected_cash": str(session.expected_cash),
            "counted_cash": str(counted),
            "variance": str(variance),
            "notes": session.notes,
        },
    )
    return session


# --- Payments ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tender:
    method: str
    amount: Decimal
    tendered: Decimal | None = None
    reference: str = ""
    note: str = ""


def _exceeds(message: str, due: Decimal, **details: Any) -> ApiError:
    return ApiError(
        ErrorCode.PAYMENT_EXCEEDS_DUE, message, details={"amount_due": str(due), **details}
    )


@transaction.atomic
def record_payments(
    request: HttpRequest, invoice_id: Any, tenders: list[Tender], *, device_id: Any = None
) -> tuple[Invoice, list[Payment]]:
    invoice = lock_invoice(invoice_id)
    if invoice.status == InvoiceStatus.VOIDED:
        raise ApiError(ErrorCode.INVALID_TRANSITION, f"Bill {invoice.invoice_no} was voided.")
    if invoice.amount_due == 0:
        raise _exceeds(f"Bill {invoice.invoice_no} is already paid.", ZERO)
    user_id = _user_id(request)
    session = open_session_for(invoice.outlet_id, user_id)
    if session is None:
        raise _session_not_open(invoice.outlet)
    session = CashierSession.objects.select_for_update().get(pk=session.pk)
    allowed = set(settings_for(invoice.outlet).payment_methods or [])
    now = timezone.now()
    today = outlet_business_date(invoice.outlet, now)
    remaining = invoice.amount_due
    made: list[Payment] = []
    for index, tender in enumerate(tenders):
        where = f"payments[{index}]"
        if tender.method not in allowed:  # B21
            raise field_error(
                f"{where}.method",
                f"{PaymentMethod(tender.method).label} isn't accepted at this outlet.",
            )
        amount = round_money(tender.amount)
        if amount <= 0:
            raise field_error(f"{where}.amount", "Enter an amount above zero.")
        if remaining == 0:
            raise _exceeds("The bill is already covered. Remove the extra payment.", remaining)
        tendered = change = None
        if tender.method == PaymentMethod.CASH:
            given = round_money(tender.tendered) if tender.tendered is not None else None
            if given is not None and given < amount:
                raise field_error(
                    f"{where}.tendered", "The cash handed over is less than the amount."
                )
            if amount > remaining:  # the guest handed over more: the rest is change
                given = max(given or amount, amount)
                amount = remaining
            if given is not None:
                tendered, change = given, given - amount
        else:
            if tender.tendered is not None:
                raise field_error(f"{where}.tendered", "Only cash has an amount handed over.")
            if amount > remaining:
                raise _exceeds(
                    f"₹{amount} by {PaymentMethod(tender.method).label} is more than the "
                    f"₹{remaining} still due. Only cash can be more (the rest is change).",
                    remaining,
                    index=index,
                )
        payment = Payment.objects.create(
            outlet=invoice.outlet,
            session=session,
            method=tender.method,
            amount=amount,
            tendered=tendered,  # type: ignore[misc]  # nullable; the stubs miss it
            change=change or ZERO,
            reference=tender.reference.strip(),
            note=tender.note.strip(),
            business_date=today,
            received_at=now,
            received_by_id=user_id,
            device_id=device_id,
        )
        PaymentAllocation.objects.create(payment=payment, invoice=invoice, amount=amount)
        made.append(payment)
        remaining -= amount
    invoice.amount_paid += sum((p.amount for p in made), ZERO)
    apply_amounts(invoice)
    invoice.save(update_fields=[*AMOUNT_FIELDS, "updated_at"])
    record_event(
        actions.PAYMENT_RECORDED,
        request=request,
        outlet_id=invoice.outlet_id,
        target_type="invoice",
        target_id=invoice.public_id,
        data={
            "invoice_no": invoice.invoice_no,
            "payments": [
                {"method": p.method, "amount": str(p.amount), "change": str(p.change)} for p in made
            ],
            "amount_due": str(invoice.amount_due),
        },
    )
    if invoice.status == InvoiceStatus.PAID:
        close_if_settled(invoice.order, now)
    return invoice, made


@transaction.atomic
def reverse_payment(
    request: HttpRequest, public_id: Any, *, reason: str, approver_user_id: int | None
) -> Payment:
    """B8: a payment that didn't really happen (a failed UPI transfer). Only on the
    business date it was taken and while its drawer is open; later, refund with a credit
    note. The bill goes back to unpaid or partly paid, and a closed order reopens."""
    found = (
        PaymentAllocation.objects.filter(payment__public_id=public_id)
        .select_related("invoice")
        .first()
    )
    if found is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    if not reason.strip():
        raise field_error("reason", "Say why the payment is reversed.")
    invoice = lock_invoice(found.invoice.public_id)
    payment = Payment.objects.select_for_update().select_related("session").get(pk=found.payment_id)
    if payment.status == Payment.Status.REVERSED:
        raise ApiError(ErrorCode.INVALID_TRANSITION, "This payment was already reversed.")
    now = timezone.now()
    if payment.business_date != outlet_business_date(invoice.outlet, now):
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "Only payments taken today can be reversed. Refund it with a credit note instead.",
        )
    if payment.session.status != CashierSession.Status.OPEN:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "The cash drawer this payment went into is closed. Refund it with a credit note.",
        )
    if invoice.amount_paid - payment.amount < invoice.amount_refunded:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "Money has already been refunded on this bill; the payment can't be reversed.",
        )
    payment.status = Payment.Status.REVERSED
    payment.reversed_at = now
    payment.reversed_by_id = _user_id(request)
    payment.reverse_approved_by_id = approver_user_id
    payment.reverse_reason = reason.strip()
    payment.save()
    invoice.amount_paid -= payment.amount
    apply_amounts(invoice)
    invoice.save(update_fields=[*AMOUNT_FIELDS, "updated_at"])
    reopen_if_closed(invoice.order, actor_user_id=_user_id(request), reason="payment reversed")
    record_event(
        actions.PAYMENT_REVERSED,
        request=request,
        approver_user_id=approver_user_id,
        outlet_id=invoice.outlet_id,
        target_type="invoice",
        target_id=invoice.public_id,
        data={
            "invoice_no": invoice.invoice_no,
            "method": payment.method,
            "amount": str(payment.amount),
            "reason": payment.reverse_reason,
        },
    )
    return payment
