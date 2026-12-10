"""Order service: every change to an order goes through here (build plan §9.3-9.7).

Each function runs in one transaction, locks the order row first (then any ticket
rows), checks the order is in a state that allows the change, and records a status
event or an audit event. Anything else is ``409 invalid_transition`` and nothing
changes.

    DRAFT --place--> PLACED --accept--> ACCEPTED --start--> PREPARING --(tickets)--> READY
      |                |                                       ^                     |
      |cancel          +--cancel (rules)--> CANCELLED          |new KOT              +--serve-->
      v                                                        +---------------------+  SERVED
    CANCELLED          PREPARING / READY / SERVED --void (approval)--> VOIDED

CLOSED is reached when the bill is paid (``close_if_settled``): dine-in once served,
takeaway and delivery once ready. Once a bill is issued, the order's items can't change
until that bill is voided (edge case O11, ``_ensure_not_billed``).

READY is worked out from the kitchen tickets: an order is ready when every live ticket
is READY or DONE. Adding items after READY or SERVED sends the order back to PREPARING;
``served_at`` keeps the first serve.

Actions that may need a manager's PIN (cancel after KOT, void) are authorised by the
view with ``authorize()`` BEFORE the transaction (see access/approvals.py), and the
service re-checks that the order hasn't changed in between.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Max, Prefetch, Q
from django.http import HttpRequest
from django.utils import timezone

from apps.tenant.access.approvals import Approval
from apps.tenant.access.context import AccessContext, get_access
from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from apps.tenant.billing.models import LIVE_STATUSES, UNPAID_STATUSES, InvoiceStatus
from apps.tenant.inventory import consumption
from apps.tenant.inventory.consumption import StockOverride
from apps.tenant.menu import pricing
from apps.tenant.menu.models import (
    MenuItem,
    MenuItemModifierGroup,
    ModifierOption,
    OutletMenuItem,
)
from apps.tenant.orders.models import (
    IN_KITCHEN,
    TERMINAL,
    KitchenTicket,
    KitchenTicketLine,
    Order,
    OrderItem,
    OrderNumberSequence,
    OrderStatus,
    OrderStatusEvent,
    OrderType,
)
from apps.tenant.outlets.models import KitchenStation, Outlet, RestaurantTable
from common.business_date import outlet_business_date
from common.errors import ApiError, ErrorCode
from common.money import ZERO, round_money
from common.validation import field_error, field_errors
from common.versioning import check_version

S = OrderStatus
MAX_QTY = Decimal("999")
CANCEL_AFTER_KOT = "orders.cancel_after_kot"
CANCEL_BEFORE_KOT = "orders.cancel_before_kot"


# --- helpers -----------------------------------------------------------------------------


def _access(request: HttpRequest | None) -> AccessContext | None:
    return get_access(request) if request is not None else None


def _user_id(request: HttpRequest | None) -> int | None:
    access = _access(request)
    return access.user_id if access else None


def _invalid(message: str, **details: Any) -> ApiError:
    return ApiError(ErrorCode.INVALID_TRANSITION, message, details=details)


def _denied(code: str) -> ApiError:
    return ApiError(
        ErrorCode.PERMISSION_DENIED,
        "You don't have permission to do this.",
        details={"permission": code},
    )


def lock_order(public_id: Any) -> Order:
    order = Order.objects.select_for_update().filter(public_id=public_id).first()
    if order is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    return order


def _check_version_if_given(order: Order, version: int | None) -> None:
    """Drafts must send the version they loaded (edge case O2). Placed orders may: the
    POS always does, but a kitchen status change in between shouldn't block a waiter
    adding a drink, so it isn't required there."""
    if version is not None or order.status == S.DRAFT:
        check_version(order, version)


def _bump(order: Order, *fields: str) -> None:
    order.version += 1
    order.save(update_fields=[*fields, "version", "updated_at"])


_TIMESTAMP = {
    S.PLACED: "placed_at",
    S.ACCEPTED: "accepted_at",
    S.PREPARING: "preparing_at",
    S.READY: "ready_at",
    S.SERVED: "served_at",
    S.CLOSED: "closed_at",
    S.CANCELLED: "cancelled_at",
    S.VOIDED: "voided_at",
}


def _set_status(
    order: Order,
    to: str,
    *,
    actor_user_id: int | None,
    approver_user_id: int | None = None,
    reason: str = "",
    now: datetime | None = None,
    bump: bool = True,
) -> None:
    """Move the order and record the move. ``actor_user_id`` None = the system."""
    now = now or timezone.now()
    before = order.status
    order.status = to
    fields = ["status"]
    stamp = _TIMESTAMP.get(S(to))
    if stamp and (getattr(order, stamp) is None or to in (S.PREPARING, S.READY)):
        # served_at keeps the FIRST serve; preparing/ready reflect the latest round.
        setattr(order, stamp, now)
        fields.append(stamp)
    if to in (S.PREPARING, S.READY) and order.accepted_at is None:
        order.accepted_at = now
        fields.append("accepted_at")
    if to == S.READY and order.preparing_at is None:
        order.preparing_at = now
        fields.append("preparing_at")
    if reason and to in (S.CANCELLED, S.VOIDED):
        order.cancel_reason = reason
        fields.append("cancel_reason")
    if bump:
        _bump(order, *fields)
    else:
        order.save(update_fields=[*fields, "updated_at"])
    OrderStatusEvent.objects.create(
        order=order,
        from_status=before,
        to_status=to,
        actor_user_id=actor_user_id,
        approver_user_id=approver_user_id,
        reason=reason,
    )
    if to in (S.READY, S.SERVED):
        close_if_settled(order, now)


# Paid orders close once the food has reached the guest (build plan §9.4).
CLOSE_FROM: dict[str, tuple[str, ...]] = {
    OrderType.DINE_IN: (S.SERVED,),
    OrderType.TAKEAWAY: (S.READY, S.SERVED),
    OrderType.DELIVERY: (S.READY, S.SERVED),
}


def close_if_settled(order: Order, now: datetime | None = None) -> bool:
    """Close the order if its bill is fully paid and the food has been served (dine-in)
    or is ready (takeaway, delivery). Called by billing when a bill becomes PAID and here
    when an order becomes READY or SERVED. The order must already be locked."""
    if order.status not in CLOSE_FROM.get(order.order_type, ()):
        return False
    if not order.invoices.filter(status=InvoiceStatus.PAID).exists():
        return False
    _set_status(order, S.CLOSED, actor_user_id=None, reason="paid", now=now)
    return True


def reopen_if_closed(order: Order, *, actor_user_id: int | None, reason: str) -> bool:
    """A closed order whose bill is no longer fully paid (a payment reversed, B8, or the
    bill voided) goes back to the status it was closed from. If its table has been taken
    by a new order in the meantime, it is reopened without a table. The order must
    already be locked."""
    if order.status != S.CLOSED:
        return False
    closing = order.status_events.filter(to_status=S.CLOSED).order_by("-id").first()
    back_to = closing.from_status if closing else S.SERVED
    fields = ["closed_at"]
    order.closed_at = None
    if order.table is not None and _occupied(order.table, exclude=order) is not None:
        order.table = None
        fields.append("table")
    order.save(update_fields=[*fields, "updated_at"])
    _set_status(order, back_to, actor_user_id=actor_user_id, reason=reason, bump=True)
    return True


def _ensure_not_billed(order: Order) -> None:
    """O11: once a bill is issued its items are fixed. Void the bill to change them."""
    live = order.invoices.filter(status__in=LIVE_STATUSES).first()
    if live is not None:
        raise ApiError(
            ErrorCode.INVOICE_ALREADY_ISSUED,
            f"Bill {live.invoice_no} has been issued for this order. "
            "Void the bill to change the order.",
            details={"invoice": str(live.public_id), "invoice_no": live.invoice_no},
        )


def _settings(outlet: Outlet) -> Any:
    from apps.tenant.restaurant.services import settings_for

    return settings_for(outlet)


def order_subtotal(order: Order) -> Decimal:
    """Sum of active lines before discounts and tax (the bill is Sprint 4)."""
    total = ZERO
    for line in order.items.all():
        if line.status == OrderItem.Status.ACTIVE:
            total += round_money(Decimal(line.unit_price) * Decimal(line.quantity))
    return round_money(total)


# --- create and edit ---------------------------------------------------------------------


def _validate_details(order_type: str, data: dict[str, Any], table: RestaurantTable | None) -> None:
    errors: dict[str, list[str]] = {}
    if order_type == OrderType.DINE_IN and table is None:
        errors["table"] = ["Choose a table for a dine-in order."]
    if order_type != OrderType.DINE_IN and table is not None:
        errors["table"] = ["Only dine-in orders have a table."]
    if order_type == OrderType.DELIVERY:  # edge case O21
        for field, label in [
            ("customer_name", "name"),
            ("customer_phone", "phone number"),
            ("delivery_address", "address"),
        ]:
            if not str(data.get(field) or "").strip():
                errors[field] = [f"A delivery needs the customer's {label}."]
    if errors:
        raise field_errors(errors)


def _table_for(outlet: Outlet, public_id: Any) -> RestaurantTable | None:
    if public_id is None:
        return None
    table = RestaurantTable.objects.filter(
        public_id=public_id, outlet=outlet, is_active=True
    ).first()
    if table is None:
        raise field_error("table", "Unknown table for this outlet.")
    return table


def _occupied(table: RestaurantTable, exclude: Order | None = None) -> ApiError | None:
    qs = Order.objects.filter(table=table).exclude(status__in=TERMINAL)
    if exclude is not None:
        qs = qs.exclude(pk=exclude.pk)
    existing = qs.first()
    if existing is None:
        return None
    return _invalid(
        f"Table {table.code} already has an open order.",
        existing_order=str(existing.public_id),
        order_no=existing.order_no,
    )


@transaction.atomic
def create_order(request: HttpRequest, outlet: Outlet, data: dict[str, Any]) -> tuple[Order, bool]:
    """A new DRAFT order. Returns (order, created). The POS makes ``public_id``; sending
    the same one again returns the existing order instead of a second one (§6.9)."""
    public_id = data.get("public_id")
    if public_id is not None:
        existing = Order.objects.filter(public_id=public_id).first()
        if existing is not None:
            if existing.outlet_id != outlet.pk:
                raise field_error("public_id", "This order id is already used.")
            return existing, False
    order_type = data["order_type"]
    table = _table_for(outlet, data.get("table"))
    _validate_details(order_type, data, table)
    if table is not None and (problem := _occupied(table)):  # O1, before the insert
        raise problem
    access = _access(request)
    order = Order(
        outlet=outlet,
        business_date=outlet_business_date(outlet),
        order_type=order_type,
        order_source=data.get("order_source") or "POS",
        table=table,
        guests=data.get("guests"),
        customer_name=(data.get("customer_name") or "").strip(),
        customer_phone=(data.get("customer_phone") or "").strip(),
        delivery_address=(data.get("delivery_address") or "").strip(),
        notes=(data.get("notes") or "").strip(),
        created_by_id=access.user_id if access else None,
        waiter_user_id=access.user_id if access and access.role == "WAITER" else None,
        device_id=data.get("device_id"),
    )
    if public_id is not None:
        order.public_id = public_id
    try:
        with transaction.atomic():
            order.save()
    except IntegrityError:
        # Two waiters opened the same free table at the same moment (O1): the partial
        # unique index let one in; tell the other which order to open instead.
        if table is not None and (problem := _occupied(table)):
            raise problem from None
        if public_id is not None and (same := Order.objects.filter(public_id=public_id).first()):
            return same, False  # the same create, retried at the same moment
        raise
    return order, True


DETAIL_FIELDS = ["guests", "customer_name", "customer_phone", "delivery_address", "notes"]


@transaction.atomic
def update_order(
    request: HttpRequest, public_id: Any, version: int | None, data: dict[str, Any]
) -> Order:
    order = lock_order(public_id)
    check_version(order, version)
    if not order.is_open:
        raise _invalid("This order is finished and can't be changed.")
    order_type = data.get("order_type", order.order_type)
    if order_type != order.order_type and order.status != S.DRAFT:
        raise _invalid("The order type can change only before the order is placed.")
    fields = []
    for field in DETAIL_FIELDS:
        if field in data:
            value = data[field]
            setattr(order, field, value.strip() if isinstance(value, str) else value)
            fields.append(field)
    if order_type != order.order_type:
        order.order_type = order_type
        fields.append("order_type")
        if order_type != OrderType.DINE_IN and order.table_id is not None:
            order.table = None
            fields.append("table")
    _validate_details(order.order_type, _details(order), order.table)
    if fields:
        _bump(order, *fields)
    return order


def _details(order: Order) -> dict[str, Any]:
    return {f: getattr(order, f) for f in DETAIL_FIELDS}


@dataclass
class LineInput:
    menu_item: Any
    quantity: Decimal
    variant: Any = None
    modifiers: tuple[Any, ...] = ()
    notes: str = ""


def _unavailable(items: list[MenuItem], outlet: Outlet) -> list[dict[str, str]]:
    """Items that can't be sold at this outlet now (edge cases M1, O5)."""
    off = set(
        OutletMenuItem.objects.filter(
            outlet=outlet, item__in=items, is_available=False
        ).values_list("item_id", flat=True)
    )
    return [
        {"id": str(i.public_id), "name": i.name}
        for i in items
        if not i.is_active or not i.category.is_active or i.pk in off
    ]


def _raise_unavailable(problems: list[dict[str, str]]) -> None:
    if problems:
        names = ", ".join(p["name"] for p in problems)
        raise ApiError(
            ErrorCode.ITEM_UNAVAILABLE,
            f"Not available right now: {names}.",
            details={"items": problems},
        )


def _station_for(item: MenuItem, outlet: Outlet, stations: dict[str, Any]) -> KitchenStation:
    """This outlet's station for the item, else the outlet's default (ADR 0011, S7)."""
    if "default" not in stations:
        stations["default"] = KitchenStation.objects.filter(
            outlet=outlet, is_default=True, is_active=True
        ).first()
        stations["by_item"] = {
            row.item_id: row.station
            for row in OutletMenuItem.objects.filter(
                outlet=outlet, station__isnull=False, station__is_active=True
            ).select_related("station")
        }
    station = stations["by_item"].get(item.pk) or stations["default"]
    if station is None:
        raise _invalid("This outlet has no kitchen station. Add one in Settings.")
    return station  # type: ignore[no-any-return]


@dataclass
class _Cart:
    """Everything the new lines need from the menu, read once for all of them, so adding
    ten dishes costs the same number of queries as adding one."""

    items: dict[str, MenuItem]
    options: dict[str, ModifierOption]
    off: set[int]  # item ids marked unavailable at this outlet
    overrides: dict[int, Decimal | None]  # outlet prices by item id


def _read_cart(order: Order, lines: list[LineInput]) -> _Cart:
    items = {
        str(i.public_id): i
        for i in MenuItem.objects.select_related("category", "tax_category")
        .prefetch_related(
            "variants",
            Prefetch(
                "modifier_links", queryset=MenuItemModifierGroup.objects.select_related("group")
            ),
        )
        .filter(public_id__in=[line.menu_item for line in lines])
    }
    wanted = [m for line in lines for m in line.modifiers]
    options = (
        {
            str(o.public_id): o
            for o in ModifierOption.objects.select_related("group").filter(public_id__in=wanted)
        }
        if wanted
        else {}
    )
    off: set[int] = set()
    overrides: dict[int, Decimal | None] = {}
    for row in OutletMenuItem.objects.filter(outlet_id=order.outlet_id, item__in=items.values()):
        overrides[row.item_id] = row.price_override
        if not row.is_available:
            off.add(row.item_id)
    return _Cart(items, options, off, overrides)


def _build_line(
    order: Order, line: LineInput, user_id: int | None, stations: dict[str, Any], cart: _Cart
) -> OrderItem:
    item = cart.items.get(str(line.menu_item))
    if item is None:
        raise field_error("add", "Unknown menu item.")
    if not item.is_active or not item.category.is_active or item.pk in cart.off:
        _raise_unavailable([{"id": str(item.public_id), "name": item.name}])
    variant = None
    if line.variant is not None:
        variant = next(
            (v for v in item.variants.all() if str(v.public_id) == str(line.variant)), None
        )
        if variant is None:
            raise field_error("variant", f"{item.name} has no such option.")
    chosen = {str(m) for m in line.modifiers}
    options = [cart.options[m] for m in chosen if m in cart.options]
    if len(options) != len(chosen):
        raise field_error("modifiers", "Unknown modifier option.")
    unit_price = pricing.unit_price(
        item, order.outlet_id, variant=variant, options=options, overrides=cart.overrides
    )
    quantity = pricing.check_quantity(item, line.quantity)
    if quantity > MAX_QTY:
        raise field_error("quantity", f"At most {MAX_QTY} at a time.")
    return OrderItem(
        order=order,
        menu_item=item,
        variant=variant,
        name_snapshot=item.name,
        short_code_snapshot=item.short_code,
        variant_snapshot=variant.name if variant else "",
        food_type_snapshot=item.food_type,
        modifiers_snapshot=[
            {
                "id": str(o.public_id),
                "group": o.group.name,
                "name": o.name,
                "delta": str(round_money(o.price_delta)),
            }
            for o in sorted(options, key=lambda o: (o.group.sort_order, o.group_id, o.sort_order))
        ],
        unit_price=unit_price,
        quantity=quantity,
        tax_category=item.tax_category,
        hsn_sac_snapshot=item.hsn_sac or item.tax_category.hsn_sac,
        notes=line.notes.strip(),
        station=_station_for(item, order.outlet, stations),
        created_by_id=user_id,
    )


@transaction.atomic
def edit_items(
    request: HttpRequest,
    public_id: Any,
    version: int | None,
    *,
    add: list[LineInput],
    update: list[dict[str, Any]],
    remove: list[Any],
) -> Order:
    """Add lines, and change or remove lines that haven't gone to the kitchen yet, in one
    call. Sent lines are never edited: cancel them instead (edge case O18)."""
    order = lock_order(public_id)
    _check_version_if_given(order, version)
    if not order.is_open:
        raise _invalid("This order is finished; start a new one.")
    _ensure_not_billed(order)
    access = _access(request)
    user_id = access.user_id if access else None
    lines = {line.public_id: line for line in order.items.filter(status=OrderItem.Status.ACTIVE)}
    touched = [*(u["id"] for u in update), *remove]
    for line_id in touched:
        line = lines.get(line_id)
        if line is None:
            raise field_error("items", "A line isn't on this order (or is already cancelled).")
        if line.is_sent:
            raise _invalid(
                f"{line.name_snapshot} has already gone to the kitchen. Cancel it instead.",
                item=str(line.public_id),
            )
    if remove and order.status != S.DRAFT and access and not access.has(CANCEL_BEFORE_KOT):
        raise _denied(CANCEL_BEFORE_KOT)

    for line_id in remove:  # O7: never sent, so simply removed
        lines[line_id].delete()
    for change in update:
        line = lines[change["id"]]
        if "quantity" in change:
            quantity = pricing.check_quantity(line.menu_item, change["quantity"])
            if quantity > MAX_QTY:
                raise field_error("quantity", f"At most {MAX_QTY} at a time.")
            line.quantity = quantity
        if "notes" in change:
            line.notes = (change["notes"] or "").strip()
        line.save(update_fields=["quantity", "notes"])
    stations: dict[str, Any] = {}
    if add:
        cart = _read_cart(order, add)
        OrderItem.objects.bulk_create(
            [_build_line(order, item, user_id, stations, cart) for item in add]
        )
    _bump(order)
    return order


# --- place, send to the kitchen ----------------------------------------------------------


def _next_order_no(order: Order) -> int:
    def locked() -> OrderNumberSequence | None:
        return (
            OrderNumberSequence.objects.select_for_update()
            .filter(outlet_id=order.outlet_id, business_date=order.business_date)
            .first()
        )

    sequence = locked()
    if sequence is None:
        try:
            with transaction.atomic():  # another till may create it at the same moment
                OrderNumberSequence.objects.create(
                    outlet_id=order.outlet_id, business_date=order.business_date
                )
        except IntegrityError:
            pass
        sequence = locked()
        if sequence is None:  # pragma: no cover - created just above
            raise ApiError(ErrorCode.CONCURRENT_UPDATE, "Try again in a moment.")
    number = sequence.next_number
    sequence.next_number = number + 1
    sequence.save(update_fields=["next_number"])
    return number


def _send(order: Order, user_id: int | None, now: datetime) -> list[KitchenTicket]:
    """One NEW ticket per station for every active line not yet sent (build plan §9.5)."""
    unsent = list(
        order.items.select_for_update()
        .filter(status=OrderItem.Status.ACTIVE, kot__isnull=True)
        .select_related("station", "menu_item__category")
        .order_by("id")
    )
    if not unsent:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "There is nothing new to send to the kitchen.",
            details={"field_errors": {"items": ["Add an item first."]}},
        )
    _raise_unavailable(_unavailable(list({i.menu_item for i in unsent}), order.outlet))  # O5
    by_station: dict[int, list[OrderItem]] = defaultdict(list)
    for line in unsent:
        by_station[line.station_id].append(line)
    last = order.tickets.aggregate(n=Max("kot_no"))["n"] or 0
    tickets = []
    for station_id, station_lines in sorted(
        by_station.items(), key=lambda kv: (kv[1][0].station.sort_order, kv[0])
    ):
        last += 1
        ticket = KitchenTicket.objects.create(
            order=order,
            outlet_id=order.outlet_id,
            station_id=station_id,
            kot_no=last,
            kind=KitchenTicket.Kind.NEW,
            created_by_id=user_id,
        )
        KitchenTicketLine.objects.bulk_create(
            [
                KitchenTicketLine(
                    ticket=ticket,
                    order_item=line,
                    quantity=line.quantity,
                    name_snapshot=line.name_snapshot,
                    variant_snapshot=line.variant_snapshot,
                    modifiers_snapshot=line.modifiers_snapshot,
                    notes=line.notes,
                )
                for line in station_lines
            ]
        )
        OrderItem.objects.filter(pk__in=[line.pk for line in station_lines]).update(kot=ticket)
        tickets.append(ticket)
    return tickets


@transaction.atomic
def place_order(
    request: HttpRequest,
    public_id: Any,
    version: int | None = None,
    *,
    stock_override: StockOverride | None = None,
) -> Order:
    """DRAFT -> PLACED: number the order and send every line to the kitchen. With the
    PLACED trigger the lines' stock is used now (inventory, build plan §12.5)."""
    order = lock_order(public_id)
    if order.status != S.DRAFT:
        raise _invalid(f"Only a draft can be placed; this order is {order.get_status_display()}.")
    _check_version_if_given(order, version)
    if not order.items.filter(status=OrderItem.Status.ACTIVE).exists():  # O4
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "Add at least one item before placing the order.",
            details={"field_errors": {"items": ["The order is empty."]}},
        )
    _validate_details(order.order_type, _details(order), order.table)
    now = timezone.now()
    user_id = _user_id(request)
    tickets = _send(order, user_id, now)
    order.order_no = _next_order_no(order)
    order.save(update_fields=["order_no"])
    _set_status(order, S.PLACED, actor_user_id=user_id, now=now)
    _consume_sent(order, tickets, user_id, stock_override, now)
    return order


@transaction.atomic
def send_kot(
    request: HttpRequest, public_id: Any, *, stock_override: StockOverride | None = None
) -> Order:
    """Send the items added since the last KOT. An order that was READY or SERVED goes
    back to PREPARING (build plan §9.4 clarification)."""
    order = lock_order(public_id)
    if order.status not in IN_KITCHEN:
        if order.status == S.DRAFT:
            raise _invalid("Place the order first; that sends it to the kitchen.")
        raise _invalid("This order is finished.")
    _ensure_not_billed(order)
    now = timezone.now()
    user_id = _user_id(request)
    tickets = _send(order, user_id, now)
    if order.status in (S.READY, S.SERVED):
        _set_status(order, S.PREPARING, actor_user_id=None, now=now, reason="new items")
    else:
        _bump(order)
    _consume_sent(order, tickets, user_id, stock_override, now)
    return order


def _consume_sent(
    order: Order,
    tickets: list[KitchenTicket],
    user_id: int | None,
    override: StockOverride | None,
    now: datetime,
) -> None:
    lines = list(order.items.filter(kot__in=tickets, status=OrderItem.Status.ACTIVE))
    consumption.after_send(order, lines, user_id=user_id, override=override, now=now)


# --- kitchen-driven status ---------------------------------------------------------------


def _live_tickets(order: Order) -> list[KitchenTicket]:
    """NEW tickets that still have at least one active line (fully cancelled ones are
    not waited for)."""
    tickets = list(order.tickets.filter(kind=KitchenTicket.Kind.NEW))
    active = set(
        KitchenTicketLine.objects.filter(
            ticket__in=tickets, order_item__status=OrderItem.Status.ACTIVE
        ).values_list("ticket_id", flat=True)
    )
    return [t for t in tickets if t.pk in active]


def refresh_ready(order: Order, now: datetime | None = None) -> None:
    """READY is derived: when every live ticket is READY or DONE (build plan §9.4)."""
    if order.status not in (S.PLACED, S.ACCEPTED, S.PREPARING):
        return
    live = _live_tickets(order)
    done = (KitchenTicket.Status.READY, KitchenTicket.Status.DONE)
    if live and all(t.status in done for t in live):
        _set_status(order, S.READY, actor_user_id=None, now=now, bump=False)


TICKET_MOVES = {
    KitchenTicket.Kind.NEW: {
        KitchenTicket.Status.NEW: {KitchenTicket.Status.PREPARING, KitchenTicket.Status.READY},
        KitchenTicket.Status.PREPARING: {KitchenTicket.Status.READY},
        KitchenTicket.Status.READY: {KitchenTicket.Status.DONE},
    },
    KitchenTicket.Kind.CANCEL: {
        KitchenTicket.Status.NEW: {KitchenTicket.Status.DONE},  # "seen" and bumped
    },
}


@transaction.atomic
def set_ticket_status(request: HttpRequest, public_id: Any, to: str) -> KitchenTicket:
    """Kitchen taps a ticket: NEW -> PREPARING -> READY -> DONE (bumped off the screen).
    Two people tapping "Ready" at once: the second gets 409 (edge case O6)."""
    found = KitchenTicket.objects.filter(public_id=public_id).values("order_id").first()
    if found is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    order = Order.objects.select_for_update().get(pk=found["order_id"])  # order, then ticket
    ticket = KitchenTicket.objects.select_for_update().get(public_id=public_id)
    allowed = TICKET_MOVES[KitchenTicket.Kind(ticket.kind)].get(
        KitchenTicket.Status(ticket.status), set()
    )
    if to not in allowed:
        raise _invalid(
            f"This ticket is already {ticket.get_status_display().lower()}.",
            current_status=ticket.status,
        )
    if order.status in TERMINAL and to != KitchenTicket.Status.DONE:
        raise _invalid("This order was cancelled or closed; just clear the ticket.")
    now = timezone.now()
    ticket.status = to
    stamp = {"PREPARING": "preparing_at", "READY": "ready_at", "DONE": "done_at"}[to]
    setattr(ticket, stamp, now)
    fields = ["status", stamp]
    if to == KitchenTicket.Status.READY and ticket.preparing_at is None:
        ticket.preparing_at = now
        fields.append("preparing_at")
    ticket.save(update_fields=fields)
    if ticket.kind == KitchenTicket.Kind.NEW and to in ("PREPARING", "READY"):
        if order.status in (S.PLACED, S.ACCEPTED):
            _set_status(order, S.PREPARING, actor_user_id=_user_id(request), now=now, bump=False)
        refresh_ready(order, now)
    if ticket.kind == KitchenTicket.Kind.NEW and to in ("READY", "DONE"):
        consumption.after_ready(order, now=now)  # trigger READY (build plan §12.5)
    return ticket


@transaction.atomic
def print_ticket(request: HttpRequest, public_id: Any) -> tuple[KitchenTicket, bool]:
    """Count a print. Any print after the first is a REPRINT and is audited (§9.5)."""
    ticket = (
        KitchenTicket.objects.select_for_update()
        .select_related("order", "station")
        .filter(public_id=public_id)
        .first()
    )
    if ticket is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    reprint = ticket.printed_count > 0
    ticket.printed_count += 1
    ticket.save(update_fields=["printed_count"])
    if reprint:
        record_event(
            actions.KOT_REPRINTED,
            request=request,
            outlet_id=ticket.outlet_id,
            target_type="kitchen_ticket",
            target_id=ticket.public_id,
            data={
                "order_no": ticket.order.order_no,
                "kot_no": ticket.kot_no,
                "station": ticket.station.name,
                "times_printed": ticket.printed_count,
            },
        )
    return ticket, reprint


# --- front-of-house transitions ----------------------------------------------------------

# target -> (permission, statuses it may come from)
TRANSITIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    S.ACCEPTED: ("kitchen.update_status", (S.PLACED,)),
    S.PREPARING: ("kitchen.update_status", (S.PLACED, S.ACCEPTED)),
    S.SERVED: ("orders.mark_served", (S.READY,)),
    # Only for outlets without a kitchen display (O17); otherwise READY comes from tickets.
    S.READY: ("orders.mark_served", ()),
}
NO_DISPLAY_FROM = (S.PLACED, S.ACCEPTED, S.PREPARING)


def transition_permission(to: str) -> str:
    if to not in TRANSITIONS:
        raise _invalid(f"Orders can't be moved to {to} this way.")
    return TRANSITIONS[to][0]


@transaction.atomic
def transition(request: HttpRequest, public_id: Any, to: str) -> Order:
    """Accept, start, serve. Outlets with ``kitchen_display_enabled`` off (paper KOT only,
    edge case O17) may also mark an order READY, and serve straight from PLACED."""
    order = lock_order(public_id)
    _permission, sources = TRANSITIONS[to]
    no_display = not _settings(order.outlet).kitchen_display_enabled
    if no_display and to in (S.READY, S.SERVED):
        sources = (*NO_DISPLAY_FROM, *sources) if to == S.SERVED else NO_DISPLAY_FROM
    if order.status not in sources:
        hint = (
            " Ready is set by the kitchen tickets."
            if to == S.READY
            else " Wait until the kitchen marks it ready."
            if to == S.SERVED and order.status in NO_DISPLAY_FROM
            else ""
        )
        raise _invalid(
            f"Can't move an order from {order.get_status_display()} to {S(to).label}.{hint}",
            current_status=order.status,
        )
    if to == S.SERVED and order.order_type != OrderType.DINE_IN:
        raise _invalid("Takeaway and delivery orders are handed over and paid, not served.")
    now = timezone.now()
    if no_display and to in (S.READY, S.SERVED):
        open_tickets = order.tickets.exclude(status=KitchenTicket.Status.DONE)
        open_tickets.filter(kind=KitchenTicket.Kind.CANCEL).update(
            status=KitchenTicket.Status.DONE, done_at=now
        )
        if to == S.READY:
            open_tickets.filter(kind=KitchenTicket.Kind.NEW).update(
                status=KitchenTicket.Status.READY, ready_at=now
            )
        else:
            open_tickets.filter(kind=KitchenTicket.Kind.NEW).update(
                status=KitchenTicket.Status.DONE, done_at=now
            )
    _set_status(order, to, actor_user_id=_user_id(request), now=now)
    if no_display and to in (S.READY, S.SERVED):
        consumption.after_ready(order, now=now)
    return order


# --- cancel and void ---------------------------------------------------------------------


def cancel_approval_code(request: HttpRequest, order: Order) -> str | None:
    """Which permission the cancellation needs a PIN for, or None if the user may cancel
    outright. Build plan §9.4: drafts by their creator or a manager; placed orders by a
    manager, or by front staff within ``cashier_cancel_window_min`` of placing."""
    access = _access(request)
    if access is None:
        raise ApiError(ErrorCode.NOT_AUTHENTICATED, "Please log in.")
    if access.has(CANCEL_AFTER_KOT):
        return None
    if order.status == S.DRAFT:
        if order.created_by_id == access.user_id and access.has("orders.create"):
            return None
        raise _denied(CANCEL_AFTER_KOT)
    if order.status in (S.PLACED, S.ACCEPTED):
        window = timedelta(minutes=_settings(order.outlet).cashier_cancel_window_min)
        within = order.placed_at is not None and timezone.now() - order.placed_at <= window
        if within and access.has(CANCEL_BEFORE_KOT):
            return None
        return CANCEL_AFTER_KOT
    raise _invalid(
        "The kitchen has started this order. Void it instead (needs a manager).",
        current_status=order.status,
    )


def _cancel_lines(
    order: Order,
    lines: list[OrderItem],
    *,
    user_id: int | None,
    approval: Approval | None,
    reason: str,
    food_made: bool | None,
    now: datetime,
) -> list[KitchenTicket]:
    """Mark lines cancelled; send a CANCEL ticket to each station that had any of them
    on a ticket it hasn't finished (build plan §9.5)."""
    if not lines:
        return []
    approver = approval.approver_user_id if approval else None
    OrderItem.objects.filter(pk__in=[line.pk for line in lines]).update(
        status=OrderItem.Status.CANCELLED,
        cancel_reason=reason,
        food_made=food_made,
        cancelled_by_id=user_id,
        approved_by_id=approver,
        cancelled_at=now,
    )
    sent = [line for line in lines if line.kot_id is not None]
    by_station: dict[int, list[OrderItem]] = defaultdict(list)
    for line in sent:
        by_station[line.station_id].append(line)
    last = order.tickets.aggregate(n=Max("kot_no"))["n"] or 0
    tickets = []
    for station_id, station_lines in sorted(by_station.items()):
        last += 1
        ticket = KitchenTicket.objects.create(
            order=order,
            outlet_id=order.outlet_id,
            station_id=station_id,
            kot_no=last,
            kind=KitchenTicket.Kind.CANCEL,
            created_by_id=user_id,
        )
        KitchenTicketLine.objects.bulk_create(
            [
                KitchenTicketLine(
                    ticket=ticket,
                    order_item=line,
                    quantity=line.quantity,
                    name_snapshot=line.name_snapshot,
                    variant_snapshot=line.variant_snapshot,
                    modifiers_snapshot=line.modifiers_snapshot,
                    notes=line.notes,
                )
                for line in station_lines
            ]
        )
        tickets.append(ticket)
    consumption.after_cancel(
        order,
        lines,
        food_made=food_made,
        user_id=user_id,
        approver_user_id=approver,
        reason=reason,
        now=now,
    )
    return tickets


@transaction.atomic
def cancel_order(
    request: HttpRequest,
    public_id: Any,
    *,
    reason: str,
    approval: Approval | None,
    expected_status: str,
) -> Order:
    order = lock_order(public_id)
    if order.status != expected_status:
        raise ApiError(
            ErrorCode.CONCURRENT_UPDATE,
            "The order changed while you were cancelling it. Look again and retry.",
            details={"current_status": order.status},
        )
    if order.status not in (S.DRAFT, S.PLACED, S.ACCEPTED):
        raise _invalid("Only orders the kitchen hasn't started can be cancelled.")
    _ensure_not_billed(order)
    if order.status != S.DRAFT and not reason.strip():
        raise field_error("reason", "Say why the order is cancelled.")
    now = timezone.now()
    user_id = _user_id(request)
    lines = list(order.items.filter(status=OrderItem.Status.ACTIVE))
    _cancel_lines(
        order,
        lines,
        user_id=user_id,
        approval=approval,
        reason=reason.strip(),
        food_made=False,
        now=now,
    )
    order.tickets.filter(kind=KitchenTicket.Kind.NEW, status=KitchenTicket.Status.NEW).update(
        status=KitchenTicket.Status.DONE, done_at=now
    )
    previous = order.status
    _set_status(
        order,
        S.CANCELLED,
        actor_user_id=user_id,
        approver_user_id=approval.approver_user_id if approval else None,
        reason=reason.strip(),
        now=now,
    )
    if previous != S.DRAFT:
        record_event(
            actions.ORDER_CANCELLED,
            request=request,
            approver_user_id=approval.approver_user_id if approval else None,
            outlet_id=order.outlet_id,
            target_type="order",
            target_id=order.public_id,
            data={"order_no": order.order_no, "from": previous, "reason": reason.strip()},
        )
    return order


@transaction.atomic
def void_order(
    request: HttpRequest,
    public_id: Any,
    *,
    reason: str,
    food_made: bool,
    approval: Approval,
) -> Order:
    """PREPARING / READY / SERVED -> VOIDED, e.g. a walk-out (O14). Tickets the kitchen is
    still working on get a CANCEL ticket. A billed order is refused: void its bill first
    (billing, Sprint 4.4)."""
    order = lock_order(public_id)
    if order.status not in (S.PREPARING, S.READY, S.SERVED):
        raise _invalid(
            "Only orders the kitchen has started can be voided; cancel the others.",
            current_status=order.status,
        )
    _ensure_not_billed(order)
    if not reason.strip():
        raise field_error("reason", "Say why the order is voided.")
    now = timezone.now()
    user_id = _user_id(request)
    working = {
        t.pk
        for t in order.tickets.filter(
            kind=KitchenTicket.Kind.NEW,
            status__in=[KitchenTicket.Status.NEW, KitchenTicket.Status.PREPARING],
        )
    }
    lines = list(order.items.filter(status=OrderItem.Status.ACTIVE))
    for line in lines:
        if line.kot_id not in working:
            line.kot_id = None  # finished tickets need no CANCEL slip
    _cancel_lines(
        order,
        lines,
        user_id=user_id,
        approval=approval,
        reason=reason.strip(),
        food_made=food_made,
        now=now,
    )
    order.tickets.filter(pk__in=working).update(status=KitchenTicket.Status.DONE, done_at=now)
    previous = order.status
    _set_status(
        order,
        S.VOIDED,
        actor_user_id=user_id,
        approver_user_id=approval.approver_user_id,
        reason=reason.strip(),
        now=now,
    )
    record_event(
        actions.ORDER_VOIDED,
        request=request,
        approver_user_id=approval.approver_user_id,
        outlet_id=order.outlet_id,
        target_type="order",
        target_id=order.public_id,
        data={
            "order_no": order.order_no,
            "from": previous,
            "reason": reason.strip(),
            "food_made": food_made,
            "subtotal": str(
                sum((round_money(line.unit_price * line.quantity) for line in lines), ZERO)
            ),
        },
    )
    return order


def item_cancel_code(order: Order, line: OrderItem) -> str | None:
    """The permission a line cancellation must be authorised for: after KOT it may need a
    manager's PIN (O8, O9); before KOT it is a plain removal (O7)."""
    return CANCEL_AFTER_KOT if line.is_sent else None


@transaction.atomic
def cancel_item(
    request: HttpRequest,
    order_id: Any,
    item_id: Any,
    *,
    quantity: Decimal | None,
    reason: str,
    food_made: bool,
    approval: Approval | None,
) -> Order:
    """Cancel a whole line, or part of it (3 naan -> 2 makes a CANCEL ticket for 1; the
    sent line is never edited: it is split, O18). If nothing active is left, the order
    is cancelled (before cooking) or voided (after), edge case O10."""
    order = lock_order(order_id)
    if not order.is_open:
        raise _invalid("This order is finished.")
    _ensure_not_billed(order)
    line = order.items.select_for_update().filter(public_id=item_id).first()
    if line is None or line.status != OrderItem.Status.ACTIVE:
        raise ApiError(ErrorCode.NOT_FOUND, "That line isn't on this order.")
    if line.is_sent and approval is None:
        raise ApiError(ErrorCode.CONCURRENT_UPDATE, "The line was just sent. Try again.")
    access = _access(request)
    if not line.is_sent:
        if order.status != S.DRAFT and access and not access.has(CANCEL_BEFORE_KOT):
            raise _denied(CANCEL_BEFORE_KOT)
        line.delete()  # O7: never reached the kitchen
        _bump(order)
        return order
    if not reason.strip():
        raise field_error("reason", "Say why the item is cancelled.")
    qty = (
        Decimal(line.quantity)
        if quantity is None
        else pricing.check_quantity(line.menu_item, quantity)
    )
    if qty > Decimal(line.quantity):
        raise field_error("quantity", f"Only {line.quantity} on the order.")
    now = timezone.now()
    user_id = access.user_id if access else None
    target = line
    if qty < Decimal(line.quantity):
        line.quantity = Decimal(line.quantity) - qty
        line.save(update_fields=["quantity"])
        target = OrderItem.objects.get(pk=line.pk)
        target.pk = None
        target.public_id = OrderItem._meta.get_field("public_id").get_default()
        target.quantity = qty
        target.split_from = line
        target.save()
    _cancel_lines(
        order,
        [target],
        user_id=user_id,
        approval=approval,
        reason=reason.strip(),
        food_made=food_made,
        now=now,
    )
    record_event(
        actions.ORDER_ITEM_CANCELLED,
        request=request,
        approver_user_id=approval.approver_user_id if approval else None,
        outlet_id=order.outlet_id,
        target_type="order",
        target_id=order.public_id,
        data={
            "order_no": order.order_no,
            "item": line.name_snapshot,
            "quantity": str(qty),
            "reason": reason.strip(),
            "food_made": food_made,
            "amount": str(round_money(Decimal(line.unit_price) * qty)),
        },
    )
    if not order.items.filter(status=OrderItem.Status.ACTIVE).exists():  # O10
        to = S.CANCELLED if order.status in (S.PLACED, S.ACCEPTED) else S.VOIDED
        _set_status(
            order,
            to,
            actor_user_id=user_id,
            approver_user_id=approval.approver_user_id if approval else None,
            reason=f"All items cancelled: {reason.strip()}",
            now=now,
        )
    else:
        _bump(order)
        refresh_ready(order, now)
    return order


# --- hold, move ---------------------------------------------------------------------------


@transaction.atomic
def set_hold(request: HttpRequest, public_id: Any, hold: bool) -> Order:
    """Park an order or bring it back (§9.6). Never cancels anything or frees a table."""
    order = lock_order(public_id)
    if not order.is_open:
        raise _invalid("This order is finished.")
    if order.is_on_hold == hold:
        raise _invalid("The order is already on hold." if hold else "The order isn't on hold.")
    order.is_on_hold = hold
    _bump(order, "is_on_hold")
    return order


@transaction.atomic
def move_table(request: HttpRequest, public_id: Any, table_id: Any) -> Order:
    """Move an open dine-in order to a free table (§9.7). Occupied target: 409 (O13)."""
    order = lock_order(public_id)
    if not order.is_open or order.order_type != OrderType.DINE_IN:
        raise _invalid("Only open dine-in orders can change table.")
    table = _table_for(order.outlet, table_id)
    if table is None:  # pragma: no cover - table_id is required by the serializer
        raise field_error("table", "Choose a table.")
    if table.pk == order.table_id:
        raise _invalid("The order is already at this table.")
    RestaurantTable.objects.select_for_update().filter(pk=table.pk).first()
    if problem := _occupied(table, exclude=order):
        raise problem
    before = order.table.code if order.table else None
    order.table = table
    try:
        with transaction.atomic():
            _bump(order, "table")
    except IntegrityError:
        raise _occupied(table, exclude=order) or _invalid("That table was just taken.") from None
    record_event(
        actions.ORDER_TABLE_MOVED,
        request=request,
        outlet_id=order.outlet_id,
        target_type="order",
        target_id=order.public_id,
        before={"table": before},
        after={"table": table.code},
        data={"order_no": order.order_no},
    )
    return order


# --- tables -------------------------------------------------------------------------------


def open_orders_by_table(outlet: Outlet) -> dict[int, Order]:
    orders = (
        Order.objects.filter(outlet=outlet, table__isnull=False)
        .exclude(status__in=TERMINAL)
        .prefetch_related("items", "invoices")
    )
    return {o.table_id: o for o in orders if o.table_id is not None}


def table_state(order: Order | None) -> str:
    """FREE / OCCUPIED / BILL_PRINTED (a bill issued and not fully paid), worked out from
    the open order and its invoices (§9.7). Use with ``open_orders_by_table``, which
    prefetches the invoices."""
    if order is None:
        return "FREE"
    if any(invoice.status in UNPAID_STATUSES for invoice in order.invoices.all()):
        return "BILL_PRINTED"
    return "OCCUPIED"


def open_orders_filter() -> Q:
    return ~Q(status__in=TERMINAL)
