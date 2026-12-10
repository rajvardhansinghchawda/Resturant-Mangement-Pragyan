"""Payments, voids, credit notes and the cash drawer (build plan §10.6-10.8, §11).

    POST /api/v1/invoices/{id}/payments              billing.settle   take one or more
                                                                      payments      [key]
    POST /api/v1/payments/{id}/reverse               billing.void*    B8            [key]
    POST /api/v1/invoices/{id}/void                  billing.void*                  [key]
    POST /api/v1/invoices/{id}/credit-note-preview   billing.settle   amounts, nothing saved
    POST /api/v1/invoices/{id}/credit-notes          billing.void*    refund        [key]
    GET  /api/v1/credit-notes/?outlet=&business_date=&invoice=&search=
                                                     billing.settle
    GET  /api/v1/credit-notes/{id}/                  billing.settle
    POST /api/v1/credit-notes/{id}/print             billing.settle   DUPLICATE after the first
    GET  /api/v1/cash-sessions/?outlet=&status=&business_date=
                                                     cash_session.own (yours) or .manage (all)
    GET  /api/v1/cash-sessions/current?outlet=       cash_session.own  your open drawer or null
    POST /api/v1/cash-sessions/                      cash_session.own  open a drawer  [key]
    GET  /api/v1/cash-sessions/{id}/                 own or .manage
    POST /api/v1/cash-sessions/{id}/movements        own or .manage    pay in / out   [key]
    POST /api/v1/cash-sessions/{id}/close            own or .manage    count, close   [key]

``*`` = or the ``.request`` permission with a manager's PIN in ``approval`` (ADR 0009).
A variance at close above the outlet's ``cash_variance_approval`` needs
``cash_session.manage`` or a manager's PIN, and a note.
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

from apps.shared.identity.selectors import users_by_id
from apps.tenant.access.approvals import Approval, approve_with_pin, authorize
from apps.tenant.access.context import AccessContext
from apps.tenant.billing import cash, corrections
from apps.tenant.billing.models import (
    AFTER_VOID_CHOICES,
    REFUND_METHOD_CHOICES,
    CashierSession,
    CashMovement,
    CreditNote,
    CreditNoteLine,
    InvoiceLine,
    PaymentAllocation,
    PaymentMethod,
)
from apps.tenant.billing.views import (
    MONEY,
    SETTLE,
    CreditNoteSummarySerializer,
    InvoiceSerializer,
    PaymentSerializer,
    SellerSerializer,
    _approval_dict,
    _invoice_data,
    _invoice_for,
    _money,
    _validated,
)
from apps.tenant.idempotency.decorators import idempotent
from apps.tenant.orders.views import ApprovalSerializer
from apps.tenant.outlets.views import outlet_for
from apps.tenant.restaurant.services import settings_for
from common.errors import ApiError, ErrorCode
from common.pagination import StandardPagination
from common.permissions import (
    HasPermission,
    IsTenantMember,
    check_outlet,
    filter_by_outlets,
    require_access,
)
from common.validation import field_error

VOID = "billing.void"
POSITIVE = {**MONEY, "min_value": Decimal("0.01")}
NON_NEGATIVE = {**MONEY, "min_value": Decimal("0")}


def _approve(request: Request, code: str, outlet_id: int, data: dict[str, Any]) -> Approval:
    return authorize(request._request, code, outlet_id=outlet_id, approval=_approval_dict(data))


# --- Payments ---------------------------------------------------------------------------------


class TenderSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=PaymentMethod.choices)
    amount = serializers.DecimalField(**POSITIVE)  # type: ignore[arg-type]
    tendered = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.01"),
        required=False,
        allow_null=True,
        help_text="Cash only: what the guest handed over",
    )
    reference = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class PaymentRequestSerializer(serializers.Serializer):
    payments = TenderSerializer(many=True, min_length=1, max_length=10)  # type: ignore[call-arg]
    device_id = serializers.UUIDField(required=False, allow_null=True)


class PaymentResultSerializer(serializers.Serializer):
    invoice = InvoiceSerializer(read_only=True)
    payments = PaymentSerializer(many=True, read_only=True)
    change = _money(help_text="Cash to give back")


@extend_schema(tags=["billing"])
class InvoicePaymentsView(generics.GenericAPIView):
    """Take payment for a bill: one tender, or several (a split bill). Needs your open cash
    drawer at the bill's outlet. Only cash may be more than what is due."""

    serializer_class = PaymentResultSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SETTLE

    @extend_schema(request=PaymentRequestSerializer, responses={201: PaymentResultSerializer})
    @idempotent()
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(PaymentRequestSerializer(data=request.data))
        _invoice_for(request, public_id)
        invoice, payments = cash.record_payments(
            request._request,
            public_id,
            [
                cash.Tender(
                    method=t["method"],
                    amount=t["amount"],
                    tendered=t.get("tendered"),
                    reference=t.get("reference", ""),
                    note=t.get("note", ""),
                )
                for t in data["payments"]
            ],
            device_id=data.get("device_id"),
        )
        return Response(
            {
                "invoice": _invoice_data(invoice),
                "payments": PaymentSerializer(payments, many=True).data,
                "change": str(sum((p.change for p in payments), Decimal("0.00"))),
            },
            status=status.HTTP_201_CREATED,
        )


class ReasonApprovalSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200)
    approval = ApprovalSerializer(required=False)


@extend_schema(tags=["billing"])
class PaymentReverseView(generics.GenericAPIView):
    """B8: reverse a payment that didn't really happen (e.g. a failed UPI transfer). Only
    on the day it was taken, while its cash drawer is open."""

    serializer_class = InvoiceSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = (VOID, f"{VOID}.request")

    @extend_schema(request=ReasonApprovalSerializer, responses={200: InvoiceSerializer})
    @idempotent()
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(ReasonApprovalSerializer(data=request.data))
        allocation = (
            PaymentAllocation.objects.filter(payment__public_id=public_id)
            .select_related("invoice")
            .first()
        )
        if allocation is None:
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
        check_outlet(request, allocation.invoice.outlet_id)
        approved = _approve(request, VOID, allocation.invoice.outlet_id, data)
        cash.reverse_payment(
            request._request,
            public_id,
            reason=data["reason"],
            approver_user_id=approved.approver_user_id,
        )
        return Response(_invoice_data(allocation.invoice))


# --- Void -------------------------------------------------------------------------------------


class VoidInvoiceSerializer(ReasonApprovalSerializer):
    then = serializers.ChoiceField(
        choices=AFTER_VOID_CHOICES,
        default=corrections.AfterVoid.REBILL,
    )
    food_made = serializers.BooleanField(
        required=False, default=True, help_text="With then=END after cooking: for wastage"
    )


@extend_schema(tags=["billing"])
class InvoiceVoidView(generics.GenericAPIView):
    """Void a bill with no money on it. The number is kept (VOIDED); the order stays open
    to bill again, or ends."""

    serializer_class = InvoiceSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = (VOID, f"{VOID}.request")

    @extend_schema(request=VoidInvoiceSerializer, responses={200: InvoiceSerializer})
    @idempotent()
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(VoidInvoiceSerializer(data=request.data))
        invoice = _invoice_for(request, public_id)
        approved = _approve(request, VOID, invoice.outlet_id, data)
        corrections.void_invoice(
            request._request,
            public_id,
            reason=data["reason"],
            then=data["then"],
            food_made=data["food_made"],
            approval=approved,
        )
        return Response(_invoice_data(invoice))


# --- Credit notes -----------------------------------------------------------------------------


class CreditLineInputSerializer(serializers.Serializer):
    line_no = serializers.IntegerField(min_value=1)
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))


class CreditRequestSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=CreditNote.Mode.choices)
    lines = CreditLineInputSerializer(many=True, required=False, default=list)
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.01"), required=False, allow_null=True
    )
    refund_method = serializers.ChoiceField(
        choices=REFUND_METHOD_CHOICES,
        required=False,
        allow_blank=True,
        default="",
    )
    refund_reference = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default=""
    )


class CreditNoteIssueSerializer(CreditRequestSerializer):
    reason = serializers.CharField(max_length=200)
    approval = ApprovalSerializer(required=False)


def _credit_request(data: dict[str, Any]) -> corrections.CreditRequest:
    return corrections.CreditRequest(
        mode=data["mode"],
        lines=tuple((line["line_no"], line["quantity"]) for line in data.get("lines", [])),
        amount=data.get("amount"),
        reason=data.get("reason", ""),
        refund_method=data.get("refund_method", ""),
        refund_reference=data.get("refund_reference", ""),
    )


class CreditPartSerializer(serializers.Serializer):
    part = serializers.ChoiceField(choices=CreditNoteLine.Part.choices, read_only=True)
    line_no = serializers.IntegerField(read_only=True, allow_null=True)
    name = serializers.CharField(read_only=True)
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3, read_only=True)
    taxable = _money()
    cgst = _money()
    sgst = _money()
    igst = _money()
    cess = _money()
    total = _money()


class CreditPreviewSerializer(serializers.Serializer):
    parts = CreditPartSerializer(many=True, read_only=True)
    taxable_total = _money()
    service_charge = _money()
    cgst_total = _money()
    sgst_total = _money()
    igst_total = _money()
    cess_total = _money()
    tax_total = _money()
    round_off = _money()
    total = _money()
    refund_paid = _money(help_text="Money that goes back to the guest")
    refundable = _money(help_text="What was still refundable on the bill before this")


def _part_name(part: str, line: InvoiceLine | None) -> str:
    if part == CreditNoteLine.Part.LINE and line is not None:
        return f"{line.name} ({line.variant_name})" if line.variant_name else line.name
    return "Service charge" if part == CreditNoteLine.Part.SERVICE_CHARGE else "Round-off"


def _preview_data(plan: corrections.CreditPlan, payout: Decimal) -> dict[str, Any]:
    return {
        "parts": [
            {
                "part": p.part,
                "line_no": p.line.line_no if p.line is not None else None,
                "name": _part_name(p.part, p.line),
                "quantity": p.quantity,
                "taxable": p.taxable,
                "total": p.total,
                **p.tax,
            }
            for p in plan.parts
        ],
        "taxable_total": plan.taxable_total,
        "service_charge": plan.service_charge,
        **{f"{c}_total": plan.component(c) for c in corrections.COMPONENTS},
        "tax_total": plan.tax_total,
        "round_off": plan.round_off,
        "total": plan.total,
        "refund_paid": payout,
        "refundable": plan.refundable,
    }


@extend_schema(tags=["billing"])
class CreditNotePreviewView(generics.GenericAPIView):
    """What a refund would give back, with the tax reversed per component. Nothing is
    saved or numbered."""

    serializer_class = CreditPreviewSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SETTLE

    @extend_schema(request=CreditRequestSerializer, responses={200: CreditPreviewSerializer})
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(CreditRequestSerializer(data=request.data))
        _invoice_for(request, public_id)
        plan, payout = corrections.preview_credit(public_id, _credit_request(data))
        return Response(CreditPreviewSerializer(_preview_data(plan, payout)).data)


class CreditNoteLineSerializer(serializers.ModelSerializer):
    line_no = serializers.IntegerField(
        source="invoice_line.line_no", read_only=True, allow_null=True
    )
    name = serializers.SerializerMethodField()
    hsn_sac = serializers.CharField(source="invoice_line.hsn_sac", read_only=True, default="")

    class Meta:
        model = CreditNoteLine
        fields = [
            "part",
            "line_no",
            "name",
            "hsn_sac",
            "quantity",
            "taxable",
            "cgst",
            "sgst",
            "igst",
            "cess",
            "total",
        ]
        read_only_fields = fields

    def get_name(self, line: CreditNoteLine) -> str:
        return _part_name(line.part, line.invoice_line)


class CreditNoteSerializer(CreditNoteSummarySerializer):
    lines = CreditNoteLineSerializer(many=True, read_only=True)
    seller = SellerSerializer(source="invoice.seller", read_only=True)
    outlet_name = serializers.CharField(source="invoice.outlet_name", read_only=True)
    invoice_date = serializers.DateTimeField(source="invoice.issued_at", read_only=True)
    place_of_supply = serializers.CharField(source="invoice.place_of_supply", read_only=True)
    customer_name = serializers.CharField(source="invoice.customer_name", read_only=True)

    class Meta(CreditNoteSummarySerializer.Meta):
        fields = [
            *CreditNoteSummarySerializer.Meta.fields,
            "fy",
            "seller",
            "outlet_name",
            "invoice_date",
            "place_of_supply",
            "customer_name",
            "taxable_total",
            "service_charge",
            "cgst_total",
            "sgst_total",
            "igst_total",
            "cess_total",
            "tax_total",
            "round_off",
            "refund_reference",
            "lines",
        ]
        read_only_fields = fields


class CreditNotePrintSerializer(CreditNoteSerializer):
    duplicate = serializers.BooleanField(read_only=True)

    class Meta(CreditNoteSerializer.Meta):
        fields = [*CreditNoteSerializer.Meta.fields, "duplicate"]
        read_only_fields = fields


def _credit_notes() -> QuerySet[CreditNote]:
    return CreditNote.objects.select_related("invoice").prefetch_related("lines__invoice_line")


@extend_schema(tags=["billing"])
class CreditNoteIssueView(generics.GenericAPIView):
    """Refund all or part of a paid bill with a credit note (own number series)."""

    serializer_class = CreditNoteSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = (VOID, f"{VOID}.request")

    @extend_schema(request=CreditNoteIssueSerializer, responses={201: CreditNoteSerializer})
    @idempotent()
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(CreditNoteIssueSerializer(data=request.data))
        invoice = _invoice_for(request, public_id)
        approved = _approve(request, VOID, invoice.outlet_id, data)
        note = corrections.issue_credit_note(
            request._request, public_id, _credit_request(data), approval=approved
        )
        return Response(
            CreditNoteSerializer(_credit_notes().get(pk=note.pk)).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(tags=["billing"])
class CreditNoteListView(generics.ListAPIView):
    serializer_class = CreditNoteSummarySerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SETTLE

    @extend_schema(
        parameters=[
            OpenApiParameter("outlet", str),
            OpenApiParameter("business_date", str),
            OpenApiParameter("invoice", str, description="An invoice's public id"),
            OpenApiParameter("search", str, description="Part of the credit note number"),
        ]
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[CreditNote]:
        if getattr(self, "swagger_fake_view", False):
            return CreditNote.objects.none()
        qs = filter_by_outlets(CreditNote.objects.select_related("invoice"), self.request)
        params = self.request.query_params
        if outlet := params.get("outlet"):
            qs = qs.filter(outlet=outlet_for(self.request, outlet, include_inactive=True))
        if day := params.get("business_date"):
            qs = qs.filter(business_date=day)
        if invoice := params.get("invoice"):
            try:
                qs = qs.filter(invoice__public_id=UUID(invoice))
            except ValueError:
                qs = qs.none()
        if search := params.get("search", "").strip().upper():
            qs = qs.filter(credit_note_no__contains=search)
        return qs.order_by("-issued_at", "-id")


def _credit_note_for(request: Request, public_id: Any) -> CreditNote:
    note = _credit_notes().filter(public_id=public_id).first()
    if note is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    check_outlet(request, note.outlet_id)
    return note


@extend_schema(tags=["billing"])
class CreditNoteDetailView(generics.GenericAPIView):
    serializer_class = CreditNoteSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SETTLE

    def get(self, request: Request, public_id: UUID) -> Response:
        return Response(CreditNoteSerializer(_credit_note_for(request, public_id)).data)


@extend_schema(tags=["billing"])
class CreditNotePrintView(generics.GenericAPIView):
    serializer_class = CreditNotePrintSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SETTLE

    @extend_schema(request=None, responses={200: CreditNotePrintSerializer})
    def post(self, request: Request, public_id: UUID) -> Response:
        _credit_note_for(request, public_id)
        _, duplicate = corrections.print_credit_note(request._request, public_id)
        note = _credit_note_for(request, public_id)
        note.duplicate = duplicate  # type: ignore[attr-defined]
        return Response(CreditNotePrintSerializer(note).data)


# --- Cash drawer sessions ---------------------------------------------------------------------

SESSION_CODES = (cash.OWN_SESSION, cash.MANAGE_SESSIONS)


class MethodTotalSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=PaymentMethod.choices, read_only=True)
    payments = _money()
    refunds = _money()
    net = _money()


class SessionTotalsSerializer(serializers.Serializer):
    opening_cash = _money()
    pay_ins = _money()
    pay_outs = _money()
    payment_count = serializers.IntegerField(read_only=True)
    cash_payments = _money()
    cash_refunds = _money()
    expected_cash = _money(help_text="Opening + cash payments - cash refunds + pay-ins - pay-outs")
    by_method = MethodTotalSerializer(many=True, read_only=True)


class CashMovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = CashMovement
        fields = ["public_id", "kind", "amount", "reason", "created_at"]
        read_only_fields = fields


class CashierSessionSerializer(serializers.ModelSerializer):
    outlet = serializers.UUIDField(source="outlet.public_id", read_only=True)
    outlet_name = serializers.CharField(source="outlet.name", read_only=True)
    user_name = serializers.SerializerMethodField()
    is_mine = serializers.SerializerMethodField()
    totals = serializers.SerializerMethodField()
    movements = CashMovementSerializer(many=True, read_only=True)
    variance_limit = serializers.SerializerMethodField()

    class Meta:
        model = CashierSession
        fields = [
            "public_id",
            "outlet",
            "outlet_name",
            "user_name",
            "is_mine",
            "business_date",
            "status",
            "opened_at",
            "opening_cash",
            "closed_at",
            "expected_cash",
            "counted_cash",
            "variance",
            "variance_limit",
            "notes",
            "totals",
            "movements",
            "version",
        ]
        read_only_fields = fields

    def get_user_name(self, session: CashierSession) -> str:
        user = self.context.get("users", {}).get(session.user_id)
        return str(user["full_name"] or user["email"]) if user else ""

    def get_is_mine(self, session: CashierSession) -> bool:
        return bool(session.user_id == self.context.get("user_id"))

    @extend_schema_field(_money())
    def get_variance_limit(self, session: CashierSession) -> str:
        return str(settings_for(session.outlet).cash_variance_approval)

    @extend_schema_field(SessionTotalsSerializer)
    def get_totals(self, session: CashierSession) -> dict[str, Any]:
        totals = cash.session_totals(session)
        return {
            "opening_cash": str(totals.opening_cash),
            "pay_ins": str(totals.pay_ins),
            "pay_outs": str(totals.pay_outs),
            "payment_count": totals.payment_count,
            "cash_payments": str(totals.cash.payments),
            "cash_refunds": str(totals.cash.refunds),
            "expected_cash": str(totals.expected_cash),
            "by_method": [
                {
                    "method": t.method,
                    "payments": str(t.payments),
                    "refunds": str(t.refunds),
                    "net": str(t.net),
                }
                for t in totals.by_method.values()
            ],
        }


def _session_context(request: Request, sessions: list[CashierSession]) -> dict[str, Any]:
    access = require_access(request)
    return {
        "users": users_by_id(list({s.user_id for s in sessions})),
        "user_id": access.user_id,
    }


def _session_data(request: Request, session: CashierSession) -> Any:
    fresh = (
        CashierSession.objects.select_related("outlet")
        .prefetch_related("movements")
        .get(pk=session.pk)
    )
    return CashierSessionSerializer(fresh, context=_session_context(request, [fresh])).data


def _can_manage(access: AccessContext) -> bool:
    return access.has(cash.MANAGE_SESSIONS)


def _session_for(request: Request, public_id: Any) -> CashierSession:
    session = CashierSession.objects.select_related("outlet").filter(public_id=public_id).first()
    if session is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    check_outlet(request, session.outlet_id)
    access = require_access(request)
    if session.user_id != access.user_id and not _can_manage(access):
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            "This is someone else's cash drawer.",
            details={"permission": cash.MANAGE_SESSIONS},
        )
    return session


class OpenSessionSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    opening_cash = serializers.DecimalField(**NON_NEGATIVE)  # type: ignore[arg-type]
    device_id = serializers.UUIDField(required=False, allow_null=True)


class CurrentSessionSerializer(serializers.Serializer):
    session = CashierSessionSerializer(read_only=True, allow_null=True)


@extend_schema(tags=["cash"])
class CashSessionListView(generics.ListAPIView):
    """Drawers: your own, or everyone's at your outlets with ``cash_session.manage``.
    POST opens your drawer at an outlet."""

    serializer_class = CashierSessionSerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SESSION_CODES

    @extend_schema(
        parameters=[
            OpenApiParameter("outlet", str),
            OpenApiParameter("status", str, description="OPEN or CLOSED"),
            OpenApiParameter("business_date", str),
        ]
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_serializer_context(self) -> dict[str, Any]:
        context = dict(super().get_serializer_context())
        if getattr(self, "swagger_fake_view", False):
            return context
        page = getattr(self, "_page", [])
        return {**context, **_session_context(self.request, page)}

    def paginate_queryset(self, queryset: Any) -> Any:
        self._page = super().paginate_queryset(queryset) or []
        return self._page

    def get_queryset(self) -> QuerySet[CashierSession]:
        if getattr(self, "swagger_fake_view", False):
            return CashierSession.objects.none()
        access = require_access(self.request)
        qs = filter_by_outlets(
            CashierSession.objects.select_related("outlet").prefetch_related("movements"),
            self.request,
        )
        if not _can_manage(access):
            qs = qs.filter(user_id=access.user_id)
        params = self.request.query_params
        if outlet := params.get("outlet"):
            qs = qs.filter(outlet=outlet_for(self.request, outlet, include_inactive=True))
        if wanted := params.get("status"):
            qs = qs.filter(status=wanted.strip().upper())
        if day := params.get("business_date"):
            qs = qs.filter(business_date=day)
        return qs.order_by("-opened_at", "-id")

    @extend_schema(request=OpenSessionSerializer, responses={201: CashierSessionSerializer})
    @idempotent()
    def post(self, request: Request) -> Response:
        data = _validated(OpenSessionSerializer(data=request.data))
        if not require_access(request).has(cash.OWN_SESSION):
            raise ApiError(
                ErrorCode.PERMISSION_DENIED,
                "You don't have permission to open a cash drawer.",
                details={"permission": cash.OWN_SESSION},
            )
        outlet = outlet_for(request, data["outlet"])
        session = cash.open_session(
            request._request,
            outlet,
            opening_cash=data["opening_cash"],
            device_id=data.get("device_id"),
        )
        return Response(_session_data(request, session), status=status.HTTP_201_CREATED)


@extend_schema(tags=["cash"])
class CurrentSessionView(generics.GenericAPIView):
    """Your open drawer at an outlet, or ``{"session": null}``."""

    serializer_class = CurrentSessionSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SESSION_CODES

    @extend_schema(parameters=[OpenApiParameter("outlet", str, required=True)])
    def get(self, request: Request) -> Response:
        outlet = outlet_for(request, request.query_params.get("outlet", ""))
        session = cash.open_session_for(outlet.pk, require_access(request).user_id)
        return Response({"session": _session_data(request, session) if session else None})


@extend_schema(tags=["cash"])
class CashSessionDetailView(generics.GenericAPIView):
    serializer_class = CashierSessionSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SESSION_CODES

    def get(self, request: Request, public_id: UUID) -> Response:
        return Response(_session_data(request, _session_for(request, public_id)))


class MovementSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=CashMovement.Kind.choices)
    amount = serializers.DecimalField(**POSITIVE)  # type: ignore[arg-type]
    reason = serializers.CharField(max_length=200)


@extend_schema(tags=["cash"])
class CashMovementView(generics.GenericAPIView):
    """Petty cash into or out of an open drawer."""

    serializer_class = CashierSessionSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SESSION_CODES

    @extend_schema(request=MovementSerializer, responses={201: CashierSessionSerializer})
    @idempotent()
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(MovementSerializer(data=request.data))
        session = _session_for(request, public_id)
        cash.add_movement(
            request._request,
            public_id,
            kind=data["kind"],
            amount=data["amount"],
            reason=data["reason"],
        )
        return Response(_session_data(request, session), status=status.HTTP_201_CREATED)


class CloseSessionSerializer(serializers.Serializer):
    counted_cash = serializers.DecimalField(**NON_NEGATIVE)  # type: ignore[arg-type]
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    approval = ApprovalSerializer(required=False)


@extend_schema(tags=["cash"])
class CashSessionCloseView(generics.GenericAPIView):
    """Count the drawer and close it. A difference above the outlet's limit needs a note,
    and a manager (``cash_session.manage``, or their PIN)."""

    serializer_class = CashierSessionSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = SESSION_CODES

    @extend_schema(request=CloseSessionSerializer, responses={200: CashierSessionSerializer})
    @idempotent()
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(CloseSessionSerializer(data=request.data))
        session = _session_for(request, public_id)
        access = require_access(request)
        approved, approver_id = _can_manage(access), None
        if session.status == CashierSession.Status.OPEN and not approved:
            # Checked against the drawer as it is now, before the transaction, so a wrong
            # PIN is counted (ADR 0009). The service re-checks under the lock.
            variance = data["counted_cash"] - cash.session_totals(session).expected_cash
            if cash.variance_needs_approval(session, variance):
                if not data.get("notes", "").strip():
                    raise field_error(
                        "notes", "Explain the difference between the count and what was expected."
                    )
                approver = approve_with_pin(
                    request._request,
                    cash.MANAGE_SESSIONS,
                    outlet_id=session.outlet_id,
                    approval=_approval_dict(data),
                    message=f"The drawer is ₹{abs(variance)} "
                    f"{'short' if variance < 0 else 'over'}. A manager must approve it.",
                    variance=str(variance),
                )
                approved, approver_id = True, approver.user_id
        closed = cash.close_session(
            request._request,
            public_id,
            counted_cash=data["counted_cash"],
            notes=data.get("notes", ""),
            variance_approved=approved,
            approver_user_id=approver_id,
        )
        return Response(_session_data(request, closed))


__all__ = [
    "CashMovementView",
    "CashSessionCloseView",
    "CashSessionDetailView",
    "CashSessionListView",
    "CreditNoteDetailView",
    "CreditNoteIssueView",
    "CreditNoteListView",
    "CreditNotePreviewView",
    "CreditNotePrintView",
    "CurrentSessionView",
    "InvoicePaymentsView",
    "InvoiceVoidView",
    "PaymentReverseView",
]
