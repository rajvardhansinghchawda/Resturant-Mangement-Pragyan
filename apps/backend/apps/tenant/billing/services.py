"""Billing service: work out a bill, issue it as an invoice, print it (build plan §10.2,
§10.3, §10.5, §10.9).

Issuing, in ONE transaction (§10.2):

1. Lock the order row. It must be placed (any status from PLACED to SERVED: a bill
   may come before the food, D8), have at least one active line, have every active line
   sent to the kitchen, and have no live invoice (``409 invoice_already_issued``).
2. Work out the bill with ``common.tax_engine`` using the tax set-up and rates in force
   NOW, at issue (B5), and the outlet's rounding and service-charge settings.
3. Check the order discount against the limit the view established (the cashier's own,
   or the approving manager's). If the order changed so that the discount now needs more
   than was approved, refuse rather than issue (``403 approval_required``).
4. Lock the outlet's ``InvoiceSeries`` row and take the next number (common/numbering).
5. Save the invoice with a full snapshot of what is printed, its lines and its tax rows.
   Status ISSUED with ``amount_due = grand_total``; a bill that comes to ₹0.00 is PAID
   at once (B11) and its order closes if it has been served.

Lock order everywhere: order, then kitchen tickets, then invoice, then invoice series.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db import connection, transaction
from django.http import HttpRequest
from django.utils import timezone

from apps.shared.identity.models import Role
from apps.shared.identity.selectors import users_by_id
from apps.tenant.access.context import get_access
from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from apps.tenant.billing.models import (
    LIVE_STATUSES,
    DiscountKind,
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    InvoiceTax,
)
from apps.tenant.orders.models import IN_KITCHEN, Order, OrderItem, OrderStatus
from apps.tenant.orders.services import close_if_settled, lock_order
from apps.tenant.restaurant.models import (
    InvoiceSeries,
    OutletSettings,
    RegistrationType,
    TaxCategory,
    TaxRate,
)
from apps.tenant.restaurant.services import (
    allocate_number,
    get_profile,
    rate_for,
    settings_for,
    tax_configuration_for,
)
from common.business_date import outlet_business_date
from common.errors import ApiError, ErrorCode
from common.money import ZERO, round_money
from common.tax_engine import (
    BillInput,
    BillResult,
    Component,
    Discount,
    LineInput,
    Rates,
    Rounding,
    ServiceCharge,
    compute_bill,
)
from common.validation import field_error

DISCOUNT_APPLY = "billing.discount.apply"
DISCOUNT_ABOVE_LIMIT = "billing.discount.above_limit"
UNLIMITED_ROLES = (Role.OWNER, Role.ADMIN)


@dataclass(frozen=True)
class DiscountRequest:
    kind: str  # DiscountKind
    value: Decimal
    reason: str = ""


@dataclass(frozen=True)
class BillOptions:
    discount: DiscountRequest | None = None
    remove_service_charge: bool = False
    device_id: Any = None
    # A complimentary bill (§10.8): issued with a 100% discount, total 0.00, PAID at once.
    # ``discount`` then holds that 100% with the reason; the view has approved it.
    complimentary: bool = False

    @classmethod
    def comp(cls, reason: str, device_id: Any = None) -> BillOptions:
        return cls(
            discount=DiscountRequest(DiscountKind.PERCENT, Decimal("100"), reason),
            remove_service_charge=True,
            device_id=device_id,
            complimentary=True,
        )


@dataclass
class BillPlan:
    """A worked-out bill for an order, not saved. ``preview`` returns it to the bill
    screen; ``issue_invoice`` saves it."""

    order: Order
    lines: list[OrderItem]
    result: BillResult
    prices_include_tax: bool
    composition: bool
    rounding: str
    place_of_supply: str
    service_charge_pct: Decimal
    service_charge_removable: bool
    discount: DiscountRequest | None
    discount_pct: Decimal  # the order discount as a % of the amount it applies to
    categories: dict[int, TaxCategory] = field(default_factory=dict)


# --- Discount limits (§10.5) ---------------------------------------------------------------


def discount_limit(role: str, settings: OutletSettings) -> Decimal | None:
    """The highest order discount (percent) a role may give without approval.
    None = no limit (Owner, Admin)."""
    if role in UNLIMITED_ROLES:
        return None
    if role == Role.MANAGER:
        return round_money(settings.manager_discount_limit_pct)
    return round_money(settings.cashier_discount_limit_pct)


def over_limit(pct: Decimal, limit: Decimal | None) -> bool:
    return limit is not None and pct > limit


def discount_message(pct: Decimal, limit: Decimal | None) -> str:
    return f"A {pct}% discount is above your limit of {limit}%. A manager must approve it."


def approval_needed(pct: Decimal, limit: Decimal | None, message: str = "") -> ApiError:
    return ApiError(
        ErrorCode.APPROVAL_REQUIRED,
        message or discount_message(pct, limit),
        details={
            "permission": DISCOUNT_ABOVE_LIMIT,
            "discount_pct": str(pct),
            "limit_pct": str(limit),
        },
    )


# --- Working out the bill --------------------------------------------------------------------


def _local_date(order: Order, at: datetime) -> Any:
    return at.astimezone(ZoneInfo(order.outlet.timezone)).date()


def check_billable(order: Order) -> None:
    # The bill first: a zero bill closes its order at once, and the second of two
    # cashiers who tapped together should hear "already billed", not "closed".
    live = order.invoices.filter(status__in=LIVE_STATUSES).first()
    if live is not None:
        raise ApiError(
            ErrorCode.INVOICE_ALREADY_ISSUED,
            f"Bill {live.invoice_no} has already been issued for this order.",
            details={"invoice": str(live.public_id), "invoice_no": live.invoice_no},
        )
    if order.status == OrderStatus.DRAFT:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION, "Send the order to the kitchen before billing it."
        )
    if order.status not in IN_KITCHEN:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            f"This order is {order.get_status_display().lower()}; it can't be billed.",
        )


def _discount(request: DiscountRequest | None) -> Discount | None:
    if request is None or request.value == 0:
        return None
    if not request.reason.strip():
        raise field_error("discount.reason", "Give a reason for the discount.")
    if request.kind == DiscountKind.PERCENT:
        return Discount.percent(request.value)
    return Discount.flat(request.value)


def _rates(line: OrderItem, on: Any, cache: dict[int, TaxRate | None]) -> Rates:
    category = line.tax_category
    if category.pk not in cache:
        cache[category.pk] = rate_for(category, on)
    rate = cache[category.pk]
    if rate is None:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            f"There is no GST rate for '{category.name}' on {on:%d %b %Y}. "
            "Set one in Settings, Tax before billing.",
            details={"tax_category": str(category.public_id)},
        )
    return Rates.from_row(rate)


def plan_bill(order: Order, options: BillOptions, at: datetime | None = None) -> BillPlan:
    """Work out the bill for ``order`` as it stands, with the tax set-up in force at
    ``at`` (default: now). Raises if the order can't be billed yet."""
    at = at or timezone.now()
    outlet = order.outlet
    lines = list(
        order.items.filter(status=OrderItem.Status.ACTIVE)
        .select_related("tax_category", "kot")
        .order_by("id")
    )
    if not lines:  # B19
        raise field_error("items", "There is nothing to bill: every item has been cancelled.")
    unsent = [line for line in lines if not line.is_sent]
    if unsent:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            f"{len(unsent)} item(s) haven't gone to the kitchen yet. "
            "Send them or remove them before billing.",
            details={"items": [str(line.public_id) for line in unsent]},
        )

    on = _local_date(order, at)
    config = tax_configuration_for(outlet, on)
    if config is None:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            f"No GST set-up is in force on {on:%d %b %Y}. Add one in Settings, Tax.",
        )
    settings = settings_for(outlet)
    composition = config.registration_type == RegistrationType.COMPOSITION

    cache: dict[int, TaxRate | None] = {}
    engine_lines = [
        LineInput(
            key=str(line.public_id),
            qty=Decimal(line.quantity),
            unit_price=Decimal(line.unit_price),
            rates=_rates(line, on, cache),
            discount=Discount.flat(line.line_discount) if line.line_discount else None,
        )
        for line in lines
    ]

    service_charge = None
    sc_pct = Decimal(settings.service_charge_pct) if settings.service_charge_enabled else ZERO
    if options.remove_service_charge and sc_pct and not settings.service_charge_removable:
        raise field_error(
            "remove_service_charge", "The service charge at this outlet can't be removed."
        )
    if sc_pct and not options.remove_service_charge:
        category = settings.service_charge_tax_category
        if category is None and not composition:
            raise ApiError(
                ErrorCode.INVALID_TRANSITION,
                "The service charge has no tax category. Choose one in the outlet settings.",
            )
        sc_rates = Rates()
        if category is not None:
            rate = rate_for(category, on)
            if rate is None and not composition:
                raise ApiError(
                    ErrorCode.INVALID_TRANSITION,
                    f"There is no GST rate for '{category.name}' (service charge) "
                    f"on {on:%d %b %Y}.",
                )
            sc_rates = Rates.from_row(rate) if rate is not None else Rates()
        service_charge = ServiceCharge(sc_pct, sc_rates)
    else:
        sc_pct = ZERO

    result = compute_bill(
        BillInput(
            lines=engine_lines,
            order_discount=_discount(options.discount),
            prices_include_tax=config.prices_include_tax,
            composition=composition,
            inter_state=False,  # dine-in and takeaway: place of supply is the outlet state
            service_charge=service_charge,
            rounding=Rounding(settings.rounding),
        )
    )
    base = result.gross_total - result.line_discount_total
    pct = round_money(result.order_discount_total * 100 / base) if base else ZERO
    if options.discount and options.discount.kind == DiscountKind.PERCENT:
        pct = round_money(options.discount.value)
    return BillPlan(
        order=order,
        lines=lines,
        result=result,
        prices_include_tax=config.prices_include_tax,
        composition=composition,
        rounding=settings.rounding,
        place_of_supply=outlet.state_code or get_profile().state_code,
        service_charge_pct=sc_pct,
        service_charge_removable=settings.service_charge_removable,
        discount=options.discount if result.order_discount_total else None,
        discount_pct=pct if result.order_discount_total else ZERO,
        categories={line.tax_category.pk: line.tax_category for line in lines},
    )


def preview(public_id: Any, options: BillOptions) -> BillPlan:
    """The bill as it would be issued now. Nothing is locked or saved."""
    order = Order.objects.select_related("outlet").filter(public_id=public_id).first()
    if order is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    check_billable(order)
    return plan_bill(order, options)


# --- Issue ---------------------------------------------------------------------------------


def _seller(order: Order) -> dict[str, Any]:
    profile = get_profile()
    outlet = order.outlet
    tenant = getattr(connection, "tenant", None)
    return {
        "legal_name": profile.legal_name,
        "brand_name": profile.brand_name or getattr(tenant, "name", ""),
        "gstin": outlet.gstin or profile.gstin,
        "fssai_no": profile.fssai_no,
        "address": outlet.address or profile.address,
        "city": outlet.city or profile.city,
        "pincode": outlet.pincode or profile.pincode,
        "state_code": outlet.state_code or profile.state_code,
        "phone": outlet.phone or profile.phone,
        "email": profile.email,
        "logo_url": profile.logo_url,
    }


def _amount(taxes: Any, component: Component) -> Decimal:
    return sum((t.amount for t in taxes if t.component == component), ZERO)


def _rate(taxes: Any, component: Component) -> Decimal:
    return next((t.rate for t in taxes if t.component == component), ZERO)


@transaction.atomic
def issue_invoice(
    request: HttpRequest | None,
    public_id: Any,
    options: BillOptions,
    *,
    discount_limit_pct: Decimal | None,
    approver_user_id: int | None = None,
) -> Invoice:
    """Issue the bill for an order (see the module docstring). ``discount_limit_pct`` is
    what the view established: the actor's own limit, or the approver's after a PIN;
    None = no limit."""
    order = lock_order(public_id)
    order = Order.objects.select_related("outlet", "table").get(pk=order.pk)
    check_billable(order)
    now = timezone.now()
    plan = plan_bill(order, options, at=now)
    if over_limit(plan.discount_pct, discount_limit_pct):
        raise approval_needed(
            plan.discount_pct,
            discount_limit_pct,
            "The order changed and the discount is now above what was approved. "
            "Check the bill and ask again.",
        )
    result = plan.result
    access = get_access(request) if request is not None else None
    actor_id = access.user_id if access else None
    cashier = users_by_id([actor_id]).get(actor_id) if actor_id else None
    allocated = allocate_number(order.outlet, InvoiceSeries.Kind.INVOICE, now)
    settings = settings_for(order.outlet)
    all_taxes = [t for line in result.lines for t in line.taxes] + list(result.service_charge_taxes)
    paid = result.grand_total == 0

    invoice = Invoice.objects.create(
        outlet=order.outlet,
        order=order,
        series=allocated.series,
        fy=allocated.series.fy,
        number=allocated.number,
        invoice_no=allocated.text,
        business_date=outlet_business_date(order.outlet, now),
        issued_at=now,
        issued_by_id=actor_id,
        device_id=options.device_id,
        bill_type=result.bill_type.value,
        status=InvoiceStatus.PAID if paid else InvoiceStatus.ISSUED,
        prices_include_tax=plan.prices_include_tax,
        place_of_supply=plan.place_of_supply,
        inter_state=False,
        rounding=plan.rounding,
        discount_kind=plan.discount.kind if plan.discount else "",
        discount_value=round_money(plan.discount.value) if plan.discount else ZERO,
        discount_reason=plan.discount.reason.strip() if plan.discount else "",
        discount_approved_by_id=approver_user_id if plan.discount else None,
        is_complimentary=options.complimentary,
        comp_reason=plan.discount.reason.strip() if options.complimentary and plan.discount else "",
        comp_approved_by_id=approver_user_id if options.complimentary else None,
        subtotal=result.gross_total,
        line_discount_total=result.line_discount_total,
        order_discount_total=result.order_discount_total,
        discount_total=result.discount_total,
        taxable_total=result.taxable_total,
        service_charge_pct=plan.service_charge_pct,
        service_charge=result.service_charge,
        service_charge_tax=sum((t.amount for t in result.service_charge_taxes), ZERO),
        service_charge_cgst=_amount(result.service_charge_taxes, Component.CGST),
        service_charge_sgst=_amount(result.service_charge_taxes, Component.SGST),
        service_charge_igst=_amount(result.service_charge_taxes, Component.IGST),
        service_charge_cess=_amount(result.service_charge_taxes, Component.CESS),
        cgst_total=_amount(all_taxes, Component.CGST),
        sgst_total=_amount(all_taxes, Component.SGST),
        igst_total=_amount(all_taxes, Component.IGST),
        cess_total=_amount(all_taxes, Component.CESS),
        tax_total=result.tax_total,
        total_before_round=result.total_before_round,
        round_off=result.round_off,
        grand_total=result.grand_total,
        amount_due=ZERO if paid else result.grand_total,
        seller=_seller(order),
        outlet_name=order.outlet.name,
        order_no=order.order_no,
        order_type=order.order_type,
        table_code=order.table.code if order.table else "",
        guests=order.guests,
        customer_name=order.customer_name,
        customer_phone=order.customer_phone,
        delivery_address=order.delivery_address,
        cashier_name=(cashier["full_name"] or cashier["email"]) if cashier else "",
        footer_text=settings.invoice_footer_text,
    )
    InvoiceLine.objects.bulk_create(
        InvoiceLine(
            invoice=invoice,
            order_item=item,
            line_no=index,
            name=item.name_snapshot,
            variant_name=item.variant_snapshot,
            modifiers=item.modifiers_snapshot,
            food_type=item.food_type_snapshot,
            hsn_sac=item.hsn_sac_snapshot,
            tax_category_name=plan.categories[item.tax_category_id].name,
            quantity=item.quantity,
            unit_price=item.unit_price,
            gross=line.gross,
            line_discount=line.line_discount,
            order_discount=line.order_discount,
            taxable=line.taxable,
            cgst_rate=_rate(line.taxes, Component.CGST),
            cgst=_amount(line.taxes, Component.CGST),
            sgst_rate=_rate(line.taxes, Component.SGST),
            sgst=_amount(line.taxes, Component.SGST),
            igst_rate=_rate(line.taxes, Component.IGST),
            igst=_amount(line.taxes, Component.IGST),
            cess_rate=_rate(line.taxes, Component.CESS),
            cess=_amount(line.taxes, Component.CESS),
            tax=line.tax,
            total=line.total,
        )
        for index, (item, line) in enumerate(zip(plan.lines, result.lines, strict=True), start=1)
    )
    InvoiceTax.objects.bulk_create(
        InvoiceTax(
            invoice=invoice,
            component=row.component.value,
            rate=row.rate,
            taxable=row.taxable,
            amount=row.amount,
            sort_order=index,
        )
        for index, row in enumerate(result.tax_summary)
    )

    record_event(
        actions.INVOICE_ISSUED,
        request=request,
        outlet_id=order.outlet_id,
        target_type="invoice",
        target_id=invoice.public_id,
        data={
            "invoice_no": invoice.invoice_no,
            "order_no": order.order_no,
            "grand_total": str(invoice.grand_total),
            "discount_total": str(invoice.discount_total),
        },
    )
    if options.complimentary:
        record_event(
            actions.INVOICE_COMPLIMENTARY,
            request=request,
            approver_user_id=approver_user_id,
            outlet_id=order.outlet_id,
            target_type="invoice",
            target_id=invoice.public_id,
            data={
                "invoice_no": invoice.invoice_no,
                "order_no": order.order_no,
                "value": str(result.gross_total),
                "reason": invoice.comp_reason,
            },
        )
    elif plan.discount:
        record_event(
            actions.DISCOUNT_APPLIED,
            request=request,
            approver_user_id=approver_user_id,
            outlet_id=order.outlet_id,
            target_type="invoice",
            target_id=invoice.public_id,
            data={
                "invoice_no": invoice.invoice_no,
                "kind": plan.discount.kind,
                "value": str(plan.discount.value),
                "percent": str(plan.discount_pct),
                "amount": str(result.order_discount_total),
                "reason": invoice.discount_reason,
            },
        )
    if paid:
        close_if_settled(order, now)
    return invoice


# --- Print ---------------------------------------------------------------------------------


@transaction.atomic
def print_invoice(request: HttpRequest | None, public_id: Any) -> tuple[Invoice, bool]:
    """Count a print. Every print after the first says DUPLICATE and is audited
    (§10.9)."""
    invoice = Invoice.objects.select_for_update().filter(public_id=public_id).first()
    if invoice is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    duplicate = invoice.printed_count > 0
    invoice.printed_count += 1
    invoice.save(update_fields=["printed_count", "updated_at"])
    if duplicate:
        record_event(
            actions.INVOICE_REPRINTED,
            request=request,
            outlet_id=invoice.outlet_id,
            target_type="invoice",
            target_id=invoice.public_id,
            data={"invoice_no": invoice.invoice_no, "times_printed": invoice.printed_count},
        )
    return invoice, duplicate
