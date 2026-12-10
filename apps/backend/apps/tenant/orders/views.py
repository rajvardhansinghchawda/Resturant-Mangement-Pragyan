"""Orders, tables and kitchen endpoints (build plan §9.8).

    GET   /api/v1/orders/?outlet=&status=&type=&table=&business_date=&on_hold=&search=
                                                     orders.view   (paginated, newest first)
    POST  /api/v1/orders/                            orders.create (draft; POS sends public_id)
    GET   /api/v1/orders/{id}/                       orders.view
    PATCH /api/v1/orders/{id}/                       orders.create (guests, customer, notes)
    POST  /api/v1/orders/{id}/items/                 orders.create (add / update / remove lines;
                                                                    Idempotency-Key once placed)
    POST  /api/v1/orders/{id}/items/{item_id}/cancel  cancel rules (PIN after KOT) [key]
    POST  /api/v1/orders/{id}/place                  orders.send_kot                   [key]
    POST  /api/v1/orders/{id}/send-kot               orders.send_kot                   [key]
    POST  /api/v1/orders/{id}/transition             accept/start: kitchen.update_status;
                                                     serve/ready: orders.mark_served
    POST  /api/v1/orders/{id}/cancel                 cancel rules (window, PIN)         [key]
    POST  /api/v1/orders/{id}/void                   orders.cancel_after_kot, or request + PIN [key]
    POST  /api/v1/orders/{id}/hold | /resume         orders.create
    POST  /api/v1/orders/{id}/move-table             orders.create
    GET   /api/v1/floor/?outlet=                     orders.view   (tables with their state)
    GET   /api/v1/kitchen/tickets/?outlet=&station=&status=   kitchen.view (oldest first)
    POST  /api/v1/kitchen/tickets/{id}/status        kitchen.update_status
    POST  /api/v1/kitchen/tickets/{id}/print         orders.send_kot or kitchen.view (REPRINT
                                                     after the first; audited)

[key] = needs an ``Idempotency-Key`` header (build plan §6.2). Every order and ticket is
checked against the outlets the user works in (edge case O23).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import Prefetch, QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from apps.shared.identity.selectors import users_by_id
from apps.tenant.access.approvals import approve_with_pin, authorize
from apps.tenant.billing.models import LIVE_STATUSES, InvoiceStatus
from apps.tenant.idempotency.decorators import idempotent
from apps.tenant.inventory.consumption import StockOverride
from apps.tenant.orders import services
from apps.tenant.orders.models import (
    NOTE_MAX,
    ORDER_NOTE_MAX,
    TERMINAL,
    TICKET_STATUS_TARGETS,
    KitchenTicket,
    KitchenTicketLine,
    Order,
    OrderItem,
    OrderSource,
    OrderStatus,
    OrderType,
)
from apps.tenant.outlets.models import Area, RestaurantTable
from apps.tenant.outlets.views import outlet_for
from common.errors import ApiError, ErrorCode
from common.money import round_money
from common.pagination import StandardPagination
from common.permissions import (
    HasPermission,
    IsTenantMember,
    check_outlet,
    filter_by_outlets,
    require_access,
    require_permission,
)

CANCEL_GATE = ("orders.cancel_before_kot", "orders.cancel_after_kot")
VOID_GATE = ("orders.cancel_after_kot", "orders.cancel_after_kot.request")


# --- Output ------------------------------------------------------------------------------


class ModifierChoiceSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)
    group = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    delta = serializers.CharField(read_only=True)


class OrderItemSerializer(serializers.ModelSerializer):
    menu_item = serializers.UUIDField(source="menu_item.public_id", read_only=True)
    variant = serializers.SerializerMethodField()
    name = serializers.CharField(source="name_snapshot", read_only=True)
    short_code = serializers.CharField(source="short_code_snapshot", read_only=True)
    variant_name = serializers.CharField(source="variant_snapshot", read_only=True)
    food_type = serializers.CharField(source="food_type_snapshot", read_only=True)
    modifiers = ModifierChoiceSerializer(source="modifiers_snapshot", many=True, read_only=True)
    amount = serializers.SerializerMethodField()
    station = serializers.UUIDField(source="station.public_id", read_only=True)
    station_name = serializers.CharField(source="station.name", read_only=True)
    sent = serializers.BooleanField(source="is_sent", read_only=True)
    kot_no = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = [
            "public_id",
            "menu_item",
            "variant",
            "name",
            "short_code",
            "variant_name",
            "food_type",
            "modifiers",
            "unit_price",
            "quantity",
            "amount",
            "notes",
            "station",
            "station_name",
            "status",
            "sent",
            "kot_no",
            "cancel_reason",
            "food_made",
            "created_at",
        ]
        read_only_fields = fields

    def get_variant(self, obj: OrderItem) -> UUID | None:
        return obj.variant.public_id if obj.variant_id and obj.variant else None

    def get_amount(self, obj: OrderItem) -> str:
        return str(round_money(Decimal(obj.unit_price) * Decimal(obj.quantity)))

    def get_kot_no(self, obj: OrderItem) -> int | None:
        return obj.kot.kot_no if obj.kot_id and obj.kot else None


class TicketSummarySerializer(serializers.ModelSerializer):
    station_name = serializers.CharField(source="station.name", read_only=True)

    class Meta:
        model = KitchenTicket
        fields = ["public_id", "kot_no", "kind", "status", "station_name", "created_at"]
        read_only_fields = fields


class OrderInvoiceSerializer(serializers.Serializer):
    """The order's live bill, if any (the full invoice is at /invoices/{id}/)."""

    public_id = serializers.UUIDField(read_only=True)
    invoice_no = serializers.CharField(read_only=True)
    status = serializers.ChoiceField(choices=InvoiceStatus.choices, read_only=True)
    grand_total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    amount_due = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)


class OrderSummarySerializer(serializers.ModelSerializer):
    outlet = serializers.UUIDField(source="outlet.public_id", read_only=True)
    table = serializers.SerializerMethodField()
    table_code = serializers.SerializerMethodField()
    subtotal = serializers.SerializerMethodField()
    item_count = serializers.SerializerMethodField()
    created_by_name = serializers.SerializerMethodField()
    invoice = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "public_id",
            "outlet",
            "business_date",
            "order_no",
            "order_type",
            "order_source",
            "table",
            "table_code",
            "guests",
            "customer_name",
            "customer_phone",
            "delivery_address",
            "notes",
            "status",
            "is_on_hold",
            "cancel_reason",
            "created_by_name",
            "subtotal",
            "item_count",
            "invoice",
            "placed_at",
            "accepted_at",
            "preparing_at",
            "ready_at",
            "served_at",
            "closed_at",
            "cancelled_at",
            "voided_at",
            "created_at",
            "version",
        ]
        read_only_fields = fields

    def get_table(self, obj: Order) -> UUID | None:
        return obj.table.public_id if obj.table_id and obj.table else None

    def get_table_code(self, obj: Order) -> str | None:
        return obj.table.code if obj.table_id and obj.table else None

    def get_subtotal(self, obj: Order) -> str:
        return str(services.order_subtotal(obj))

    def get_item_count(self, obj: Order) -> int:
        return sum(1 for line in obj.items.all() if line.status == OrderItem.Status.ACTIVE)

    @extend_schema_field(OrderInvoiceSerializer(allow_null=True))
    def get_invoice(self, obj: Order) -> dict[str, Any] | None:
        live = [i for i in obj.invoices.all() if i.status in LIVE_STATUSES]
        return OrderInvoiceSerializer(live[0]).data if live else None

    def get_created_by_name(self, obj: Order) -> str:
        users = self.context.get("users", {})
        user = users.get(obj.created_by_id)
        return str(user["full_name"] or user["email"]) if user else ""


class OrderSerializer(OrderSummarySerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    tickets = TicketSummarySerializer(many=True, read_only=True)

    class Meta(OrderSummarySerializer.Meta):
        fields = [*OrderSummarySerializer.Meta.fields, "items", "tickets"]
        read_only_fields = fields


# --- Input -------------------------------------------------------------------------------


class OrderCreateSerializer(serializers.Serializer):
    public_id = serializers.UUIDField(
        required=False, help_text="Made by the POS, so a retried create can't duplicate"
    )
    outlet = serializers.UUIDField()
    order_type = serializers.ChoiceField(choices=OrderType.choices)
    order_source = serializers.ChoiceField(choices=OrderSource.choices, required=False)
    table = serializers.UUIDField(required=False, allow_null=True)
    guests = serializers.IntegerField(required=False, allow_null=True, min_value=1, max_value=99)
    customer_name = serializers.CharField(required=False, allow_blank=True, max_length=120)
    customer_phone = serializers.CharField(required=False, allow_blank=True, max_length=20)
    delivery_address = serializers.CharField(required=False, allow_blank=True, max_length=300)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=ORDER_NOTE_MAX)
    device_id = serializers.UUIDField(required=False, allow_null=True)


class OrderUpdateSerializer(serializers.Serializer):
    version = serializers.IntegerField()
    order_type = serializers.ChoiceField(choices=OrderType.choices, required=False)
    guests = serializers.IntegerField(required=False, allow_null=True, min_value=1, max_value=99)
    customer_name = serializers.CharField(required=False, allow_blank=True, max_length=120)
    customer_phone = serializers.CharField(required=False, allow_blank=True, max_length=20)
    delivery_address = serializers.CharField(required=False, allow_blank=True, max_length=300)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=ORDER_NOTE_MAX)


QTY = {"max_digits": 14, "decimal_places": 3, "min_value": Decimal("0.001")}


class LineAddSerializer(serializers.Serializer):
    menu_item = serializers.UUIDField()
    variant = serializers.UUIDField(required=False, allow_null=True)
    modifiers = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)
    quantity = serializers.DecimalField(**QTY, default=Decimal("1"))  # type: ignore[arg-type]
    notes = serializers.CharField(required=False, allow_blank=True, max_length=NOTE_MAX, default="")


class LineUpdateSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    quantity = serializers.DecimalField(**QTY, required=False)  # type: ignore[arg-type]
    notes = serializers.CharField(required=False, allow_blank=True, max_length=NOTE_MAX)


class ItemsEditSerializer(serializers.Serializer):
    version = serializers.IntegerField(required=False, allow_null=True)
    add = LineAddSerializer(many=True, required=False, default=list)
    update = LineUpdateSerializer(many=True, required=False, default=list)  # type: ignore[assignment]
    remove = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not (attrs["add"] or attrs["update"] or attrs["remove"]):
            raise serializers.ValidationError("Nothing to change.")
        return attrs


class VersionSerializer(serializers.Serializer):
    version = serializers.IntegerField(required=False, allow_null=True)


class TransitionSerializer(serializers.Serializer):
    to = serializers.ChoiceField(
        choices=[OrderStatus.ACCEPTED, OrderStatus.PREPARING, OrderStatus.READY, OrderStatus.SERVED]
    )


class ApprovalSerializer(serializers.Serializer):
    approver_id = serializers.UUIDField()
    pin = serializers.CharField(max_length=6, min_length=4, write_only=True)


class CancelSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")
    approval = ApprovalSerializer(required=False)


class VoidSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200)
    food_made = serializers.BooleanField(help_text="True: the food was cooked (stock -> wastage)")
    approval = ApprovalSerializer(required=False)


class ItemCancelSerializer(serializers.Serializer):
    quantity = serializers.DecimalField(**QTY, required=False)  # type: ignore[arg-type]
    reason = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")
    food_made = serializers.BooleanField(required=False, default=False)
    approval = ApprovalSerializer(required=False)


class MoveTableSerializer(serializers.Serializer):
    table = serializers.UUIDField()


class TicketStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=TICKET_STATUS_TARGETS)


# --- Helpers -----------------------------------------------------------------------------


def _validated(serializer: serializers.Serializer) -> dict[str, Any]:
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _orders() -> QuerySet[Order]:
    return Order.objects.select_related("outlet", "table").prefetch_related(
        "invoices",
        Prefetch(
            "items",
            queryset=OrderItem.objects.select_related(
                "menu_item", "variant", "station", "kot"
            ).order_by("id"),
        ),
        Prefetch(
            "tickets", queryset=KitchenTicket.objects.select_related("station").order_by("kot_no")
        ),
    )


def _order_for(request: Request, public_id: Any) -> Order:
    order = Order.objects.filter(public_id=public_id).only("pk", "outlet_id", "status").first()
    if order is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    check_outlet(request, order.outlet_id)
    return order


def _context(orders: list[Order]) -> dict[str, Any]:
    return {"users": users_by_id(o.created_by_id for o in orders)}


def _order_response(order: Order, status_code: int = 200) -> Response:
    fresh = _orders().get(pk=order.pk)
    return Response(OrderSerializer(fresh, context=_context([fresh])).data, status=status_code)


def _approval(data: dict[str, Any]) -> dict[str, Any] | None:
    approval = data.get("approval")
    return (
        {"approver_id": str(approval["approver_id"]), "pin": approval["pin"]} if approval else None
    )


# --- Orders ------------------------------------------------------------------------------


@extend_schema(tags=["orders"])
class OrderListView(generics.ListCreateAPIView):
    serializer_class = OrderSummarySerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": "orders.view", "post": "orders.create"}

    @extend_schema(
        parameters=[
            OpenApiParameter("outlet", str),
            OpenApiParameter(
                "status", str, description="A status, a comma list, 'open' or 'all' (default)"
            ),
            OpenApiParameter("type", str),
            OpenApiParameter("table", str),
            OpenApiParameter("business_date", str),
            OpenApiParameter("on_hold", bool),
            OpenApiParameter("search", str, description="Order number"),
        ]
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[Order]:
        if getattr(self, "swagger_fake_view", False):
            return Order.objects.none()
        qs = filter_by_outlets(
            Order.objects.select_related("outlet", "table").prefetch_related("items", "invoices"),
            self.request,
        )
        params = self.request.query_params
        if outlet := params.get("outlet"):
            qs = qs.filter(outlet=outlet_for(self.request, outlet, include_inactive=True))
        wanted = params.get("status", "all")
        if wanted == "open":
            qs = qs.exclude(status__in=TERMINAL)
        elif wanted != "all":
            statuses = [s.strip().upper() for s in wanted.split(",") if s.strip()]
            qs = qs.filter(status__in=statuses)
        if order_type := params.get("type"):
            qs = qs.filter(order_type=order_type.upper())
        if table := params.get("table"):
            qs = qs.filter(table__public_id=table)
        if day := params.get("business_date"):
            qs = qs.filter(business_date=day)
        if (hold := params.get("on_hold")) is not None:
            qs = qs.filter(is_on_hold=hold.lower() in ("1", "true", "yes"))
        if (search := params.get("search", "").strip().lstrip("#")).isdigit():
            qs = qs.filter(order_no=int(search))
        return qs.order_by("-created_at", "-id")

    def get_serializer_context(self) -> dict[str, Any]:
        context = dict(super().get_serializer_context())
        page = getattr(self, "_page_objects", None)
        if page is not None:
            context.update(_context(page))
        return context

    def paginate_queryset(self, queryset: Any) -> Any:
        page = super().paginate_queryset(queryset)
        self._page_objects = list(page) if page is not None else None
        return page

    @extend_schema(
        request=OrderCreateSerializer,
        responses={201: OrderSerializer, 200: OrderSerializer},
    )
    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(OrderCreateSerializer(data=request.data))
        outlet = outlet_for(request, data.pop("outlet"))
        order, created = services.create_order(request._request, outlet, data)
        check_outlet(request, order.outlet_id)
        return _order_response(order, status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@extend_schema(tags=["orders"])
class OrderDetailView(generics.GenericAPIView):
    serializer_class = OrderSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": "orders.view", "patch": "orders.create"}

    def get(self, request: Request, public_id: UUID) -> Response:
        return _order_response(_order_for(request, public_id))

    @extend_schema(request=OrderUpdateSerializer, responses={200: OrderSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = _validated(OrderUpdateSerializer(data=request.data))
        _order_for(request, public_id)
        version = data.pop("version")
        return _order_response(services.update_order(request._request, public_id, version, data))


def _placed(request: Request, public_id: UUID, **_: Any) -> bool:
    """Adding items needs an idempotency key once the order has gone to the kitchen."""
    order = Order.objects.filter(public_id=public_id).only("status").first()
    return order is not None and order.status != OrderStatus.DRAFT


@extend_schema(tags=["orders"])
class OrderItemsView(generics.GenericAPIView):
    serializer_class = OrderSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "orders.create"

    @extend_schema(request=ItemsEditSerializer, responses={200: OrderSerializer})
    @idempotent(required=_placed)
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(ItemsEditSerializer(data=request.data))
        _order_for(request, public_id)
        order = services.edit_items(
            request._request,
            public_id,
            data.get("version"),
            add=[
                services.LineInput(
                    menu_item=a["menu_item"],
                    quantity=a["quantity"],
                    variant=a.get("variant"),
                    modifiers=tuple(a.get("modifiers") or ()),
                    notes=a.get("notes") or "",
                )
                for a in data["add"]
            ],
            update=data["update"],
            remove=data["remove"],
        )
        return _order_response(order)


@extend_schema(tags=["orders"])
class OrderItemCancelView(generics.GenericAPIView):
    """Cancel a line, or part of it. After the KOT went out this needs
    ``orders.cancel_after_kot``, or the request permission plus a manager's PIN."""

    serializer_class = OrderSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = CANCEL_GATE

    @extend_schema(request=ItemCancelSerializer, responses={200: OrderSerializer})
    @idempotent()
    def post(self, request: Request, public_id: UUID, item_id: UUID) -> Response:
        data = _validated(ItemCancelSerializer(data=request.data))
        order = _order_for(request, public_id)
        line = OrderItem.objects.filter(public_id=item_id, order_id=order.pk).first()
        if line is None:
            raise ApiError(ErrorCode.NOT_FOUND, "That line isn't on this order.")
        approval = None
        if line.is_sent:
            approval = authorize(
                request._request,
                services.CANCEL_AFTER_KOT,
                outlet_id=order.outlet_id,
                approval=_approval(data),
            )
        result = services.cancel_item(
            request._request,
            public_id,
            item_id,
            quantity=data.get("quantity"),
            reason=data["reason"],
            food_made=data["food_made"],
            approval=approval,
        )
        return _order_response(result)


NEGATIVE_STOCK_OVERRIDE = "inventory.adjust.approve"


class SendSerializer(VersionSerializer):
    allow_negative_stock = serializers.BooleanField(
        required=False,
        default=False,
        help_text="After 409 insufficient_stock: sell anyway (manager permission or PIN)",
    )
    approval = ApprovalSerializer(required=False)


def _stock_override(request: Request, outlet_id: int, data: dict[str, Any]) -> StockOverride | None:
    if not data.get("allow_negative_stock"):
        return None
    if require_access(request).has(NEGATIVE_STOCK_OVERRIDE):
        return StockOverride(approver_user_id=None)
    approver = approve_with_pin(
        request._request,
        NEGATIVE_STOCK_OVERRIDE,
        outlet_id=outlet_id,
        approval=_approval(data),
        message="A manager must approve selling below zero stock with their PIN.",
    )
    return StockOverride(approver_user_id=approver.user_id)


def _action(
    fn_name: str, permission: str | tuple[str, ...], *, key: bool = True
) -> type[generics.GenericAPIView]:
    """Place, or send new items to the kitchen. Under the outlet's BLOCK negative-stock
    policy a sale that would take an ingredient below zero answers
    ``409 insufficient_stock``; resend with ``allow_negative_stock`` to go ahead, which
    needs ``inventory.adjust.approve`` or that person's PIN (build plan §12.7)."""

    @extend_schema(tags=["orders"], request=SendSerializer, responses={200: OrderSerializer})
    class _View(generics.GenericAPIView):
        serializer_class = OrderSerializer
        permission_classes = [IsTenantMember, HasPermission]
        required_permission = permission

        @idempotent(required=key)
        def post(self, request: Request, public_id: UUID) -> Response:
            data = _validated(SendSerializer(data=request.data or {}))
            order = _order_for(request, public_id)
            override = _stock_override(request, order.outlet_id, data)
            fn = getattr(services, fn_name)
            if fn_name == "place_order":
                return _order_response(
                    fn(request._request, public_id, data.get("version"), stock_override=override)
                )
            return _order_response(fn(request._request, public_id, stock_override=override))

    _View.__name__ = _View.__qualname__ = f"{fn_name.title().replace('_', '')}View"
    return _View


PlaceOrderView = _action("place_order", "orders.send_kot")
SendKotView = _action("send_kot", "orders.send_kot")


@extend_schema(tags=["orders"])
class OrderTransitionView(generics.GenericAPIView):
    """Accept or start (kitchen), serve (front of house). READY is set by the tickets,
    except at outlets that work without a kitchen display (edge case O17)."""

    serializer_class = OrderSerializer
    permission_classes = [IsTenantMember, HasPermission]

    @extend_schema(request=TransitionSerializer, responses={200: OrderSerializer})
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(TransitionSerializer(data=request.data))
        require_permission(request, services.transition_permission(data["to"]))
        _order_for(request, public_id)
        return _order_response(services.transition(request._request, public_id, data["to"]))


@extend_schema(tags=["orders"])
class OrderCancelView(generics.GenericAPIView):
    """Cancel before the kitchen starts. Drafts: their creator or a manager. Placed:
    a manager, front staff within the cancel window, or anyone else with a PIN."""

    serializer_class = OrderSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = CANCEL_GATE

    @extend_schema(request=CancelSerializer, responses={200: OrderSerializer})
    @idempotent()
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(CancelSerializer(data=request.data))
        order = _order_for(request, public_id)
        order = Order.objects.select_related("outlet").get(pk=order.pk)
        code = services.cancel_approval_code(request._request, order)
        approval = (
            authorize(request._request, code, outlet_id=order.outlet_id, approval=_approval(data))
            if code
            else None
        )
        result = services.cancel_order(
            request._request,
            public_id,
            reason=data["reason"],
            approval=approval,
            expected_status=order.status,
        )
        return _order_response(result)


@extend_schema(tags=["orders"])
class OrderVoidView(generics.GenericAPIView):
    """Void an order the kitchen has started (walk-out, complaint). Manager, or the
    request permission plus a manager's PIN."""

    serializer_class = OrderSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = VOID_GATE

    @extend_schema(request=VoidSerializer, responses={200: OrderSerializer})
    @idempotent()
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(VoidSerializer(data=request.data))
        order = _order_for(request, public_id)
        approval = authorize(
            request._request,
            services.CANCEL_AFTER_KOT,
            outlet_id=order.outlet_id,
            approval=_approval(data),
        )
        result = services.void_order(
            request._request,
            public_id,
            reason=data["reason"],
            food_made=data["food_made"],
            approval=approval,
        )
        return _order_response(result)


def _hold_view(hold: bool) -> type[generics.GenericAPIView]:
    @extend_schema(tags=["orders"], request=None, responses={200: OrderSerializer})
    class _View(generics.GenericAPIView):
        serializer_class = OrderSerializer
        permission_classes = [IsTenantMember, HasPermission]
        required_permission = "orders.create"

        def post(self, request: Request, public_id: UUID) -> Response:
            _order_for(request, public_id)
            return _order_response(services.set_hold(request._request, public_id, hold))

    _View.__name__ = _View.__qualname__ = "OrderHoldView" if hold else "OrderResumeView"
    return _View


OrderHoldView = _hold_view(True)
OrderResumeView = _hold_view(False)


@extend_schema(tags=["orders"])
class OrderMoveTableView(generics.GenericAPIView):
    serializer_class = OrderSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "orders.create"

    @extend_schema(request=MoveTableSerializer, responses={200: OrderSerializer})
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(MoveTableSerializer(data=request.data))
        _order_for(request, public_id)
        return _order_response(services.move_table(request._request, public_id, data["table"]))


# --- Floor (table states) ----------------------------------------------------------------


class FloorOrderSerializer(serializers.Serializer):
    public_id = serializers.UUIDField(read_only=True)
    order_no = serializers.IntegerField(read_only=True, allow_null=True)
    status = serializers.CharField(read_only=True)
    is_on_hold = serializers.BooleanField(read_only=True)
    guests = serializers.IntegerField(read_only=True, allow_null=True)
    subtotal = serializers.CharField(read_only=True)
    opened_at = serializers.DateTimeField(read_only=True)


class FloorTableSerializer(serializers.Serializer):
    public_id = serializers.UUIDField(read_only=True)
    code = serializers.CharField(read_only=True)
    seats = serializers.IntegerField(read_only=True)
    state = serializers.ChoiceField(choices=["FREE", "OCCUPIED", "BILL_PRINTED"], read_only=True)
    order = FloorOrderSerializer(read_only=True, allow_null=True)


class FloorAreaSerializer(serializers.Serializer):
    public_id = serializers.UUIDField(read_only=True, allow_null=True)
    name = serializers.CharField(read_only=True)
    tables = FloorTableSerializer(many=True, read_only=True)


class FloorSerializer(serializers.Serializer):
    outlet = serializers.UUIDField(read_only=True)
    areas = FloorAreaSerializer(many=True, read_only=True)


@extend_schema(tags=["orders"], parameters=[OpenApiParameter("outlet", str, required=True)])
class FloorView(generics.GenericAPIView):
    """Every active table of an outlet by area, with its state (FREE / OCCUPIED /
    BILL_PRINTED) and its open order. Worked out from orders and their invoices, never
    stored (§9.7)."""

    serializer_class = FloorSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "orders.view"

    def get(self, request: Request) -> Response:
        outlet_id = request.query_params.get("outlet")
        if not outlet_id:
            raise ApiError(
                ErrorCode.VALIDATION_ERROR,
                "Some fields are invalid.",
                details={"field_errors": {"outlet": ["Choose an outlet."]}},
            )
        outlet = outlet_for(request, outlet_id)
        orders = services.open_orders_by_table(outlet)
        tables = RestaurantTable.objects.filter(outlet=outlet, is_active=True).order_by(
            "sort_order", "code", "id"
        )
        areas = list(Area.objects.filter(outlet=outlet, is_active=True))
        by_area: dict[int | None, list[dict[str, Any]]] = {a.pk: [] for a in areas}
        by_area[None] = []
        for table in tables:
            order = orders.get(table.pk)
            by_area.setdefault(table.area_id if table.area_id in by_area else None, []).append(
                {
                    "public_id": table.public_id,
                    "code": table.code,
                    "seats": table.seats,
                    "state": services.table_state(order),
                    "order": None
                    if order is None
                    else {
                        "public_id": order.public_id,
                        "order_no": order.order_no,
                        "status": order.status,
                        "is_on_hold": order.is_on_hold,
                        "guests": order.guests,
                        "subtotal": str(services.order_subtotal(order)),
                        "opened_at": order.placed_at or order.created_at,
                    },
                }
            )
        result = [
            {"public_id": a.public_id, "name": a.name, "tables": by_area[a.pk]} for a in areas
        ]
        if by_area[None]:
            result.append({"public_id": None, "name": "Other tables", "tables": by_area[None]})
        return Response(FloorSerializer({"outlet": outlet.public_id, "areas": result}).data)


# --- Kitchen -----------------------------------------------------------------------------


class TicketLineSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="name_snapshot", read_only=True)
    variant_name = serializers.CharField(source="variant_snapshot", read_only=True)
    modifiers = ModifierChoiceSerializer(source="modifiers_snapshot", many=True, read_only=True)
    cancelled = serializers.SerializerMethodField()

    class Meta:
        model = KitchenTicketLine
        fields = ["name", "variant_name", "modifiers", "quantity", "notes", "cancelled"]
        read_only_fields = fields

    def get_cancelled(self, obj: KitchenTicketLine) -> bool:
        """On a NEW ticket: the line was cancelled later (strike it through)."""
        return bool(
            obj.ticket.kind == KitchenTicket.Kind.NEW
            and obj.order_item.status == OrderItem.Status.CANCELLED
        )


class TicketSerializer(serializers.ModelSerializer):
    order = serializers.UUIDField(source="order.public_id", read_only=True)
    order_no = serializers.IntegerField(source="order.order_no", read_only=True, allow_null=True)
    order_type = serializers.CharField(source="order.order_type", read_only=True)
    order_notes = serializers.CharField(source="order.notes", read_only=True)
    customer_name = serializers.CharField(source="order.customer_name", read_only=True)
    table_code = serializers.SerializerMethodField()
    outlet = serializers.UUIDField(source="outlet.public_id", read_only=True)
    station = serializers.UUIDField(source="station.public_id", read_only=True)
    station_name = serializers.CharField(source="station.name", read_only=True)
    sent_by = serializers.SerializerMethodField()
    lines = TicketLineSerializer(many=True, read_only=True)

    class Meta:
        model = KitchenTicket
        fields = [
            "public_id",
            "order",
            "order_no",
            "order_type",
            "order_notes",
            "customer_name",
            "table_code",
            "outlet",
            "station",
            "station_name",
            "kot_no",
            "kind",
            "status",
            "printed_count",
            "sent_by",
            "created_at",
            "preparing_at",
            "ready_at",
            "done_at",
            "lines",
        ]
        read_only_fields = fields

    def get_table_code(self, obj: KitchenTicket) -> str | None:
        return obj.order.table.code if obj.order.table_id and obj.order.table else None

    def get_sent_by(self, obj: KitchenTicket) -> str:
        user = self.context.get("users", {}).get(obj.created_by_id)
        return str(user["full_name"] or user["email"]) if user else ""


class TicketPrintSerializer(TicketSerializer):
    reprint = serializers.BooleanField(read_only=True)
    outlet_name = serializers.CharField(source="outlet.name", read_only=True)

    class Meta(TicketSerializer.Meta):
        fields = [*TicketSerializer.Meta.fields, "reprint", "outlet_name"]
        read_only_fields = fields


def _tickets() -> QuerySet[KitchenTicket]:
    return KitchenTicket.objects.select_related(
        "order", "order__table", "outlet", "station"
    ).prefetch_related(
        Prefetch(
            "lines",
            queryset=KitchenTicketLine.objects.select_related("order_item", "ticket").order_by(
                "id"
            ),
        )
    )


ACTIVE_TICKET_STATUSES = [
    KitchenTicket.Status.NEW,
    KitchenTicket.Status.PREPARING,
    KitchenTicket.Status.READY,
]


@extend_schema(tags=["kitchen"])
class TicketListView(generics.ListAPIView):
    """Kitchen display: tickets oldest first. ``status`` defaults to the ones still on
    screen (NEW, PREPARING, READY); ``all`` or a comma list for history."""

    serializer_class = TicketSerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "kitchen.view"

    @extend_schema(
        parameters=[
            OpenApiParameter("outlet", str),
            OpenApiParameter("station", str),
            OpenApiParameter("status", str, description="'active' (default), 'all' or a list"),
            OpenApiParameter("order", str),
        ]
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[KitchenTicket]:
        if getattr(self, "swagger_fake_view", False):
            return KitchenTicket.objects.none()
        qs = filter_by_outlets(_tickets(), self.request)
        params = self.request.query_params
        if outlet := params.get("outlet"):
            qs = qs.filter(outlet=outlet_for(self.request, outlet))
        if station := params.get("station"):
            qs = qs.filter(station__public_id=station)
        if order := params.get("order"):
            qs = qs.filter(order__public_id=order)
        wanted = params.get("status", "active")
        if wanted == "active":
            qs = qs.filter(status__in=ACTIVE_TICKET_STATUSES)
        elif wanted != "all":
            qs = qs.filter(status__in=[s.strip().upper() for s in wanted.split(",")])
        return qs.order_by("created_at", "id")

    def paginate_queryset(self, queryset: Any) -> Any:
        page = super().paginate_queryset(queryset)
        self._page_objects = list(page) if page is not None else []
        return page

    def get_serializer_context(self) -> dict[str, Any]:
        context = dict(super().get_serializer_context())
        context["users"] = users_by_id(t.created_by_id for t in getattr(self, "_page_objects", []))
        return context


def _ticket_for(request: Request, public_id: Any) -> KitchenTicket:
    ticket = KitchenTicket.objects.filter(public_id=public_id).only("pk", "outlet_id").first()
    if ticket is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    check_outlet(request, ticket.outlet_id)
    return ticket


def _ticket_data(ticket: KitchenTicket, serializer: type = TicketSerializer, **extra: Any) -> Any:
    fresh = _tickets().get(pk=ticket.pk)
    for key, value in extra.items():
        setattr(fresh, key, value)
    return serializer(fresh, context={"users": users_by_id([fresh.created_by_id])}).data


@extend_schema(tags=["kitchen"])
class TicketStatusView(generics.GenericAPIView):
    serializer_class = TicketSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "kitchen.update_status"

    @extend_schema(request=TicketStatusSerializer, responses={200: TicketSerializer})
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(TicketStatusSerializer(data=request.data))
        _ticket_for(request, public_id)
        ticket = services.set_ticket_status(request._request, public_id, data["status"])
        return Response(_ticket_data(ticket))


@extend_schema(tags=["kitchen"])
class TicketPrintView(generics.GenericAPIView):
    """The KOT to print (58/80 mm). Counts the print; the second and later prints say
    REPRINT and are audited (build plan §9.5)."""

    serializer_class = TicketPrintSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = ("orders.send_kot", "kitchen.view")

    @extend_schema(request=None, responses={200: TicketPrintSerializer})
    def post(self, request: Request, public_id: UUID) -> Response:
        _ticket_for(request, public_id)
        ticket, reprint = services.print_ticket(request._request, public_id)
        return Response(_ticket_data(ticket, TicketPrintSerializer, reprint=reprint))
