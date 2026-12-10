"""Outlets, outlet settings, areas, tables and kitchen stations.

    GET    /api/v1/outlets/                     any member     outlets you work in
           ?include_inactive=true               settings.manage  every outlet
    POST   /api/v1/outlets/                     settings.manage
    GET    /api/v1/outlets/{id}/                any member with access to the outlet
    PATCH  /api/v1/outlets/{id}/                settings.manage  (send "version")
    GET    /api/v1/outlets/{id}/settings/       any member with access to the outlet
    PATCH  /api/v1/outlets/{id}/settings/       settings.manage  (send "version")
    GET    /api/v1/areas/?outlet=               any member (their outlets)
    POST   /api/v1/areas/                       settings.manage
    PATCH  /api/v1/areas/{id}/                  settings.manage
    ... the same for /api/v1/tables/ and /api/v1/stations/

Removing an outlet, area, table or station = PATCH ``{"is_active": false}``; nothing is
deleted. Writes go through ``services`` (validation, version check, audit).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Model
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from apps.tenant.access.context import accessible_outlets
from apps.tenant.outlets import services
from apps.tenant.outlets.models import Area, KitchenStation, Outlet, RestaurantTable
from apps.tenant.restaurant import services as restaurant_services
from apps.tenant.restaurant.models import OutletSettings, TaxCategory
from common.errors import ApiError, ErrorCode
from common.india import STATE_CHOICES
from common.pagination import StandardPagination
from common.permissions import (
    HasPermission,
    IsTenantMember,
    check_outlet,
    filter_by_outlets,
    require_access,
)

# --- Serializers ---------------------------------------------------------------------


class OutletSerializer(serializers.ModelSerializer):
    class Meta:
        model = Outlet
        fields = [
            "public_id",
            "code",
            "name",
            "address",
            "city",
            "state_code",
            "pincode",
            "gstin",
            "phone",
            "timezone",
            "business_day_cutoff",
            "opening_hours",
            "is_active",
            "version",
        ]
        read_only_fields = fields  # output only; writes use OutletWriteSerializer


class OutletWriteSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=20)
    name = serializers.CharField(max_length=120)
    address = serializers.CharField(required=False, allow_blank=True)
    city = serializers.CharField(max_length=80, required=False, allow_blank=True)
    state_code = serializers.ChoiceField(choices=STATE_CHOICES, required=False, allow_blank=True)
    pincode = serializers.CharField(max_length=6, required=False, allow_blank=True)
    gstin = serializers.CharField(max_length=15, required=False, allow_blank=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    timezone = serializers.CharField(max_length=64, required=False)
    business_day_cutoff = serializers.TimeField(required=False)
    opening_hours = serializers.DictField(required=False)


class OutletUpdateSerializer(OutletWriteSerializer):
    code = serializers.CharField(max_length=20, required=False)
    name = serializers.CharField(max_length=120, required=False)
    is_active = serializers.BooleanField(required=False)
    version = serializers.IntegerField()


class OutletUpdateResultSerializer(OutletSerializer):
    warnings = serializers.ListField(child=serializers.CharField(), read_only=True)

    class Meta(OutletSerializer.Meta):
        fields = [*OutletSerializer.Meta.fields, "warnings"]


class OutletSettingsSerializer(serializers.ModelSerializer):
    outlet: Any = serializers.SlugRelatedField(slug_field="public_id", read_only=True)
    service_charge_tax_category: Any = serializers.SlugRelatedField(
        slug_field="public_id", read_only=True, allow_null=True
    )
    payment_methods = serializers.ListField(child=serializers.CharField())

    class Meta:
        model = OutletSettings
        exclude = ["id", "created_at"]
        read_only_fields = [
            f.name for f in OutletSettings._meta.fields if f.name not in ("id", "created_at")
        ]


class OutletSettingsUpdateSerializer(serializers.ModelSerializer):
    service_charge_tax_category: Any = serializers.SlugRelatedField(
        slug_field="public_id",
        queryset=TaxCategory.objects.all(),
        required=False,
        allow_null=True,
    )
    payment_methods = serializers.ListField(child=serializers.CharField(), required=False)
    version = serializers.IntegerField()

    class Meta:
        model = OutletSettings
        exclude = ["id", "outlet", "created_at", "updated_at"]
        extra_kwargs = {"version": {"required": True}}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name != "version":
                field.required = False


class AreaSerializer(serializers.ModelSerializer):
    outlet: Any = serializers.SlugRelatedField(slug_field="public_id", read_only=True)

    class Meta:
        model = Area
        fields = ["public_id", "outlet", "name", "sort_order", "is_active", "version"]
        read_only_fields = fields  # output only


class TableSerializer(serializers.ModelSerializer):
    outlet: Any = serializers.SlugRelatedField(slug_field="public_id", read_only=True)
    area: Any = serializers.SlugRelatedField(
        slug_field="public_id", read_only=True, allow_null=True
    )

    class Meta:
        model = RestaurantTable
        fields = [
            "public_id",
            "outlet",
            "area",
            "code",
            "seats",
            "sort_order",
            "is_active",
            "version",
        ]
        read_only_fields = fields  # output only


class StationSerializer(serializers.ModelSerializer):
    outlet: Any = serializers.SlugRelatedField(slug_field="public_id", read_only=True)

    class Meta:
        model = KitchenStation
        fields = ["public_id", "outlet", "name", "is_default", "sort_order", "is_active", "version"]
        read_only_fields = fields  # output only


class _OutletChildCreate(serializers.Serializer):
    outlet = serializers.UUIDField()


class AreaCreateSerializer(_OutletChildCreate):
    name = serializers.CharField(max_length=60)
    sort_order = serializers.IntegerField(min_value=0, required=False, default=0)


class AreaUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=60, required=False)
    sort_order = serializers.IntegerField(min_value=0, required=False)
    is_active = serializers.BooleanField(required=False)
    version = serializers.IntegerField()


class TableCreateSerializer(_OutletChildCreate):
    code = serializers.CharField(max_length=20)
    area = serializers.UUIDField(required=False, allow_null=True)
    seats = serializers.IntegerField(min_value=1, max_value=99, required=False, default=4)
    sort_order = serializers.IntegerField(min_value=0, required=False, default=0)


class TableUpdateSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=20, required=False)
    area = serializers.UUIDField(required=False, allow_null=True)
    seats = serializers.IntegerField(min_value=1, max_value=99, required=False)
    sort_order = serializers.IntegerField(min_value=0, required=False)
    is_active = serializers.BooleanField(required=False)
    version = serializers.IntegerField()


class StationCreateSerializer(_OutletChildCreate):
    name = serializers.CharField(max_length=60)
    is_default = serializers.BooleanField(required=False, default=False)
    sort_order = serializers.IntegerField(min_value=0, required=False, default=0)


class StationUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=60, required=False)
    is_default = serializers.BooleanField(required=False)
    sort_order = serializers.IntegerField(min_value=0, required=False)
    is_active = serializers.BooleanField(required=False)
    version = serializers.IntegerField()


# --- Helpers -------------------------------------------------------------------------


def _validated(serializer_class: type[serializers.Serializer], data: Any) -> dict[str, Any]:
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def outlet_for(request: Request, public_id: Any, *, include_inactive: bool = False) -> Outlet:
    """The outlet with this public_id; 404 if unknown, 403 if the user doesn't work there."""
    qs = Outlet.objects.all() if include_inactive else Outlet.objects.filter(is_active=True)
    try:
        outlet = qs.filter(public_id=public_id).first()
    except (ValueError, DjangoValidationError):
        outlet = None
    if outlet is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    check_outlet(request, outlet.pk)
    return outlet


def _can_manage(request: Request) -> bool:
    return bool(require_access(request).has("settings.manage"))


def _area_for(outlet_id: int, public_id: UUID | None) -> Area | None:
    if public_id is None:
        return None
    area = Area.objects.filter(public_id=public_id, outlet_id=outlet_id).first()
    if area is None:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "Some fields are invalid.",
            details={"field_errors": {"area": ["Unknown area for this outlet."]}},
        )
    return area


OUTLET_PARAM = OpenApiParameter("outlet", UUID, required=False, description="Outlet public_id")


# --- Outlets -------------------------------------------------------------------------


@extend_schema(
    tags=["outlets"],
    parameters=[
        OpenApiParameter(
            "include_inactive", bool, required=False, description="Needs settings.manage"
        )
    ],
)
class OutletListView(generics.ListCreateAPIView):
    """Outlets the current user works in (Owner and Admin: all active outlets)."""

    serializer_class = OutletSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"post": "settings.manage"}
    pagination_class = StandardPagination

    def get_queryset(self) -> Any:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return Outlet.objects.none()
        if self.request.query_params.get("include_inactive") in ("true", "1"):
            if not _can_manage(self.request):
                raise ApiError(
                    ErrorCode.PERMISSION_DENIED,
                    "You don't have permission to do this.",
                    details={"permission": "settings.manage"},
                )
            return Outlet.objects.all()
        return accessible_outlets(require_access(self.request))

    @extend_schema(request=OutletWriteSerializer, responses={201: OutletSerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(OutletWriteSerializer, request.data)
        outlet = services.create_outlet(
            request._request, data, actor_user_id=require_access(request).user_id
        )
        return Response(OutletSerializer(outlet).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["outlets"])
class OutletDetailView(generics.GenericAPIView):
    """One outlet. Another outlet of this tenant -> 403 outlet_forbidden; an outlet of
    another tenant isn't in this schema at all -> 404."""

    serializer_class = OutletSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"patch": "settings.manage"}

    def get(self, request: Request, public_id: UUID) -> Response:
        outlet = outlet_for(request, public_id, include_inactive=_can_manage(request))
        return Response(OutletSerializer(outlet).data)

    @extend_schema(request=OutletUpdateSerializer, responses={200: OutletUpdateResultSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = _validated(OutletUpdateSerializer, request.data)
        version = data.pop("version")
        outlet, warnings = services.update_outlet(request._request, public_id, version, data)
        return Response({**OutletSerializer(outlet).data, "warnings": warnings})


@extend_schema(tags=["outlets"])
class OutletSettingsView(generics.GenericAPIView):
    """Settings of one outlet: rounding, service charge, staff limits, thresholds."""

    serializer_class = OutletSettingsSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"patch": "settings.manage"}

    def get(self, request: Request, public_id: UUID) -> Response:
        outlet = outlet_for(request, public_id)
        return Response(OutletSettingsSerializer(restaurant_services.settings_for(outlet)).data)

    @extend_schema(
        request=OutletSettingsUpdateSerializer, responses={200: OutletSettingsSerializer}
    )
    def patch(self, request: Request, public_id: UUID) -> Response:
        outlet = outlet_for(request, public_id)
        data = _validated(OutletSettingsUpdateSerializer, request.data)
        version = data.pop("version")
        settings = restaurant_services.update_outlet_settings(
            request._request, outlet, version, data
        )
        return Response(OutletSettingsSerializer(settings).data)


# --- Areas, tables, stations -----------------------------------------------------------


class _OutletChildList(generics.ListCreateAPIView):
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"post": "settings.manage"}
    pagination_class = StandardPagination
    model: type[Model]

    def get_queryset(self) -> Any:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return self.model._default_manager.none()
        qs = self.model._default_manager.select_related("outlet").filter(outlet__is_active=True)
        outlet = self.request.query_params.get("outlet")
        if outlet:
            qs = qs.filter(outlet=outlet_for(self.request, outlet))
        if self.request.query_params.get("include_inactive") not in ("true", "1"):
            qs = qs.filter(is_active=True)
        return filter_by_outlets(qs, self.request)


class _OutletChildDetail(generics.GenericAPIView):
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"patch": "settings.manage"}
    model: type[Model]

    def get_child(self, public_id: UUID) -> Any:
        obj: Any = self.model._default_manager.filter(public_id=public_id).first()
        if obj is None:
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
        check_outlet(self.request, obj.outlet_id)
        return obj

    def get(self, request: Request, public_id: UUID) -> Response:
        return Response(self.get_serializer(self.get_child(public_id)).data)


@extend_schema(tags=["floor"], parameters=[OUTLET_PARAM])
class AreaListView(_OutletChildList):
    serializer_class = AreaSerializer
    model = Area

    @extend_schema(request=AreaCreateSerializer, responses={201: AreaSerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(AreaCreateSerializer, request.data)
        outlet = outlet_for(request, data.pop("outlet"))
        area = services.create_area(request._request, outlet, data)
        return Response(AreaSerializer(area).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["floor"])
class AreaDetailView(_OutletChildDetail):
    serializer_class = AreaSerializer
    model = Area

    @extend_schema(request=AreaUpdateSerializer, responses={200: AreaSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        area = self.get_child(public_id)
        data = _validated(AreaUpdateSerializer, request.data)
        version = data.pop("version")
        return Response(
            AreaSerializer(services.update_area(request._request, area, version, data)).data
        )


@extend_schema(tags=["floor"], parameters=[OUTLET_PARAM])
class TableListView(_OutletChildList):
    serializer_class = TableSerializer
    model = RestaurantTable

    def get_queryset(self) -> Any:
        return super().get_queryset().select_related("area")

    @extend_schema(request=TableCreateSerializer, responses={201: TableSerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(TableCreateSerializer, request.data)
        outlet = outlet_for(request, data.pop("outlet"))
        data["area"] = _area_for(outlet.pk, data.get("area"))
        table = services.create_table(request._request, outlet, data)
        return Response(TableSerializer(table).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["floor"])
class TableDetailView(_OutletChildDetail):
    serializer_class = TableSerializer
    model = RestaurantTable

    @extend_schema(request=TableUpdateSerializer, responses={200: TableSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        table = self.get_child(public_id)
        data = _validated(TableUpdateSerializer, request.data)
        version = data.pop("version")
        if "area" in data:
            data["area"] = _area_for(table.outlet_id, data["area"])
        return Response(
            TableSerializer(services.update_table(request._request, table, version, data)).data
        )


@extend_schema(tags=["floor"], parameters=[OUTLET_PARAM])
class StationListView(_OutletChildList):
    serializer_class = StationSerializer
    model = KitchenStation

    @extend_schema(request=StationCreateSerializer, responses={201: StationSerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(StationCreateSerializer, request.data)
        outlet = outlet_for(request, data.pop("outlet"))
        station = services.create_station(request._request, outlet, data)
        return Response(StationSerializer(station).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["floor"])
class StationDetailView(_OutletChildDetail):
    serializer_class = StationSerializer
    model = KitchenStation

    @extend_schema(request=StationUpdateSerializer, responses={200: StationSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        station = self.get_child(public_id)
        data = _validated(StationUpdateSerializer, request.data)
        version = data.pop("version")
        updated = services.update_station(request._request, station, version, data)
        return Response(StationSerializer(updated).data)
