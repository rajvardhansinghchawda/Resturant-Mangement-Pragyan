"""The Phase 1 reports (build plan §13.2). Every report is a table with the same shape,
so one screen and one CSV export serve them all.

A report returns columns, rows (already formatted as the API sends them: money as
"280.00", quantities as "1.500"), column totals, headline figures and notes. Each column
says whether its numbers are ACTUAL (read from transactions) or CALCULATED (worked out
from them, e.g. stock value) (§13.3).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Max, Q, Sum

from apps.shared.identity.models import User
from apps.shared.identity.selectors import users_by_id
from apps.tenant.billing.cash import session_totals
from apps.tenant.billing.models import (
    CashierSession,
    CreditNoteLine,
    Invoice,
    InvoiceStatus,
    PaymentMethod,
)
from apps.tenant.inventory.models import MovementType, StockMovement, WastageReason
from apps.tenant.inventory.selectors import recipe_coverage, stock_rows
from apps.tenant.menu.models import MenuCategory
from apps.tenant.orders.models import KitchenTicket, OrderItem, OrderSource, OrderType
from apps.tenant.outlets.models import Outlet
from apps.tenant.reports import figures
from common.business_date import outlet_business_date
from common.money import ZERO, money_str, round_money
from common.validation import field_error

ACTUAL = "ACTUAL"
CALCULATED = "CALCULATED"
# Food cost % is only shown when this share of what was sold has a recipe (R14).
FOOD_COST_MIN_COVERAGE = Decimal("80")


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    kind: str = "text"  # text | money | qty | int | date | datetime
    basis: str = ACTUAL


@dataclass
class Report:
    columns: list[Column]
    rows: Sequence[dict[str, Any]]  # or anything with len() and slicing
    totals: dict[str, str] | None = None
    summary: list[dict[str, str]] = field(default_factory=list)  # label, value, basis
    notes: list[str] = field(default_factory=list)


@dataclass
class Params:
    outlet: Outlet
    start: date
    end: date
    filters: dict[str, str]
    own_user_id: int | None = None  # set when the person may only see their own drawer


class QueryRows(Sequence):
    """Rows read from the database only for the slice that is asked for."""

    def __init__(self, queryset: Any, to_rows: Callable[[list[Any]], list[dict[str, Any]]]):
        self.queryset = queryset
        self.to_rows = to_rows

    def __len__(self) -> int:
        return int(self.queryset.count())

    def __getitem__(self, index: Any) -> Any:
        if isinstance(index, slice):
            return self.to_rows(list(self.queryset[index]))
        return self.to_rows([self.queryset[index]])[0]


# --- Formatting -----------------------------------------------------------------------------


def qty(value: Any) -> str:
    return f"{Decimal(value):.3f}"


def _sum_money(rows: list[dict[str, Any]], key: str) -> str:
    return money_str(sum((Decimal(r[key]) for r in rows), ZERO))


def money_totals(rows: list[dict[str, Any]], columns: list[Column]) -> dict[str, str]:
    totals: dict[str, str] = {}
    for column in columns:
        if column.kind == "money":
            totals[column.key] = _sum_money(rows, column.key)
        elif column.kind == "int":
            totals[column.key] = str(sum(int(r[column.key]) for r in rows))
    return totals


def _name(users: dict[int, dict[str, Any]], user_id: int | None) -> str:
    row = users.get(user_id) if user_id is not None else None
    return (row["full_name"] or row["email"]) if row else ""


def _user_filter(params: Params, name: str) -> int | None:
    """The user id for a ``?user=<public_id>`` style filter (-1 = nobody)."""
    wanted = params.filters.get(name)
    if not wanted:
        return None
    try:
        public_id = UUID(wanted)
    except ValueError:
        raise field_error(name, "Not a valid id.") from None
    found = User.objects.filter(public_id=public_id).values_list("id", flat=True).first()
    return found if found is not None else -1


def _uuid_filter(params: Params, name: str) -> UUID | None:
    wanted = params.filters.get(name)
    if not wanted:
        return None
    try:
        return UUID(wanted)
    except ValueError:
        raise field_error(name, "Not a valid id.") from None


def _choice_filter(params: Params, name: str, allowed: Sequence[str]) -> str:
    wanted = params.filters.get(name, "").upper()
    if wanted and wanted not in allowed:
        raise field_error(name, f"Choose one of: {', '.join(allowed)}.")
    return wanted


# --- R2 daily sales --------------------------------------------------------------------------


def daily_sales(p: Params) -> Report:
    columns = [
        Column("date", "Business date", "date"),
        Column("invoices", "Bills", "int"),
        Column("gross", "Gross sales", "money"),
        Column("discounts", "Discounts", "money"),
        Column("complimentary", "Complimentary", "money"),
        Column("net", "Net sales", "money"),
        Column("tax", "Tax", "money"),
        Column("service_charge", "Service charge", "money"),
        Column("round_off", "Round-off", "money"),
        Column("total_billed", "Total billed", "money"),
        Column("collections", "Collections", "money"),
        Column("refunds", "Refunds", "money"),
        Column("outstanding", "Outstanding", "money"),
    ]
    lines: dict[date, dict[str, Any]] = {
        r["invoice__business_date"]: dict(r)
        for r in figures.live_lines(p.outlet, p.start, p.end)
        .values("invoice__business_date")
        .annotate(**figures.line_sums())
    }
    bills: dict[date, dict[str, Any]] = {
        r["business_date"]: dict(r)
        for r in figures.live_invoices(p.outlet, p.start, p.end)
        .values("business_date")
        .annotate(**figures.invoice_sums())
        .order_by("business_date")
    }
    collected = {
        r["business_date"]: r["amount_sum"]
        for r in figures.completed_payments(p.outlet, p.start, p.end)
        .values("business_date")
        .annotate(amount_sum=figures.total("amount"))
        .order_by("business_date")
    }
    refunded = {
        r["business_date"]: r["amount_sum"]
        for r in figures.credit_notes(p.outlet, p.start, p.end)
        .values("business_date")
        .annotate(amount_sum=figures.total("total"))
        .order_by("business_date")
    }
    rows = []
    for day in sorted(set(bills) | set(collected) | set(refunded)):
        line = lines.get(day, {})
        bill = bills.get(day, {})
        net = round_money(line.get("net", ZERO))
        discounts = round_money(line.get("discounts", ZERO))
        complimentary = round_money(line.get("complimentary", ZERO))
        rows.append(
            {
                "date": day.isoformat(),
                "invoices": bill.get("invoices", 0),
                "gross": money_str(net + discounts + complimentary),
                "discounts": money_str(discounts),
                "complimentary": money_str(complimentary),
                "net": money_str(net),
                "tax": money_str(bill.get("tax", ZERO)),
                "service_charge": money_str(bill.get("service_charge_total", ZERO)),
                "round_off": money_str(bill.get("round_off_total", ZERO)),
                "total_billed": money_str(bill.get("total_billed", ZERO)),
                "collections": money_str(collected.get(day, ZERO)),
                "refunds": money_str(refunded.get(day, ZERO)),
                "outstanding": money_str(bill.get("outstanding", ZERO)),
            }
        )
    return Report(
        columns,
        rows,
        money_totals(rows, columns),
        notes=[
            "Voided bills are left out. Refunds count on the day of the credit note.",
            "Total billed = net sales + tax + service charge + round-off.",
        ],
    )


# --- R3 items, R4 categories -----------------------------------------------------------------

SALES_COLUMNS = [
    Column("quantity", "Quantity", "qty"),
    Column("gross", "Gross sales", "money"),
    Column("discounts", "Discounts", "money"),
    Column("net", "Net sales", "money"),
]
SALES_NOTE = "Discounts include complimentary bills. Service charge and tax are not included."


def _sales_row(found: dict[str, Any]) -> dict[str, Any]:
    net = round_money(found["net"])
    discounts = round_money(found["discounts"]) + round_money(found["complimentary"])
    return {
        "quantity": qty(found["quantity_sum"]),
        "gross": money_str(net + discounts),
        "discounts": money_str(discounts),
        "net": money_str(net),
    }


def _sales_totals(rows: list[dict[str, Any]]) -> dict[str, str]:
    return {
        "quantity": qty(sum((Decimal(r["quantity"]) for r in rows), Decimal("0"))),
        "gross": _sum_money(rows, "gross"),
        "discounts": _sum_money(rows, "discounts"),
        "net": _sum_money(rows, "net"),
    }


def item_sales(p: Params) -> Report:
    columns = [
        Column("item", "Item"),
        Column("variant", "Variant"),
        Column("category", "Category"),
        *SALES_COLUMNS,
    ]
    lines = figures.live_lines(p.outlet, p.start, p.end)
    category = _uuid_filter(p, "category")
    if category:
        lines = lines.filter(order_item__menu_item__category__public_id=category)
    found = (
        lines.values(
            "order_item__menu_item_id",
            "order_item__menu_item__name",
            "order_item__menu_item__category__name",
            "variant_name",
        )
        .annotate(quantity_sum=Sum("quantity"), **figures.line_sums())
        .order_by("order_item__menu_item__name", "variant_name")
    )
    rows = [
        {
            "item": r["order_item__menu_item__name"],  # the current name (RP5)
            "variant": r["variant_name"],
            "category": r["order_item__menu_item__category__name"],
            **_sales_row(dict(r)),
        }
        for r in found
    ]
    rows.sort(key=lambda r: (-Decimal(r["net"]), r["item"], r["variant"]))
    return Report(columns, rows, _sales_totals(rows), notes=[SALES_NOTE])


def category_sales(p: Params) -> Report:
    columns = [Column("category", "Category"), *SALES_COLUMNS]
    found = (
        figures.live_lines(p.outlet, p.start, p.end)
        .values("order_item__menu_item__category_id")
        .annotate(quantity_sum=Sum("quantity"), **figures.line_sums())
        .order_by("order_item__menu_item__category_id")
    )
    grouped = list(found)
    names = dict(
        MenuCategory.objects.filter(
            pk__in=[r["order_item__menu_item__category_id"] for r in grouped]
        ).values_list("pk", "name")
    )
    rows = [
        {
            "category": names.get(r["order_item__menu_item__category_id"], ""),
            **_sales_row(dict(r)),
        }
        for r in grouped
    ]
    rows.sort(key=lambda r: (-Decimal(r["net"]), r["category"]))
    return Report(columns, rows, _sales_totals(rows), notes=[SALES_NOTE])


# --- R5 order types ---------------------------------------------------------------------------


def order_types(p: Params) -> Report:
    columns = [
        Column("order_type", "Order type"),
        Column("source", "Source"),
        Column("invoices", "Bills", "int"),
        Column("net", "Net sales", "money"),
        Column("tax", "Tax", "money"),
        Column("total_billed", "Total billed", "money"),
    ]
    found = (
        figures.live_invoices(p.outlet, p.start, p.end)
        .values("order_type", "order__order_source")
        .annotate(
            invoices=Count("id"),
            net=figures.total("taxable_total"),
            tax=figures.total("tax_total"),
            total_billed=figures.total("grand_total"),
        )
        .order_by("order_type", "order__order_source")
    )
    rows = [
        {
            "order_type": OrderType(r["order_type"]).label,
            "source": OrderSource(r["order__order_source"]).label,
            "invoices": r["invoices"],
            "net": money_str(r["net"]),
            "tax": money_str(r["tax"]),
            "total_billed": money_str(r["total_billed"]),
        }
        for r in found
    ]
    return Report(columns, rows, money_totals(rows, columns))


# --- R6 discounts, comps, voids, cancels after KOT, refunds ----------------------------------

EXCEPTION_KINDS = ("DISCOUNT", "COMPLIMENTARY", "ZERO_BILL", "VOID", "CANCELLED", "REFUND")
EXCEPTION_LABELS = {
    "DISCOUNT": "Discount",
    "COMPLIMENTARY": "Complimentary",
    "ZERO_BILL": "Bill rounded to zero",
    "VOID": "Voided bill",
    "CANCELLED": "Cancelled after KOT",
    "REFUND": "Refund",
}


def exceptions(p: Params) -> Report:
    """Everything that took money off a sale: who did it, who approved it, and why."""
    columns = [
        Column("date", "Business date", "date"),
        Column("kind", "What"),
        Column("reference", "Bill / order"),
        Column("details", "Details"),
        Column("amount", "Amount", "money"),
        Column("by", "Done by"),
        Column("approved_by", "Approved by"),
        Column("reason", "Reason"),
    ]
    found: list[dict[str, Any]] = []

    def add(
        when: datetime,
        day: date,
        kind: str,
        reference: str,
        details: str,
        amount: Decimal,
        by: int | None,
        approved_by: int | None,
        reason: str,
    ) -> None:
        found.append(
            {
                "when": when,
                "date": day.isoformat(),
                "kind_code": kind,
                "reference": reference,
                "details": details,
                "amount": round_money(amount),
                "by_id": by,
                "approved_id": approved_by,
                "reason": reason,
            }
        )

    bills = Invoice.objects.filter(outlet=p.outlet, business_date__range=(p.start, p.end))
    live = bills.exclude(status=InvoiceStatus.VOIDED)
    for bill in live.filter(Q(discount_total__gt=0) | Q(grand_total=0)):
        if bill.is_complimentary:
            add(
                bill.issued_at,
                bill.business_date,
                "COMPLIMENTARY",
                bill.invoice_no,
                "",
                bill.discount_total,
                bill.issued_by_id,
                bill.comp_approved_by_id,
                bill.comp_reason,
            )
        elif bill.discount_total > 0:
            add(
                bill.issued_at,
                bill.business_date,
                "DISCOUNT",
                bill.invoice_no,
                f"on a bill of {money_str(bill.subtotal)}",
                bill.discount_total,
                bill.issued_by_id,
                bill.discount_approved_by_id,
                bill.discount_reason,
            )
        else:  # B11: not complimentary, yet nothing to pay
            add(
                bill.issued_at,
                bill.business_date,
                "ZERO_BILL",
                bill.invoice_no,
                f"total before rounding {money_str(bill.total_before_round)}",
                bill.total_before_round,
                bill.issued_by_id,
                None,
                "",
            )
    for bill in bills.filter(status=InvoiceStatus.VOIDED):
        add(
            bill.voided_at or bill.issued_at,
            bill.business_date,
            "VOID",
            bill.invoice_no,
            "",
            bill.grand_total,
            bill.voided_by_id,
            bill.void_approved_by_id,
            bill.void_reason,
        )
    cancelled = OrderItem.objects.filter(
        order__outlet=p.outlet,
        order__business_date__range=(p.start, p.end),
        status=OrderItem.Status.CANCELLED,
        kot__isnull=False,
    ).select_related("order")
    for item in cancelled:
        made = "food made" if item.food_made else "food not made"
        add(
            item.cancelled_at or item.created_at,
            item.order.business_date,
            "CANCELLED",
            f"Order {item.order.order_no}",
            f"{item.quantity.normalize():f} x {item.name_snapshot} ({made})",
            item.quantity * item.unit_price,
            item.cancelled_by_id,
            item.approved_by_id,
            item.cancel_reason,
        )
    for note in figures.credit_notes(p.outlet, p.start, p.end).select_related("invoice"):
        add(
            note.issued_at,
            note.business_date,
            "REFUND",
            note.credit_note_no,
            f"against {note.invoice.invoice_no}",
            note.total,
            note.issued_by_id,
            note.approved_by_id,
            note.reason,
        )

    kind = _choice_filter(p, "kind", EXCEPTION_KINDS)
    if kind:
        found = [f for f in found if f["kind_code"] == kind]
    user = _user_filter(p, "user")
    if user is not None:
        found = [f for f in found if user in (f["by_id"], f["approved_id"])]
    found.sort(key=lambda f: f["when"])
    users = users_by_id([f["by_id"] for f in found] + [f["approved_id"] for f in found])
    rows = [
        {
            "date": f["date"],
            "kind": EXCEPTION_LABELS[f["kind_code"]],
            "reference": f["reference"],
            "details": f["details"],
            "amount": money_str(f["amount"]),
            "by": _name(users, f["by_id"]),
            "approved_by": _name(users, f["approved_id"]),
            "reason": f["reason"],
        }
        for f in found
    ]
    summary = []
    for code in EXCEPTION_KINDS:
        matching = [f["amount"] for f in found if f["kind_code"] == code]
        if matching:
            summary.append(
                {
                    "label": f"{EXCEPTION_LABELS[code]} ({len(matching)})",
                    "value": money_str(sum(matching, ZERO)),
                    "basis": ACTUAL,
                }
            )
    return Report(
        columns,
        rows,
        summary=summary,
        notes=[
            "Cancelled items are shown at menu price, before tax.",
            "Discount amounts are as given on the bill (including tax if prices include it).",
        ],
    )


# --- R7 tax ------------------------------------------------------------------------------------


def tax_summary(p: Params) -> Report:
    columns = [
        Column("fy", "Financial year"),
        Column("source", "From"),
        Column("component", "Tax"),
        Column("rate", "Rate %"),
        Column("taxable", "Taxable value", "money"),
        Column("amount", "Tax amount", "money"),
    ]
    rows: list[dict[str, Any]] = []
    on_bills = (
        figures.live_invoices(p.outlet, p.start, p.end)
        .values("fy", "taxes__component", "taxes__rate")
        .annotate(
            taxable_sum=figures.total("taxes__taxable"),
            amount_sum=figures.total("taxes__amount"),
        )
        .order_by("fy", "taxes__component", "taxes__rate")
    )
    for r in on_bills:
        if r["taxes__component"] is None:  # a bill with no tax at all
            continue
        rows.append(
            {
                "fy": r["fy"],
                "source": "Bills",
                "component": r["taxes__component"],
                "rate": f"{r['taxes__rate'].normalize():f}",
                "taxable": money_str(r["taxable_sum"]),
                "amount": money_str(r["amount_sum"]),
            }
        )
    # Credit notes take tax back; shown as their own negative rows.
    credited: dict[tuple[str, str, str], list[Decimal]] = {}
    credit_lines = CreditNoteLine.objects.filter(
        credit_note__outlet=p.outlet, credit_note__business_date__range=(p.start, p.end)
    ).select_related("credit_note", "invoice_line")
    for line in credit_lines:
        for component in ("CGST", "SGST", "IGST", "CESS"):
            amount = getattr(line, component.lower())
            if not amount:
                continue
            rate = ""
            if line.invoice_line is not None:
                rate = f"{getattr(line.invoice_line, component.lower() + '_rate').normalize():f}"
            key = (line.credit_note.fy, component, rate)
            bucket = credited.setdefault(key, [ZERO, ZERO])
            bucket[0] += line.taxable
            bucket[1] += amount
    for (fy, component, rate), (taxable, amount) in sorted(credited.items()):
        rows.append(
            {
                "fy": fy,
                "source": "Credit notes",
                "component": component,
                "rate": rate,
                "taxable": money_str(-taxable),
                "amount": money_str(-amount),
            }
        )
    return Report(
        columns,
        rows,
        {"amount": _sum_money(rows, "amount")},
        notes=[
            "The total is the tax on bills less the tax given back on credit notes.",
            "A blank rate on a credit note is tax on the service charge.",
        ],
    )


# --- R8 payments --------------------------------------------------------------------------------


def payments(p: Params) -> Report:
    columns = [
        Column("date", "Business date", "date"),
        Column("method", "Method"),
        Column("cashier", "Cashier"),
        Column("count", "Payments", "int"),
        Column("received", "Received", "money"),
        Column("refunded", "Refunded", "money"),
        Column("net", "Net", "money"),
    ]
    received = figures.completed_payments(p.outlet, p.start, p.end)
    refunded = figures.credit_notes(p.outlet, p.start, p.end).filter(refund_paid__gt=0)
    method = _choice_filter(p, "method", PaymentMethod.values)
    if method:
        received = received.filter(method=method)
        refunded = refunded.filter(refund_method=method)
    cashier = _user_filter(p, "cashier")
    if cashier is not None:
        received = received.filter(received_by_id=cashier)
        refunded = refunded.filter(issued_by_id=cashier)
    buckets: dict[tuple[date, str, int | None], dict[str, Any]] = {}

    def bucket(key: tuple[date, str, int | None]) -> dict[str, Any]:
        return buckets.setdefault(key, {"count": 0, "received": ZERO, "refunded": ZERO})

    for r in (
        received.values("business_date", "method", "received_by_id")
        .annotate(count=Count("id"), amount_sum=figures.total("amount"))
        .order_by("business_date", "method", "received_by_id")
    ):
        found = bucket((r["business_date"], r["method"], r["received_by_id"]))
        found["count"] = r["count"]
        found["received"] = r["amount_sum"]
    for back in (
        refunded.values("business_date", "refund_method", "issued_by_id")
        .annotate(amount_sum=figures.total("refund_paid"))
        .order_by("business_date", "refund_method", "issued_by_id")
    ):
        found = bucket((back["business_date"], back["refund_method"], back["issued_by_id"]))
        found["refunded"] = back["amount_sum"]
    users = users_by_id([key[2] for key in buckets])
    rows = [
        {
            "date": day.isoformat(),
            "method": PaymentMethod(how).label,
            "cashier": _name(users, user_id),
            "count": b["count"],
            "received": money_str(b["received"]),
            "refunded": money_str(b["refunded"]),
            "net": money_str(b["received"] - b["refunded"]),
        }
        for (day, how, user_id), b in sorted(
            buckets.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2] or 0)
        )
    ]
    return Report(
        columns,
        rows,
        money_totals(rows, columns),
        notes=["Reversed payments are left out. Refunded is money paid back on credit notes."],
    )


# --- R10 cash drawers ---------------------------------------------------------------------------


def cash_sessions(p: Params) -> Report:
    columns = [
        Column("date", "Business date", "date"),
        Column("cashier", "Cashier"),
        Column("status", "Status"),
        Column("opened_at", "Opened", "datetime"),
        Column("closed_at", "Closed", "datetime"),
        Column("opening_cash", "Opening cash", "money"),
        Column("expected_cash", "Expected cash", "money", CALCULATED),
        Column("counted_cash", "Counted cash", "money"),
        Column("variance", "Difference", "money", CALCULATED),
        Column("notes", "Notes"),
    ]
    found = CashierSession.objects.filter(
        outlet=p.outlet, business_date__range=(p.start, p.end)
    ).order_by("business_date", "opened_at")
    if p.own_user_id is not None:
        found = found.filter(user_id=p.own_user_id)
    sessions = list(found)
    users = users_by_id(s.user_id for s in sessions)
    rows = []
    for s in sessions:
        closed = s.status == CashierSession.Status.CLOSED
        expected = s.expected_cash if closed else session_totals(s).expected_cash
        rows.append(
            {
                "date": s.business_date.isoformat(),
                "cashier": _name(users, s.user_id),
                "status": s.get_status_display(),
                "opened_at": s.opened_at.isoformat(),
                "closed_at": s.closed_at.isoformat() if s.closed_at else "",
                "opening_cash": money_str(s.opening_cash),
                "expected_cash": money_str(expected),
                "counted_cash": money_str(s.counted_cash) if s.counted_cash is not None else "",
                "variance": money_str(s.variance) if s.variance is not None else "",
                "notes": s.notes,
            }
        )
    short = sum((Decimal(r["variance"]) for r in rows if r["variance"]), ZERO)
    return Report(
        columns,
        rows,
        summary=[{"label": "Total difference", "value": money_str(short), "basis": CALCULATED}],
        notes=["Expected = opening + cash sales - cash refunds + pay-ins - pay-outs."],
    )


# --- R11 stock on hand --------------------------------------------------------------------------


def stock_on_hand(p: Params) -> Report:
    columns = [
        Column("ingredient", "Ingredient"),
        Column("category", "Category"),
        Column("on_hand", "On hand", "qty"),
        Column("unit", "Unit"),
        Column("average_cost", "Average cost per unit"),
        Column("value", "Stock value", "money", CALCULATED),
        Column("status", "Status"),
    ]
    found = stock_rows(p.outlet).order_by("name", "id")
    category = p.filters.get("category")
    if category:
        found = found.filter(category__iexact=category)
    rows = []
    missing = 0
    for i in found:
        on_hand, cost = Decimal(i.on_hand), Decimal(i.avg_cost)  # type: ignore[attr-defined]
        value = round_money(on_hand * cost) if on_hand > 0 else ZERO
        missing += int(on_hand > 0 and cost == 0)
        rows.append(
            {
                "ingredient": i.name,
                "category": i.category,
                "on_hand": qty(on_hand),
                "unit": i.base_uom.code,
                "average_cost": f"{cost:.6f}",
                "value": money_str(value),
                "status": i.stock_status.title(),  # type: ignore[attr-defined]
            }
        )
    notes = ["Stock as it is now. Value = quantity on hand x weighted average cost."]
    if missing:
        notes.append(f"Cost missing for {missing} ingredient(s): the value is too low.")
    return Report(columns, rows, {"value": _sum_money(rows, "value")}, notes=notes)


# --- R12 stock movements, R13 wastage ------------------------------------------------------------


def stock_movements(p: Params) -> Report:
    columns = [
        Column("date", "Business date", "date"),
        Column("when", "Recorded", "datetime"),
        Column("ingredient", "Ingredient"),
        Column("type", "What"),
        Column("quantity", "Change", "qty"),
        Column("unit", "Unit"),
        Column("balance_after", "Balance after", "qty"),
        Column("value", "Value", "money", CALCULATED),
        Column("reason", "Reason"),
        Column("by", "By"),
    ]
    found = (
        StockMovement.objects.filter(outlet=p.outlet, business_date__range=(p.start, p.end))
        .select_related("ingredient__base_uom")
        .order_by("created_at", "id")
    )
    ingredient = _uuid_filter(p, "ingredient")
    if ingredient:
        found = found.filter(ingredient__public_id=ingredient)
    kind = _choice_filter(p, "type", MovementType.values)
    if kind:
        found = found.filter(movement_type=kind)

    def to_rows(movements: list[StockMovement]) -> list[dict[str, Any]]:
        users = users_by_id(m.actor_user_id for m in movements)
        return [
            {
                "date": m.business_date.isoformat(),
                "when": m.created_at.isoformat(),
                "ingredient": m.ingredient.name,
                "type": MovementType(m.movement_type).label,
                "quantity": qty(m.quantity),
                "unit": m.ingredient.base_uom.code,
                "balance_after": qty(m.balance_after),
                "value": money_str(m.value),
                "reason": " - ".join(x for x in (m.reason, m.note) if x),
                "by": _name(users, m.actor_user_id),
            }
            for m in movements
        ]

    totals = found.aggregate(value_sum=figures.total("value"))
    return Report(columns, QueryRows(found, to_rows), {"value": money_str(totals["value_sum"])})


def wastage(p: Params) -> Report:
    columns = [
        Column("ingredient", "Ingredient"),
        Column("reason", "Reason"),
        Column("times", "Times", "int"),
        Column("quantity", "Quantity wasted", "qty"),
        Column("unit", "Unit"),
        Column("value", "Value", "money", CALCULATED),
    ]
    found = StockMovement.objects.filter(
        outlet=p.outlet,
        business_date__range=(p.start, p.end),
        movement_type=MovementType.WASTAGE,
    )
    reason = p.filters.get("reason")
    if reason:
        found = found.filter(reason__iexact=reason)
    grouped = (
        found.values("ingredient__name", "ingredient__base_uom__code", "reason")
        .annotate(times=Count("id"), quantity_sum=Sum("quantity"), value_sum=figures.total("value"))
        .order_by("ingredient__name", "reason")
    )
    labels = dict(WastageReason.choices)
    rows = [
        {
            "ingredient": r["ingredient__name"],
            "reason": labels.get(r["reason"], r["reason"]),
            "times": r["times"],
            "quantity": qty(-r["quantity_sum"]),  # movements out are negative
            "unit": r["ingredient__base_uom__code"],
            "value": money_str(-r["value_sum"]),
        }
        for r in grouped
    ]
    rows.sort(key=lambda r: -Decimal(r["value"]))
    return Report(
        columns,
        rows,
        {"value": _sum_money(rows, "value")},
        notes=["Includes food made for orders that were then cancelled."],
    )


# --- R14 consumption and recipe coverage ---------------------------------------------------------


def consumption(p: Params) -> Report:
    columns = [
        Column("ingredient", "Ingredient"),
        Column("quantity", "Used in sales", "qty"),
        Column("unit", "Unit"),
        Column("cost", "Cost", "money", CALCULATED),
    ]
    grouped = (
        StockMovement.objects.filter(
            outlet=p.outlet,
            business_date__range=(p.start, p.end),
            movement_type__in=[MovementType.SALE_CONSUMPTION, MovementType.CONSUMPTION_REVERSAL],
        )
        .values("ingredient__name", "ingredient__base_uom__code")
        .annotate(quantity_sum=Sum("quantity"), value_sum=figures.total("value"))
        .order_by("ingredient__name")
    )
    rows = [
        {
            "ingredient": r["ingredient__name"],
            "quantity": qty(-r["quantity_sum"]),
            "unit": r["ingredient__base_uom__code"],
            "cost": money_str(-r["value_sum"]),
        }
        for r in grouped
        if r["quantity_sum"] or r["value_sum"]
    ]
    rows.sort(key=lambda r: -Decimal(r["cost"]))
    cost = sum((Decimal(r["cost"]) for r in rows), ZERO)
    coverage = recipe_coverage(p.outlet, p.start, p.end)["sales_coverage_pct"]
    net = figures.sales(p.outlet, p.start, p.end)["net"]
    if coverage >= FOOD_COST_MIN_COVERAGE and net > 0:
        food_cost = f"{round_money(cost * 100 / net)}%"
    else:
        food_cost = "Insufficient data"
    return Report(
        columns,
        rows,
        {"cost": money_str(cost)},
        summary=[
            {"label": "Recipe coverage", "value": f"{coverage}%", "basis": CALCULATED},
            {"label": "Food cost", "value": food_cost, "basis": CALCULATED},
        ],
        notes=[
            "Coverage = quantity sold that has a recipe / quantity sold.",
            f"Food cost % (ingredient cost / net sales) needs at least "
            f"{FOOD_COST_MIN_COVERAGE}% coverage.",
        ],
    )


# --- R15 kitchen timing ---------------------------------------------------------------------------


def kitchen_timing(p: Params) -> Report:
    columns = [
        Column("station", "Station"),
        Column("tickets", "KOTs", "int"),
        Column("ready", "Marked ready", "int"),
        Column("average_minutes", "Average minutes to ready", "qty", CALCULATED),
        Column("longest_minutes", "Longest minutes", "qty", CALCULATED),
    ]
    tickets = KitchenTicket.objects.filter(
        outlet=p.outlet,
        order__business_date__range=(p.start, p.end),
        kind=KitchenTicket.Kind.NEW,
    )
    station = _uuid_filter(p, "station")
    if station:
        tickets = tickets.filter(station__public_id=station)
    took = ExpressionWrapper(F("ready_at") - F("created_at"), output_field=DurationField())
    grouped = (
        tickets.values("station__name")
        .annotate(
            tickets=Count("id"),
            ready=Count("id", filter=Q(ready_at__isnull=False)),
            average=Avg(took),
            longest=Max(took),
        )
        .order_by("station__name")
    )

    def minutes(value: Any) -> str:
        return f"{value.total_seconds() / 60:.1f}" if value is not None else ""

    rows = [
        {
            "station": r["station__name"],
            "tickets": r["tickets"],
            "ready": r["ready"],
            "average_minutes": minutes(r["average"]),
            "longest_minutes": minutes(r["longest"]),
        }
        for r in grouped
    ]
    return Report(
        columns,
        rows,
        notes=["Time from the KOT being sent to the station marking it ready."],
    )


# --- The registry ---------------------------------------------------------------------------------

SALES = "reports.view"
STOCK = "reports.inventory"
DRAWERS = ("reports.view", "reports.own_session")


@dataclass(frozen=True)
class Definition:
    slug: str
    code: str
    title: str
    permission: str | tuple[str, ...]
    build: Callable[[Params], Report]
    uses_dates: bool = True
    filters: tuple[str, ...] = ()


DEFINITIONS = [
    Definition("daily-sales", "R2", "Daily sales", SALES, daily_sales),
    Definition("items", "R3", "Item-wise sales", SALES, item_sales, filters=("category",)),
    Definition("categories", "R4", "Category-wise sales", SALES, category_sales),
    Definition("order-types", "R5", "Order types", SALES, order_types),
    Definition(
        "exceptions",
        "R6",
        "Discounts, voids and refunds",
        SALES,
        exceptions,
        filters=("kind", "user"),
    ),
    Definition("tax", "R7", "Tax summary", SALES, tax_summary),
    Definition("payments", "R8", "Payments", SALES, payments, filters=("method", "cashier")),
    Definition("cash-sessions", "R10", "Cash drawers", DRAWERS, cash_sessions),
    Definition(
        "stock-on-hand",
        "R11",
        "Stock on hand",
        STOCK,
        stock_on_hand,
        uses_dates=False,
        filters=("category",),
    ),
    Definition(
        "stock-movements",
        "R12",
        "Stock movements",
        STOCK,
        stock_movements,
        filters=("ingredient", "type"),
    ),
    Definition("wastage", "R13", "Wastage", STOCK, wastage, filters=("reason",)),
    Definition("consumption", "R14", "Consumption and recipe coverage", STOCK, consumption),
    Definition(
        "kitchen-timing", "R15", "Kitchen timing", SALES, kitchen_timing, filters=("station",)
    ),
]


def today(outlet: Outlet) -> date:
    return outlet_business_date(outlet)


def local_time(outlet: Outlet, iso: str) -> str:
    """An ISO timestamp as the outlet's local "2026-12-10 19:05" (for CSV files)."""
    if not iso:
        return ""
    zone = ZoneInfo(outlet.timezone or "Asia/Kolkata")
    return datetime.fromisoformat(iso).astimezone(zone).strftime("%Y-%m-%d %H:%M")
