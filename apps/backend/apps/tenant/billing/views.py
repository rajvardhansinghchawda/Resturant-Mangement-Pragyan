"""Bills and invoices (build plan §10).

    POST /api/v1/orders/{id}/bill-preview   billing.settle  the bill as it would be issued
                                                            now (nothing saved)
    POST /api/v1/orders/{id}/invoice        billing.settle  issue the bill            [key]
    GET  /api/v1/invoices/?outlet=&business_date=&status=&order=&search=
                                            billing.settle  newest first, paginated
    GET  /api/v1/invoices/{id}/             billing.settle  the full invoice to show or print
    POST /api/v1/invoices/{id}/print        billing.settle  count a print; DUPLICATE after the
                                                            first (audited)

[key] = needs an ``Idempotency-Key`` header (B1: "Generate bill" tapped twice gives one
invoice and one number).

Discounts (§10.5): an order-level discount, percent or flat, with a reason. Each role has
a limit (outlet settings: cashier 10%, manager 30%; owner and admin none). Above it the
answer is ``403 approval_required`` and the bill screen asks for a manager's PIN; the
approver needs ``billing.discount.above_limit`` and a limit of their own that covers the
discount. The PIN is checked here, before the issuing transaction (ADR 0009).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from apps.tenant.access.approvals import approve_with_pin, authorize
from apps.tenant.access.context import get_access
from apps.tenant.billing import services
from apps.tenant.billing.models import (
    BillType,
    CreditNote,
    DiscountKind,
    Invoice,
    InvoiceLine,
    InvoiceTax,
    Payment,
)
from apps.tenant.idempotency.decorators import idempotent
from apps.tenant.orders.models import Order
from apps.tenant.orders.views import ApprovalSerializer, ModifierChoiceSerializer
from apps.tenant.outlets.views import outlet_for
from apps.tenant.restaurant.services import settings_for
from common.errors import ApiError, ErrorCode
from common.pagination import StandardPagination
from common.permissions import HasPermission, IsTenantMember, check_outlet, filter_by_outlets

SETTLE = "billing.settle"
COMPLIMENTARY = "billing.complimentary"
MONEY = {"max_digits": 12, "decimal_places": 2}


def _money(**kwargs: Any) -> serializers.DecimalField:
    return serializers.DecimalField(**MONEY, read_only=True, **kwargs)  # type: ignore[arg-type]


# --- Input ---------------------------------------------------------------------------------


class DiscountInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=DiscountKind.choices)
    value = serializers.DecimalField(**MONEY, min_value=Decimal("0"))  # type: ignore[arg-type]
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class BillRequestSerializer(serializers.Serializer):
    discount = DiscountInputSerializer(required=False, allow_null=True)
    remove_service_charge = serializers.BooleanField(required=False, default=False)


class IssueSerializer(BillRequestSerializer):
    device_id = serializers.UUIDField(required=False, allow_null=True)
    approval = ApprovalSerializer(required=False)
    complimentary_reason = serializers.CharField(
        max_length=200,
        required=False,
        allow_blank=True,
        default="",
        help_text="Set to issue a complimentary bill (§10.8): 100% off, total 0.00, paid at "
        "once. Needs billing.complimentary, or the .request permission and a manager's PIN "
        "in ``approval``. ``discount`` is then ignored.",
    )


# --- Output --------------------------------------------------------------------------------


class TaxRowSerializer(serializers.Serializer):
    component = serializers.ChoiceField(choices=InvoiceTax.Component.choices, read_only=True)
    rate = serializers.DecimalField(max_digits=7, decimal_places=4, read_only=True)
    taxable = _money()
    amount = _money()


class PreviewLineSerializer(serializers.Serializer):
    order_item = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)
    variant_name = serializers.CharField(read_only=True)
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3, read_only=True)
    unit_price = _money()
    gross = _money()
    line_discount = _money()
    order_discount = _money()
    taxable = _money()
    tax = _money()
    total = _money()


class BillPreviewSerializer(serializers.Serializer):
    bill_type = serializers.ChoiceField(choices=BillType.choices, read_only=True)
    prices_include_tax = serializers.BooleanField(read_only=True)
    lines = PreviewLineSerializer(many=True, read_only=True)
    subtotal = _money()
    discount_total = _money()
    order_discount_total = _money()
    discount_pct = _money(help_text="The order discount as a % of the amount it applies to")
    discount_limit_pct = _money(
        allow_null=True, help_text="Your own discount limit; null = no limit"
    )
    needs_approval = serializers.BooleanField(
        read_only=True, help_text="The discount is above your limit: a manager's PIN is needed"
    )
    taxable_total = _money()
    service_charge_pct = serializers.DecimalField(max_digits=7, decimal_places=4, read_only=True)
    service_charge = _money()
    service_charge_tax = _money()
    service_charge_removable = serializers.BooleanField(read_only=True)
    taxes = TaxRowSerializer(many=True, read_only=True)
    tax_total = _money()
    total_before_round = _money()
    round_off = _money()
    grand_total = _money()


class InvoiceLineSerializer(serializers.ModelSerializer):
    order_item = serializers.UUIDField(source="order_item.public_id", read_only=True)
    modifiers = ModifierChoiceSerializer(many=True, read_only=True)

    class Meta:
        model = InvoiceLine
        fields = [
            "line_no",
            "order_item",
            "name",
            "variant_name",
            "modifiers",
            "food_type",
            "hsn_sac",
            "tax_category_name",
            "quantity",
            "unit_price",
            "gross",
            "line_discount",
            "order_discount",
            "taxable",
            "cgst_rate",
            "cgst",
            "sgst_rate",
            "sgst",
            "igst_rate",
            "igst",
            "cess_rate",
            "cess",
            "tax",
            "total",
        ]
        read_only_fields = fields


class SellerSerializer(serializers.Serializer):
    legal_name = serializers.CharField(read_only=True)
    brand_name = serializers.CharField(read_only=True)
    gstin = serializers.CharField(read_only=True)
    fssai_no = serializers.CharField(read_only=True)
    address = serializers.CharField(read_only=True)
    city = serializers.CharField(read_only=True)
    pincode = serializers.CharField(read_only=True)
    state_code = serializers.CharField(read_only=True)
    phone = serializers.CharField(read_only=True)
    email = serializers.CharField(read_only=True)
    logo_url = serializers.CharField(read_only=True)


SUMMARY_FIELDS = [
    "public_id",
    "invoice_no",
    "outlet",
    "order",
    "order_no",
    "order_type",
    "table_code",
    "customer_name",
    "business_date",
    "issued_at",
    "bill_type",
    "status",
    "is_complimentary",
    "grand_total",
    "amount_paid",
    "amount_credited",
    "amount_refunded",
    "amount_due",
    "printed_count",
    "cashier_name",
]


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = [
            "public_id",
            "method",
            "amount",
            "tendered",
            "change",
            "reference",
            "note",
            "status",
            "business_date",
            "received_at",
            "reverse_reason",
            "reversed_at",
        ]
        read_only_fields = fields


class CreditNoteSummarySerializer(serializers.ModelSerializer):
    invoice = serializers.UUIDField(source="invoice.public_id", read_only=True)
    invoice_no = serializers.CharField(source="invoice.invoice_no", read_only=True)

    class Meta:
        model = CreditNote
        fields = [
            "public_id",
            "credit_note_no",
            "invoice",
            "invoice_no",
            "business_date",
            "issued_at",
            "mode",
            "reason",
            "total",
            "refund_method",
            "refund_paid",
            "printed_count",
        ]
        read_only_fields = fields


class InvoiceSummarySerializer(serializers.ModelSerializer):
    outlet = serializers.UUIDField(source="outlet.public_id", read_only=True)
    order = serializers.UUIDField(source="order.public_id", read_only=True)

    class Meta:
        model = Invoice
        fields = SUMMARY_FIELDS
        read_only_fields = fields


class InvoiceSerializer(InvoiceSummarySerializer):
    seller = SellerSerializer(read_only=True)
    lines = InvoiceLineSerializer(many=True, read_only=True)
    taxes = TaxRowSerializer(many=True, read_only=True)
    payments = serializers.SerializerMethodField()
    credit_notes = CreditNoteSummarySerializer(many=True, read_only=True)

    @extend_schema_field(PaymentSerializer(many=True))
    def get_payments(self, invoice: Invoice) -> Any:
        payments = sorted(
            (a.payment for a in invoice.allocations.all()), key=lambda p: (p.received_at, p.pk)
        )
        return PaymentSerializer(payments, many=True).data

    class Meta:
        model = Invoice
        fields = [
            *SUMMARY_FIELDS,
            "fy",
            "seller",
            "outlet_name",
            "guests",
            "customer_phone",
            "delivery_address",
            "prices_include_tax",
            "place_of_supply",
            "inter_state",
            "rounding",
            "discount_kind",
            "discount_value",
            "discount_reason",
            "subtotal",
            "line_discount_total",
            "order_discount_total",
            "discount_total",
            "taxable_total",
            "service_charge_pct",
            "service_charge",
            "service_charge_tax",
            "cgst_total",
            "sgst_total",
            "igst_total",
            "cess_total",
            "tax_total",
            "total_before_round",
            "round_off",
            "comp_reason",
            "void_reason",
            "voided_at",
            "footer_text",
            "lines",
            "taxes",
            "payments",
            "credit_notes",
        ]
        read_only_fields = fields


class InvoicePrintSerializer(InvoiceSerializer):
    duplicate = serializers.BooleanField(
        read_only=True, help_text="True from the second print on: print DUPLICATE at the top"
    )

    class Meta(InvoiceSerializer.Meta):
        fields = [*InvoiceSerializer.Meta.fields, "duplicate"]
        read_only_fields = fields


# --- Helpers -------------------------------------------------------------------------------


def _validated(serializer: serializers.Serializer) -> dict[str, Any]:
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _approval_dict(data: dict[str, Any]) -> dict[str, Any] | None:
    approval = data.get("approval")
    if not approval:
        return None
    return {"approver_id": str(approval["approver_id"]), "pin": approval["pin"]}


def _options(data: dict[str, Any]) -> services.BillOptions:
    discount = data.get("discount")
    return services.BillOptions(
        discount=services.DiscountRequest(
            kind=discount["kind"], value=discount["value"], reason=discount.get("reason", "")
        )
        if discount
        else None,
        remove_service_charge=data.get("remove_service_charge", False),
        device_id=data.get("device_id"),
    )


def _order_for(request: Request, public_id: Any) -> Order:
    order = Order.objects.select_related("outlet").filter(public_id=public_id).first()
    if order is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    check_outlet(request, order.outlet_id)
    return order


def _own_limit(request: Request, order: Order, options: services.BillOptions) -> Decimal | None:
    access = get_access(request._request)
    if access is None:  # IsTenantMember has run, so this is only for the type checker
        raise ApiError(ErrorCode.NOT_AUTHENTICATED, "Please log in.")
    if options.discount and options.discount.value and not access.has(services.DISCOUNT_APPLY):
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            "You don't have permission to give discounts.",
            details={"permission": services.DISCOUNT_APPLY},
        )
    return services.discount_limit(access.role, settings_for(order.outlet))


def _plan_data(plan: services.BillPlan, limit: Decimal | None) -> dict[str, Any]:
    r = plan.result
    return {
        "bill_type": r.bill_type.value,
        "prices_include_tax": plan.prices_include_tax,
        "lines": [
            {
                "order_item": item.public_id,
                "name": item.name_snapshot,
                "variant_name": item.variant_snapshot,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
                "gross": line.gross,
                "line_discount": line.line_discount,
                "order_discount": line.order_discount,
                "taxable": line.taxable,
                "tax": line.tax,
                "total": line.total,
            }
            for item, line in zip(plan.lines, r.lines, strict=True)
        ],
        "subtotal": r.gross_total,
        "discount_total": r.discount_total,
        "order_discount_total": r.order_discount_total,
        "discount_pct": plan.discount_pct,
        "discount_limit_pct": limit,
        "needs_approval": services.over_limit(plan.discount_pct, limit),
        "taxable_total": r.taxable_total,
        "service_charge_pct": plan.service_charge_pct,
        "service_charge": r.service_charge,
        "service_charge_tax": sum((t.amount for t in r.service_charge_taxes), Decimal("0")),
        "service_charge_removable": plan.service_charge_removable,
        "taxes": [
            {
                "component": t.component.value,
                "rate": t.rate,
                "taxable": t.taxable,
                "amount": t.amount,
            }
            for t in r.tax_summary
        ],
        "tax_total": r.tax_total,
        "total_before_round": r.total_before_round,
        "round_off": r.round_off,
        "grand_total": r.grand_total,
    }


def _invoices() -> QuerySet[Invoice]:
    return Invoice.objects.select_related("outlet", "order").prefetch_related(
        "taxes", "lines__order_item", "allocations__payment", "credit_notes__invoice"
    )


def _invoice_data(invoice: Invoice, serializer: type = InvoiceSerializer, **extra: Any) -> Any:
    fresh = _invoices().get(pk=invoice.pk)
    for key, value in extra.items():
        setattr(fresh, key, value)
    return serializer(fresh).data


# --- Views ---------------------------------------------------------------------------------


@extend_schema(tags=["billing"])
class BillPreviewView(generics.GenericAPIView):
    """The bill for an order as it would be issued now: totals, discount, tax rows and
    whether the discount needs a manager. Nothing is saved or numbered."""

    serializer_class = BillPreviewSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SETTLE

    @extend_schema(request=BillRequestSerializer, responses={200: BillPreviewSerializer})
    def post(self, request: Request, public_id: UUID) -> Response:
        options = _options(_validated(BillRequestSerializer(data=request.data)))
        order = _order_for(request, public_id)
        limit = _own_limit(request, order, options)
        plan = services.preview(public_id, options)
        return Response(BillPreviewSerializer(_plan_data(plan, limit)).data)


@extend_schema(tags=["billing"])
class InvoiceIssueView(generics.GenericAPIView):
    """Issue the bill: the invoice gets its number now. A discount above your limit needs
    ``approval`` (a manager's id and PIN)."""

    serializer_class = InvoiceSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SETTLE

    @extend_schema(request=IssueSerializer, responses={201: InvoiceSerializer})
    @idempotent()
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(IssueSerializer(data=request.data))
        order = _order_for(request, public_id)
        if comp_reason := data.get("complimentary_reason", "").strip():
            approved = authorize(
                request._request,
                COMPLIMENTARY,
                outlet_id=order.outlet_id,
                approval=_approval_dict(data),
            )
            invoice = services.issue_invoice(
                request._request,
                public_id,
                services.BillOptions.comp(comp_reason, data.get("device_id")),
                discount_limit_pct=None,
                approver_user_id=approved.approver_user_id,
            )
            return Response(_invoice_data(invoice), status=status.HTTP_201_CREATED)
        options = _options(data)
        limit = _own_limit(request, order, options)
        approver_id = None
        # Checked against the order as it is now, outside the transaction, so a wrong PIN
        # is counted (ADR 0009). The service re-checks under the lock.
        plan = services.preview(public_id, options)
        if services.over_limit(plan.discount_pct, limit):
            approval = data.get("approval")
            approver = approve_with_pin(
                request._request,
                services.DISCOUNT_ABOVE_LIMIT,
                outlet_id=order.outlet_id,
                approval={"approver_id": str(approval["approver_id"]), "pin": approval["pin"]}
                if approval
                else None,
                message=services.discount_message(plan.discount_pct, limit),
                discount_pct=str(plan.discount_pct),
                limit_pct=str(limit),
            )
            approver_limit = services.discount_limit(approver.role, settings_for(order.outlet))
            if services.over_limit(plan.discount_pct, approver_limit):
                raise ApiError(
                    ErrorCode.APPROVAL_REQUIRED,
                    f"{plan.discount_pct}% is above the approver's own limit of "
                    f"{approver_limit}%. Ask the owner.",
                    details={
                        "permission": services.DISCOUNT_ABOVE_LIMIT,
                        "reason": "approver_limit",
                        "discount_pct": str(plan.discount_pct),
                        "limit_pct": str(approver_limit),
                    },
                )
            limit, approver_id = approver_limit, approver.user_id
        invoice = services.issue_invoice(
            request._request,
            public_id,
            options,
            discount_limit_pct=limit,
            approver_user_id=approver_id,
        )
        return Response(_invoice_data(invoice), status=status.HTTP_201_CREATED)


@extend_schema(tags=["billing"])
class InvoiceListView(generics.ListAPIView):
    serializer_class = InvoiceSummarySerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SETTLE

    @extend_schema(
        parameters=[
            OpenApiParameter("outlet", str),
            OpenApiParameter("business_date", str),
            OpenApiParameter("status", str, description="A status or a comma list"),
            OpenApiParameter("order", str, description="An order's public id"),
            OpenApiParameter("search", str, description="Part of the invoice number"),
        ]
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[Invoice]:
        if getattr(self, "swagger_fake_view", False):
            return Invoice.objects.none()
        qs = filter_by_outlets(Invoice.objects.select_related("outlet", "order"), self.request)
        params = self.request.query_params
        if outlet := params.get("outlet"):
            qs = qs.filter(outlet=outlet_for(self.request, outlet, include_inactive=True))
        if day := params.get("business_date"):
            qs = qs.filter(business_date=day)
        if wanted := params.get("status"):
            qs = qs.filter(status__in=[s.strip().upper() for s in wanted.split(",") if s.strip()])
        if order := params.get("order"):
            try:
                qs = qs.filter(order__public_id=UUID(order))
            except ValueError:
                qs = qs.none()
        if search := params.get("search", "").strip().upper():
            qs = qs.filter(invoice_no__contains=search)
        return qs.order_by("-issued_at", "-id")


def _invoice_for(request: Request, public_id: Any) -> Invoice:
    invoice = Invoice.objects.filter(public_id=public_id).only("pk", "outlet_id").first()
    if invoice is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    check_outlet(request, invoice.outlet_id)
    return invoice


@extend_schema(tags=["billing"])
class InvoiceDetailView(generics.GenericAPIView):
    serializer_class = InvoiceSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SETTLE

    def get(self, request: Request, public_id: UUID) -> Response:
        return Response(_invoice_data(_invoice_for(request, public_id)))


@extend_schema(tags=["billing"])
class InvoicePrintView(generics.GenericAPIView):
    """The invoice to print (58 mm, 80 mm or A4). Counts the print; the second and later
    prints say DUPLICATE and are audited (§10.9)."""

    serializer_class = InvoicePrintSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SETTLE

    @extend_schema(request=None, responses={200: InvoicePrintSerializer})
    def post(self, request: Request, public_id: UUID) -> Response:
        _invoice_for(request, public_id)
        invoice, duplicate = services.print_invoice(request._request, public_id)
        return Response(_invoice_data(invoice, InvoicePrintSerializer, duplicate=duplicate))
