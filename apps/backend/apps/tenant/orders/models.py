"""Orders, order lines and kitchen tickets (tenant schema). Build plan §9, PRD §11.

- ``Order``: one customer order at one outlet. Its ``public_id`` is made by the POS
  (a UUID), so a retried "create" can't make a second order (build plan §6.9). It gets
  its business date when created and its number (1, 2, 3... per outlet per business
  date) only when placed, so abandoned drafts leave no gaps.
- ``OrderItem``: one line. Name, price and modifiers are copied ("snapshot") when the
  line is added, so later menu changes never alter an order (M3). A line that has gone
  to the kitchen is never edited: cancelling part of it splits it (O18).
- ``OrderStatusEvent``: every status change, who did it and who approved it.
- ``OrderNumberSequence``: the next order number for an outlet and business date,
  locked while a number is taken.
- ``KitchenTicket`` / ``KitchenTicketLine``: a KOT for one station. Sent tickets are
  never changed; extra items make a new NEW ticket, cancellations a CANCEL ticket.

An order is READY when every live kitchen ticket is ready: it is worked out from the
tickets, never set by hand (build plan §9.4).
"""

from __future__ import annotations

import uuid

from django.db import models
from django.db.models import Q

from common.money import MoneyField, QuantityField

NOTE_MAX = 200  # per line (O20)
ORDER_NOTE_MAX = 500  # per order


class OrderType(models.TextChoices):
    DINE_IN = "DINE_IN", "Dine-in"
    TAKEAWAY = "TAKEAWAY", "Takeaway"
    DELIVERY = "DELIVERY", "Delivery"


class OrderSource(models.TextChoices):
    POS = "POS", "POS"
    WAITER_APP = "WAITER_APP", "Waiter app"
    QR = "QR", "QR"
    ZOMATO = "ZOMATO", "Zomato"
    SWIGGY = "SWIGGY", "Swiggy"
    OTHER = "OTHER", "Other"


class OrderStatus(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    PLACED = "PLACED", "Placed"
    ACCEPTED = "ACCEPTED", "Accepted"
    PREPARING = "PREPARING", "Preparing"
    READY = "READY", "Ready"
    SERVED = "SERVED", "Served"
    CLOSED = "CLOSED", "Closed"
    CANCELLED = "CANCELLED", "Cancelled"
    VOIDED = "VOIDED", "Voided"


TERMINAL = (OrderStatus.CLOSED, OrderStatus.CANCELLED, OrderStatus.VOIDED)
# Sent to the kitchen and not finished: items can still be added, tickets still move.
IN_KITCHEN = (
    OrderStatus.PLACED,
    OrderStatus.ACCEPTED,
    OrderStatus.PREPARING,
    OrderStatus.READY,
    OrderStatus.SERVED,
)


class Order(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True)  # sent by the POS
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="orders")
    business_date = models.DateField()
    order_no = models.PositiveIntegerField(null=True, blank=True)  # given when placed
    order_type = models.CharField(max_length=10, choices=OrderType.choices)
    order_source = models.CharField(
        max_length=12, choices=OrderSource.choices, default=OrderSource.POS
    )
    source_ref = models.CharField(max_length=64, blank=True)  # aggregator order id (later)
    table = models.ForeignKey(
        "outlets.RestaurantTable",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="orders",
    )
    guests = models.PositiveSmallIntegerField(null=True, blank=True)
    customer_name = models.CharField(max_length=120, blank=True)
    customer_phone = models.CharField(max_length=20, blank=True)
    delivery_address = models.CharField(max_length=300, blank=True)
    notes = models.CharField(max_length=ORDER_NOTE_MAX, blank=True)
    status = models.CharField(max_length=10, choices=OrderStatus.choices, default=OrderStatus.DRAFT)
    is_on_hold = models.BooleanField(default=False)
    waiter_user_id = models.BigIntegerField(null=True, blank=True)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    device_id = models.UUIDField(null=True, blank=True)
    # Stock consumption trigger in force when the order was placed (inventory, edge
    # case I5): PLACED or READY; blank = not placed yet.
    consumption_trigger_snapshot = models.CharField(max_length=10, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)
    placed_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    preparing_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    served_at = models.DateTimeField(null=True, blank=True)  # first serve; kept on re-entry
    closed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["outlet", "business_date", "order_no"],
                condition=Q(order_no__isnull=False),
                name="orders_unique_number_per_day",
            ),
            # Edge case O1: at most one open order per table.
            models.UniqueConstraint(
                fields=["table"],
                condition=Q(table__isnull=False) & ~Q(status__in=["CLOSED", "CANCELLED", "VOIDED"]),
                name="orders_one_open_order_per_table",
            ),
            # Edge case O25: an aggregator order is imported once.
            models.UniqueConstraint(
                fields=["order_source", "source_ref"],
                condition=~Q(source_ref=""),
                name="orders_unique_source_ref",
            ),
        ]
        indexes = [
            models.Index(fields=["outlet", "status"]),
            models.Index(fields=["outlet", "business_date"]),
        ]

    def __str__(self) -> str:
        return f"Order {self.order_no or 'draft'} ({self.public_id})"

    @property
    def is_open(self) -> bool:
        return self.status not in TERMINAL


class OrderItem(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        CANCELLED = "CANCELLED", "Cancelled"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    menu_item = models.ForeignKey("menu.MenuItem", on_delete=models.PROTECT, related_name="+")
    variant = models.ForeignKey(
        "menu.MenuItemVariant", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    name_snapshot = models.CharField(max_length=120)
    short_code_snapshot = models.CharField(max_length=12, blank=True)
    variant_snapshot = models.CharField(max_length=60, blank=True)
    food_type_snapshot = models.CharField(max_length=10, blank=True)
    # [{"id": <option public_id>, "group": "Spice level", "name": "Medium", "delta": "0.00"}]
    modifiers_snapshot = models.JSONField(default=list, blank=True)
    unit_price = MoneyField()  # variant or base (or outlet price) + modifier deltas
    quantity = QuantityField()
    line_discount = MoneyField(default=0)  # Sprint 4
    tax_category = models.ForeignKey(
        "restaurant.TaxCategory", on_delete=models.PROTECT, related_name="+"
    )  # for the bill (Sprint 4)
    hsn_sac_snapshot = models.CharField(max_length=8, blank=True)
    notes = models.CharField(max_length=NOTE_MAX, blank=True)
    station = models.ForeignKey(
        "outlets.KitchenStation", on_delete=models.PROTECT, related_name="+"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    kot = models.ForeignKey(
        "KitchenTicket", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )  # the NEW ticket it went to the kitchen on; NULL = not sent yet
    # The line this one was split from when part of a sent line was cancelled (O18).
    split_from = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cancel_reason = models.CharField(max_length=200, blank=True)
    food_made = models.BooleanField(null=True, blank=True)  # set when cancelled after KOT
    # Inventory (Sprint 5): when its stock was posted (once per line), and whether a
    # recipe was found for it (recipe coverage).
    stock_posted_at = models.DateTimeField(null=True, blank=True)
    stock_has_recipe = models.BooleanField(null=True, blank=True)
    cancelled_by_id = models.BigIntegerField(null=True, blank=True)
    approved_by_id = models.BigIntegerField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order_id", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="orders_item_qty_gt_0"),
            models.CheckConstraint(condition=Q(unit_price__gte=0), name="orders_item_price_gte_0"),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} x {self.name_snapshot}"

    @property
    def is_sent(self) -> bool:
        return self.kot_id is not None


class OrderStatusEvent(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="status_events")
    from_status = models.CharField(max_length=10, choices=OrderStatus.choices)
    to_status = models.CharField(max_length=10, choices=OrderStatus.choices)
    actor_user_id = models.BigIntegerField(null=True, blank=True)  # NULL = the system
    approver_user_id = models.BigIntegerField(null=True, blank=True)
    reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order_id", "created_at", "id"]

    def __str__(self) -> str:
        return f"{self.from_status} -> {self.to_status}"


class OrderNumberSequence(models.Model):
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    business_date = models.DateField()
    next_number = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["outlet", "business_date"], name="orders_sequence_unique_day"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.outlet_id} {self.business_date}: next {self.next_number}"


class KitchenTicket(models.Model):
    class Kind(models.TextChoices):
        NEW = "NEW", "New"
        CANCEL = "CANCEL", "Cancel"

    class Status(models.TextChoices):
        NEW = "NEW", "New"
        PREPARING = "PREPARING", "Preparing"
        READY = "READY", "Ready"
        DONE = "DONE", "Done"  # bumped off the screen / acknowledged

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="tickets")
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    station = models.ForeignKey(
        "outlets.KitchenStation", on_delete=models.PROTECT, related_name="tickets"
    )
    kot_no = models.PositiveSmallIntegerField()  # 1, 2, 3... per order
    kind = models.CharField(max_length=6, choices=Kind.choices, default=Kind.NEW)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW)
    printed_count = models.PositiveSmallIntegerField(default=0)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    preparing_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["order", "kot_no"], name="orders_ticket_unique_kot_no"),
        ]
        indexes = [models.Index(fields=["outlet", "status", "created_at"])]

    def __str__(self) -> str:
        return f"KOT {self.kot_no} ({self.kind}) of order {self.order_id}"


# The moves staff may ask for (POST kitchen/tickets/{id}/status); NEW is never a target.
TICKET_STATUS_TARGETS = [
    (KitchenTicket.Status.PREPARING.value, KitchenTicket.Status.PREPARING.label),
    (KitchenTicket.Status.READY.value, KitchenTicket.Status.READY.label),
    (KitchenTicket.Status.DONE.value, KitchenTicket.Status.DONE.label),
]


class KitchenTicketLine(models.Model):
    ticket = models.ForeignKey(KitchenTicket, on_delete=models.CASCADE, related_name="lines")
    order_item = models.ForeignKey(OrderItem, on_delete=models.PROTECT, related_name="+")
    quantity = QuantityField()
    name_snapshot = models.CharField(max_length=120)
    variant_snapshot = models.CharField(max_length=60, blank=True)
    modifiers_snapshot = models.JSONField(default=list, blank=True)
    notes = models.CharField(max_length=NOTE_MAX, blank=True)

    class Meta:
        ordering = ["ticket_id", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="orders_ticket_line_qty_gt_0"),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} x {self.name_snapshot}"
