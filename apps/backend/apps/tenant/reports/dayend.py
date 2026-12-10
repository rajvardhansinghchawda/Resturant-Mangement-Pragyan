"""Day-end: the Z-report and closing a business date (build plan §11, report R9).

A day can be closed when every cash drawer opened on it is closed and no order of that
date is still open, unless a manager carries an order over with a reason (O12, O24).
Closing keeps a copy of the figures. Nothing is locked afterwards: a void or a credit
note on that date still happens, and the report then says "revised after close" and shows
both numbers (RP2).

Payments taken on this date in a drawer opened on an earlier one are listed separately
(C5): they count in today's collections but in that day's cash count.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Sum
from django.http import HttpRequest
from django.utils import timezone

from apps.shared.identity.selectors import users_by_id
from apps.tenant.access.context import get_access
from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from apps.tenant.billing.cash import session_totals
from apps.tenant.billing.models import CashierSession, Invoice, InvoiceStatus, PaymentMethod
from apps.tenant.orders.models import KitchenTicket, OrderItem
from apps.tenant.outlets.models import Outlet
from apps.tenant.reports import figures
from apps.tenant.reports.dashboard import open_orders
from apps.tenant.reports.models import DayClose
from common.business_date import outlet_business_date
from common.errors import ApiError, ErrorCode
from common.money import ZERO, money_str, round_money
from common.validation import field_error


def _name(users: dict[int, dict[str, Any]], user_id: int | None) -> str:
    row = users.get(user_id) if user_id is not None else None
    return (row["full_name"] or row["email"]) if row else ""


def _sessions(outlet: Outlet, day: date) -> list[dict[str, Any]]:
    found = list(
        CashierSession.objects.filter(outlet=outlet, business_date=day).order_by("opened_at")
    )
    users = users_by_id(s.user_id for s in found)
    rows = []
    for session in found:
        closed = session.status == CashierSession.Status.CLOSED
        expected = session.expected_cash if closed else session_totals(session).expected_cash
        rows.append(
            {
                "session": str(session.public_id),
                "cashier": _name(users, session.user_id),
                "status": session.status,
                "opening_cash": money_str(session.opening_cash),
                "expected_cash": money_str(expected),
                "counted_cash": (
                    money_str(session.counted_cash) if session.counted_cash is not None else None
                ),
                "variance": money_str(session.variance) if session.variance is not None else None,
                "notes": session.notes,
            }
        )
    return rows


def _kitchen(outlet: Outlet, day: date) -> dict[str, Any]:
    tickets = KitchenTicket.objects.filter(
        outlet=outlet, order__business_date=day, kind=KitchenTicket.Kind.NEW
    )
    took = ExpressionWrapper(F("ready_at") - F("created_at"), output_field=DurationField())
    found = tickets.aggregate(count=Count("id"))
    average = tickets.filter(ready_at__isnull=False).aggregate(average=Avg(took))["average"]
    return {
        "tickets": found["count"],
        "average_prep_minutes": (
            f"{average.total_seconds() / 60:.1f}" if average is not None else None
        ),
    }


def summary(outlet: Outlet, day: date) -> dict[str, Any]:
    """Everything on the Z-report, as plain strings and numbers (it is stored as JSON)."""
    sales = figures.sales(outlet, day, day)
    bills = figures.live_invoices(outlet, day, day)
    numbers = list(bills.order_by("series_id", "number").values_list("invoice_no", flat=True))
    discounted = bills.filter(is_complimentary=False, discount_total__gt=0)
    comps = bills.filter(is_complimentary=True)
    voided = Invoice.objects.filter(
        outlet=outlet, business_date=day, status=InvoiceStatus.VOIDED
    ).aggregate(count=Count("id"), amount=figures.total("grand_total"))
    cancelled = OrderItem.objects.filter(
        order__outlet=outlet,
        order__business_date=day,
        status=OrderItem.Status.CANCELLED,
        kot__isnull=False,
    ).aggregate(count=Count("id"), amount=figures.total(F("quantity") * F("unit_price")))
    refunds = figures.refunds(outlet, day, day)
    other_sessions = (
        figures.completed_payments(outlet, day, day)
        .exclude(session__business_date=day)
        .values("session__business_date", "method")
        .annotate(amount_sum=Sum("amount"))
        .order_by("session__business_date", "method")
    )
    sessions = _sessions(outlet, day)
    variance = sum(
        (round_money(s["variance"]) for s in sessions if s["variance"] is not None), ZERO
    )
    payments = figures.payments_by_method(outlet, day, day)
    money_keys = (
        "gross",
        "discounts",
        "complimentary",
        "net",
        "tax",
        "service_charge",
        "round_off",
        "total_billed",
        "outstanding",
        "aov",
    )
    return {
        "sales": {
            **{k: money_str(sales[k]) for k in money_keys},
            "invoices": sales["invoices"],
            "paid_invoices": sales["paid_invoices"],
            "outstanding_count": sales["outstanding_count"],
        },
        "first_invoice_no": numbers[0] if numbers else None,
        "last_invoice_no": numbers[-1] if numbers else None,
        "tax": [
            {
                "component": r["component"],
                "rate": str(r["rate"].normalize()),
                "taxable": money_str(r["taxable"]),
                "amount": money_str(r["amount"]),
            }
            for r in figures.tax_rows(outlet, day, day)
        ],
        "discounted_bills": discounted.count(),
        "complimentary_bills": comps.count(),
        "voids": {"count": voided["count"], "total": money_str(voided["amount"])},
        "cancelled_after_kot": {
            "count": cancelled["count"],
            "total": money_str(round_money(cancelled["amount"])),
        },
        "refunds": {"count": refunds["count"], "total": money_str(refunds["total"])},
        "payments": [
            {
                "method": p["method"],
                "received": money_str(p["received"]),
                "refunded": money_str(p["refunded"]),
                "net": money_str(p["net"]),
            }
            for p in payments
        ],
        "collections": money_str(sum((p["received"] for p in payments), ZERO)),
        "from_other_sessions": [
            {
                "session_date": r["session__business_date"].isoformat(),
                "method": r["method"],
                "amount": money_str(r["amount_sum"]),
            }
            for r in other_sessions
        ],
        "cash_sessions": sessions,
        "cash_variance": money_str(variance),
        "top_items": [
            {
                "name": i["name"],
                "quantity": f"{i['quantity']:.3f}",
                "net": money_str(i["net"]),
            }
            for i in figures.top_items(outlet, day, day)
        ],
        "kitchen": _kitchen(outlet, day),
    }


def changes_since(closed: dict[str, Any], now: dict[str, Any]) -> list[dict[str, str]]:
    """The money figures that differ from what was closed. Names (a renamed dish) and
    amounts still owed (paid later, which is normal) are not changes to the day."""

    def figures_of(s: dict[str, Any]) -> dict[str, str]:
        found = {
            "Bills": str(s["sales"]["invoices"]),
            "Gross sales": s["sales"]["gross"],
            "Net sales": s["sales"]["net"],
            "Tax": s["sales"]["tax"],
            "Total billed": s["sales"]["total_billed"],
            "Voided bills": s["voids"]["total"],
            "Refunds": s["refunds"]["total"],
            "Collections": s["collections"],
        }
        for method in PaymentMethod.values:
            row = next((p for p in s["payments"] if p["method"] == method), None)
            found[f"{PaymentMethod(method).label} (net)"] = row["net"] if row else "0.00"
        return found

    before, after = figures_of(closed), figures_of(now)
    return [
        {"label": label, "at_close": value, "now": after[label]}
        for label, value in before.items()
        if value != after[label]
    ]


def blockers(outlet: Outlet, day: date) -> dict[str, Any]:
    sessions = list(
        CashierSession.objects.filter(
            outlet=outlet, business_date=day, status=CashierSession.Status.OPEN
        ).order_by("opened_at")
    )
    users = users_by_id(s.user_id for s in sessions)
    orders = open_orders(outlet).filter(business_date=day).select_related("table")
    return {
        "open_sessions": [
            {"session": str(s.public_id), "cashier": _name(users, s.user_id)} for s in sessions
        ],
        "open_orders": [
            {
                "order": str(o.public_id),
                "order_no": o.order_no,
                "status": o.status,
                "order_type": o.order_type,
                "table": o.table.code if o.table else "",
                "on_hold": o.is_on_hold,
            }
            for o in orders.order_by("order_no", "id")
        ],
    }


def day_end(outlet: Outlet, day: date) -> dict[str, Any]:
    closed = DayClose.objects.filter(outlet=outlet, business_date=day).first()
    current = summary(outlet, day)
    out: dict[str, Any] = {
        "business_date": day,
        "outlet_name": outlet.name,
        "status": "CLOSED" if closed else "OPEN",
        "summary": current,
        "blockers": None,
        "close": None,
        "changes": [],
    }
    if closed is None:
        out["blockers"] = blockers(outlet, day)
        return out
    users = users_by_id([closed.closed_by_id])
    out["close"] = {
        "public_id": closed.public_id,
        "closed_at": closed.closed_at,
        "closed_by": _name(users, closed.closed_by_id),
        "note": closed.note,
        "carried_orders": closed.carried_orders,
        "printed_count": closed.printed_count,
    }
    out["changes"] = changes_since(closed.summary, current)
    return out


@transaction.atomic
def close_day(
    request: HttpRequest, outlet: Outlet, day: date, *, carry_over: dict[str, str], note: str
) -> DayClose:
    """Close ``day``. ``carry_over``: open order id -> why it stays open."""
    if day > outlet_business_date(outlet):
        raise field_error("business_date", "That day hasn't started yet.")
    Outlet.objects.select_for_update().get(pk=outlet.pk)  # one close at a time
    if DayClose.objects.filter(outlet=outlet, business_date=day).exists():
        raise ApiError(ErrorCode.INVALID_TRANSITION, f"{day:%d %b %Y} is already closed.")
    waiting = blockers(outlet, day)
    if waiting["open_sessions"]:
        names = ", ".join(s["cashier"] for s in waiting["open_sessions"])
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            f"Close the cash drawer first ({names}).",
            details={"open_sessions": waiting["open_sessions"]},
        )
    open_ids = {o["order"] for o in waiting["open_orders"]}
    unknown = set(carry_over) - open_ids
    if unknown:
        raise field_error("carry_over", "One of these orders isn't open on this day.")
    left = [o for o in waiting["open_orders"] if not carry_over.get(o["order"], "").strip()]
    if left:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            f"{len(left)} order(s) are still open. Settle or cancel them, or say why "
            "each one is carried over.",
            details={"open_orders": left},
        )
    carried = [
        {
            "order": o["order"],
            "order_no": o["order_no"],
            "reason": carry_over[o["order"]].strip(),
        }
        for o in waiting["open_orders"]
    ]
    access = get_access(request)
    try:
        with transaction.atomic():
            closed = DayClose.objects.create(
                outlet=outlet,
                business_date=day,
                closed_at=timezone.now(),
                closed_by_id=access.user_id if access else None,
                note=note.strip(),
                carried_orders=carried,
                summary=summary(outlet, day),
            )
    except IntegrityError:  # pragma: no cover - the outlet lock prevents it
        raise ApiError(ErrorCode.INVALID_TRANSITION, "This day is already closed.") from None
    record_event(
        actions.DAY_CLOSED,
        request=request,
        outlet_id=outlet.pk,
        target_type="day_close",
        target_id=closed.public_id,
        data={
            "business_date": day.isoformat(),
            "total_billed": closed.summary["sales"]["total_billed"],
            "carried_orders": carried,
            "note": closed.note,
        },
    )
    return closed


@transaction.atomic
def record_print(request: HttpRequest, outlet: Outlet, day: date) -> bool:
    """Count a print of a closed day. Returns True if it is a reprint."""
    closed = DayClose.objects.select_for_update().filter(outlet=outlet, business_date=day).first()
    if closed is None:
        raise ApiError(ErrorCode.INVALID_TRANSITION, "Close the day before printing it.")
    duplicate = closed.printed_count > 0
    closed.printed_count += 1
    closed.save(update_fields=["printed_count"])
    record_event(
        actions.DAY_REPORT_PRINTED,
        request=request,
        outlet_id=outlet.pk,
        target_type="day_close",
        target_id=closed.public_id,
        data={"business_date": day.isoformat(), "print_no": closed.printed_count},
    )
    return duplicate
