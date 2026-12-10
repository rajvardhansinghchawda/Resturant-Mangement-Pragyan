"""Dashboard, reports and day-end API (build plan §11, §13).

    GET  /api/v1/dashboard?outlet=                      dashboard.view
    GET  /api/v1/reports/daily-sales?outlet=&from=&to=  reports.view
    GET  /api/v1/reports/items?...&category=            reports.view
    GET  /api/v1/reports/categories?...                 reports.view
    GET  /api/v1/reports/order-types?...                reports.view
    GET  /api/v1/reports/exceptions?...&kind=&user=     reports.view
    GET  /api/v1/reports/tax?...                        reports.view
    GET  /api/v1/reports/payments?...&method=&cashier=  reports.view
    GET  /api/v1/reports/cash-sessions?...              reports.view or .own_session
    GET  /api/v1/reports/stock-on-hand?outlet=&category=
                                                        reports.inventory
    GET  /api/v1/reports/stock-movements?...&ingredient=&type=
                                                        reports.inventory
    GET  /api/v1/reports/wastage?...&reason=            reports.inventory
    GET  /api/v1/reports/consumption?...                reports.inventory
    GET  /api/v1/reports/kitchen-timing?...&station=    reports.view
    GET  /api/v1/day-end?outlet=&date=                  reports.view
    POST /api/v1/day-end/close                          cash_session.manage [key]
    POST /api/v1/day-end/print                          reports.view

``from`` and ``to`` are business dates (default: today), at most 31 days apart.
``?export=csv`` downloads the whole report (up to 5,000 rows). The outlet is required and
must be one the user works in (403 otherwise, RP7).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenant.idempotency.decorators import idempotent
from apps.tenant.outlets.models import Outlet
from apps.tenant.outlets.views import outlet_for
from apps.tenant.reports import catalog, csv_export, dayend
from apps.tenant.reports.dashboard import dashboard
from common.permissions import HasPermission, IsTenantMember, require_access
from common.validation import field_error

MAX_DAYS = 31
PAGE_SIZE, MAX_PAGE_SIZE = 100, 500
MONEY: dict[str, Any] = {"max_digits": 14, "decimal_places": 2}


def _outlet(request: Request, public_id: Any) -> Outlet:
    if not public_id:
        raise field_error("outlet", "Choose an outlet.")
    return outlet_for(request, public_id, include_inactive=True)


def _date(request: Request, name: str, default: date) -> date:
    raw = request.query_params.get(name)
    if not raw:
        return default
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise field_error(name, "Use a date like 2026-12-31.") from None


def _positive(request: Request, name: str, default: int) -> int:
    raw = request.query_params.get(name)
    if not raw:
        return default
    if not raw.isdigit() or int(raw) < 1:
        raise field_error(name, "Use a whole number from 1.")
    return int(raw)


# --- Dashboard ------------------------------------------------------------------------------


class SalesSerializer(serializers.Serializer):
    gross = serializers.DecimalField(**MONEY)
    discounts = serializers.DecimalField(**MONEY)
    complimentary = serializers.DecimalField(**MONEY)
    net = serializers.DecimalField(**MONEY)
    tax = serializers.DecimalField(**MONEY)
    service_charge = serializers.DecimalField(**MONEY)
    round_off = serializers.DecimalField(**MONEY)
    total_billed = serializers.DecimalField(**MONEY)
    outstanding = serializers.DecimalField(**MONEY)
    aov = serializers.DecimalField(**MONEY)
    invoices = serializers.IntegerField()
    paid_invoices = serializers.IntegerField()
    outstanding_count = serializers.IntegerField()


class CountTotalSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    total = serializers.DecimalField(**MONEY)


class MethodSerializer(serializers.Serializer):
    method = serializers.CharField()
    received = serializers.DecimalField(**MONEY)
    refunded = serializers.DecimalField(**MONEY)
    net = serializers.DecimalField(**MONEY)


class StatusCountSerializer(serializers.Serializer):
    status = serializers.CharField()
    count = serializers.IntegerField()


class DashboardOrdersSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    by_status = StatusCountSerializer(many=True)
    open = serializers.IntegerField()
    open_from_earlier_days = serializers.IntegerField()


class TopItemSerializer(serializers.Serializer):
    name = serializers.CharField()
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3)
    net = serializers.DecimalField(**MONEY)


class LastWeekSerializer(serializers.Serializer):
    business_date = serializers.DateField()
    net = serializers.DecimalField(**MONEY)
    total_billed = serializers.DecimalField(**MONEY)
    invoices = serializers.IntegerField()


class DashboardSerializer(serializers.Serializer):
    business_date = serializers.DateField()
    generated_at = serializers.DateTimeField()
    sales = SalesSerializer()
    refunds = CountTotalSerializer()
    payments = MethodSerializer(many=True)
    collections = serializers.DecimalField(**MONEY)
    orders = DashboardOrdersSerializer()
    top_items = TopItemSerializer(many=True)
    low_stock = serializers.IntegerField()
    last_week = LastWeekSerializer()


OUTLET_PARAM = OpenApiParameter("outlet", str, required=True)


class DashboardView(APIView):
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "dashboard.view"

    @extend_schema(parameters=[OUTLET_PARAM], responses=DashboardSerializer)
    def get(self, request: Request) -> Response:
        outlet = _outlet(request, request.query_params.get("outlet"))
        return Response(DashboardSerializer(dashboard(outlet)).data)


# --- Reports --------------------------------------------------------------------------------


class ColumnSerializer(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()  # type: ignore[assignment]
    kind = serializers.CharField(help_text="text, money, qty, int, date or datetime")
    basis = serializers.CharField(help_text="ACTUAL or CALCULATED")


class SummaryLineSerializer(serializers.Serializer):
    label = serializers.CharField()  # type: ignore[assignment]
    value = serializers.CharField()
    basis = serializers.CharField()


class ReportSerializer(serializers.Serializer):
    report = serializers.CharField()
    code = serializers.CharField()
    title = serializers.CharField()
    outlet_name = serializers.CharField()
    date_from = serializers.DateField(allow_null=True)
    date_to = serializers.DateField(allow_null=True)
    columns = ColumnSerializer(many=True)
    rows = serializers.ListField(child=serializers.DictField())
    totals = serializers.DictField(child=serializers.CharField(), allow_null=True)
    summary = SummaryLineSerializer(many=True)
    notes = serializers.ListField(child=serializers.CharField())
    row_count = serializers.IntegerField()
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()


class ReportView(APIView):
    """One report. ``definition`` is set per URL (urls.py)."""

    permission_classes = [IsTenantMember, HasPermission]
    definition: catalog.Definition | None = None  # as_view needs the attribute

    @property
    def required_permission(self) -> str | tuple[str, ...]:
        assert self.definition is not None  # noqa: S101 - set by urls.py
        return self.definition.permission

    @extend_schema(
        parameters=[
            OUTLET_PARAM,
            OpenApiParameter("from", date),
            OpenApiParameter("to", date),
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int),
            OpenApiParameter("export", str, enum=["csv"]),
        ],
        responses=ReportSerializer,
    )
    def get(self, request: Request) -> HttpResponse:
        definition = self.definition
        assert definition is not None  # noqa: S101 - set by urls.py
        outlet = _outlet(request, request.query_params.get("outlet"))
        end = _date(request, "to", catalog.today(outlet))
        start = _date(request, "from", end)
        if definition.uses_dates:
            if start > end:
                raise field_error("from", "The start date is after the end date.")
            if (end - start).days >= MAX_DAYS:
                raise field_error("from", f"Narrow the range to {MAX_DAYS} days or fewer.")
        access = require_access(request)
        params = catalog.Params(
            outlet=outlet,
            start=start,
            end=end,
            filters={k: request.query_params.get(k, "").strip() for k in definition.filters},
            # A cashier (own_session only) sees only their own drawers (§13.3).
            own_user_id=None if access.has("reports.view") else access.user_id,
        )
        report = definition.build(params)
        if request.query_params.get("export") == "csv":
            name = f"{definition.slug}-{outlet.code}-{start}-to-{end}.csv"
            return csv_export.response(report, outlet, name)
        page = _positive(request, "page", 1)
        size = min(_positive(request, "page_size", PAGE_SIZE), MAX_PAGE_SIZE)
        first = (page - 1) * size
        body = {
            "report": definition.slug,
            "code": definition.code,
            "title": definition.title,
            "outlet_name": outlet.name,
            "date_from": start if definition.uses_dates else None,
            "date_to": end if definition.uses_dates else None,
            "columns": [c.__dict__ for c in report.columns],
            "rows": list(report.rows[first : first + size]),
            "totals": report.totals,
            "summary": report.summary,
            "notes": report.notes,
            "row_count": len(report.rows),
            "page": page,
            "page_size": size,
        }
        return Response(body)


# --- Day-end ---------------------------------------------------------------------------------


class DayEndSerializer(serializers.Serializer):
    business_date = serializers.DateField()
    outlet_name = serializers.CharField()
    status = serializers.CharField(help_text="OPEN or CLOSED")
    summary = serializers.DictField(help_text="The Z-report figures as they are now")
    blockers = serializers.DictField(allow_null=True)
    close = serializers.DictField(allow_null=True)
    changes = serializers.ListField(
        child=serializers.DictField(), help_text="Figures that changed since the close"
    )
    duplicate = serializers.BooleanField(required=False)


def _day_end_body(outlet: Outlet, day: date, **extra: Any) -> dict[str, Any]:
    found = dayend.day_end(outlet, day)
    close = found["close"]
    if close:
        close = {
            **close,
            "public_id": str(close["public_id"]),
            "closed_at": serializers.DateTimeField().to_representation(close["closed_at"]),
        }
    return {**found, "business_date": found["business_date"].isoformat(), "close": close, **extra}


class DayEndView(APIView):
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "reports.view"

    @extend_schema(
        parameters=[OUTLET_PARAM, OpenApiParameter("date", date)], responses=DayEndSerializer
    )
    def get(self, request: Request) -> Response:
        outlet = _outlet(request, request.query_params.get("outlet"))
        return Response(_day_end_body(outlet, _date(request, "date", catalog.today(outlet))))


class CarryOverSerializer(serializers.Serializer):
    order = serializers.UUIDField()
    reason = serializers.CharField(max_length=200)


class DayCloseRequestSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    business_date = serializers.DateField()
    carry_over = CarryOverSerializer(many=True, required=False, default=list)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class DayCloseView(APIView):
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "cash_session.manage"

    @extend_schema(request=DayCloseRequestSerializer, responses={201: DayEndSerializer})
    @idempotent()
    def post(self, request: Request) -> Response:
        serializer = DayCloseRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        outlet = _outlet(request, data["outlet"])
        dayend.close_day(
            request,
            outlet,
            data["business_date"],
            carry_over={str(c["order"]): c["reason"] for c in data["carry_over"]},
            note=data["note"],
        )
        return Response(_day_end_body(outlet, data["business_date"]), status=201)


class DayPrintRequestSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    business_date = serializers.DateField()


class DayPrintView(APIView):
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "reports.view"

    @extend_schema(request=DayPrintRequestSerializer, responses=DayEndSerializer)
    def post(self, request: Request) -> Response:
        serializer = DayPrintRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        outlet = _outlet(request, data["outlet"])
        duplicate = dayend.record_print(request, outlet, data["business_date"])
        return Response(_day_end_body(outlet, data["business_date"], duplicate=duplicate))
