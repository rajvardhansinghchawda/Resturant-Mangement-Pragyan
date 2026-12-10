"""Restaurant set-up endpoints (build plan §7, PRD SET-01, SET-04, SET-05, SET-09).

    GET    /api/v1/settings/profile/                        any member
    PATCH  /api/v1/settings/profile/                        settings.manage (send "version")
    POST   /api/v1/settings/tax-verification                settings.manage {"verified": true}
    GET    /api/v1/settings/tax-configurations/             any member
    POST   /api/v1/settings/tax-configurations/             settings.manage
    PATCH  /api/v1/settings/tax-configurations/{id}/        settings.manage
    GET    /api/v1/settings/tax-categories/                 any member
    POST   /api/v1/settings/tax-categories/                 settings.manage (optional first rate)
    GET    /api/v1/settings/tax-categories/{id}/            any member
    PATCH  /api/v1/settings/tax-categories/{id}/            settings.manage (send "version")
    POST   /api/v1/settings/tax-categories/{id}/rates/      settings.manage
    PATCH  /api/v1/settings/tax-rates/{id}/                 settings.manage
    GET    /api/v1/settings/invoice-series/?outlet=         settings.manage
    PATCH  /api/v1/settings/invoice-series/{id}/            settings.manage (prefix, "version")
    GET    /api/v1/settings/go-live/                        settings.manage

Reads that the POS needs (profile for the bill header, tax categories for the item form)
are open to every member; changes need ``settings.manage`` (Owner, Admin).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import Prefetch
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from apps.tenant.outlets.models import Outlet
from apps.tenant.outlets.views import outlet_for
from apps.tenant.restaurant import services
from apps.tenant.restaurant.models import (
    TEMPLATE_NOTE,
    InvoiceSeries,
    RegistrationType,
    RestaurantProfile,
    TaxCategory,
    TaxConfiguration,
    TaxRate,
)
from common.errors import ApiError, ErrorCode
from common.india import STATE_CHOICES
from common.numbering import format_number
from common.pagination import StandardPagination
from common.permissions import HasPermission, IsTenantMember

# --- Serializers ---------------------------------------------------------------------


class ProfileSerializer(serializers.ModelSerializer):
    tax_verified = serializers.SerializerMethodField()

    class Meta:
        model = RestaurantProfile
        fields = [
            "legal_name",
            "brand_name",
            "logo_url",
            "brand_color",
            "gstin",
            "state_code",
            "address",
            "city",
            "pincode",
            "fssai_no",
            "phone",
            "email",
            "currency",
            "timezone",
            "placeholder_fields",
            "tax_verified",
            "tax_verified_at",
            "version",
        ]
        read_only_fields = fields

    def get_tax_verified(self, obj: RestaurantProfile) -> bool:
        return obj.tax_verified_at is not None


class ProfileUpdateSerializer(serializers.Serializer):
    legal_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    brand_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    logo_url = serializers.URLField(required=False, allow_blank=True)
    brand_color = serializers.CharField(max_length=7, required=False, allow_blank=True)
    gstin = serializers.CharField(max_length=15, required=False, allow_blank=True)
    state_code = serializers.ChoiceField(choices=STATE_CHOICES, required=False, allow_blank=True)
    address = serializers.CharField(required=False, allow_blank=True)
    city = serializers.CharField(max_length=80, required=False, allow_blank=True)
    pincode = serializers.CharField(max_length=6, required=False, allow_blank=True)
    fssai_no = serializers.CharField(max_length=14, required=False, allow_blank=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    timezone = serializers.CharField(max_length=64, required=False)
    version = serializers.IntegerField()


class TaxVerificationSerializer(serializers.Serializer):
    verified = serializers.BooleanField()


class TaxConfigurationSerializer(serializers.ModelSerializer):
    outlet: Any = serializers.SlugRelatedField(
        slug_field="public_id", read_only=True, allow_null=True
    )
    document_title = serializers.SerializerMethodField()

    class Meta:
        model = TaxConfiguration
        fields = [
            "public_id",
            "outlet",
            "registration_type",
            "prices_include_tax",
            "effective_from",
            "effective_to",
            "document_title",
        ]
        read_only_fields = fields

    def get_document_title(self, obj: TaxConfiguration) -> str:
        """What the printed bill is called under this configuration."""
        if obj.registration_type == RegistrationType.REGULAR:
            return "Tax Invoice"
        if obj.registration_type == RegistrationType.COMPOSITION:
            return "Bill of Supply"
        return "Bill"


class TaxConfigurationCreateSerializer(serializers.Serializer):
    outlet = serializers.UUIDField(required=False, allow_null=True, help_text="Empty = business")
    registration_type = serializers.ChoiceField(choices=RegistrationType.choices)
    prices_include_tax = serializers.BooleanField(default=False)
    effective_from = serializers.DateField()
    effective_to = serializers.DateField(required=False, allow_null=True)
    close_previous = serializers.BooleanField(
        default=False, help_text="End the current open-ended period the day before"
    )


class TaxConfigurationUpdateSerializer(serializers.Serializer):
    registration_type = serializers.ChoiceField(choices=RegistrationType.choices, required=False)
    prices_include_tax = serializers.BooleanField(required=False)
    effective_from = serializers.DateField(required=False)
    effective_to = serializers.DateField(required=False, allow_null=True)


class TaxRateSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaxRate
        fields = ["public_id", "cgst", "sgst", "igst", "cess", "effective_from", "effective_to"]
        read_only_fields = fields


class TaxCategorySerializer(serializers.ModelSerializer):
    rates = TaxRateSerializer(many=True, read_only=True)
    current_rate = serializers.SerializerMethodField()
    template_note = serializers.SerializerMethodField()

    class Meta:
        model = TaxCategory
        fields = [
            "public_id",
            "name",
            "hsn_sac",
            "description",
            "is_template",
            "template_note",
            "is_active",
            "current_rate",
            "rates",
            "version",
        ]
        read_only_fields = fields

    @extend_schema_field(TaxRateSerializer(allow_null=True))
    def get_current_rate(self, obj: TaxCategory) -> dict[str, Any] | None:
        from django.utils import timezone

        today = timezone.localdate()
        for rate in obj.rates.all():  # prefetched, ordered by effective_from
            if rate.effective_from <= today and (
                rate.effective_to is None or rate.effective_to >= today
            ):
                return dict(TaxRateSerializer(rate).data)
        return None

    def get_template_note(self, obj: TaxCategory) -> str:
        return TEMPLATE_NOTE if obj.is_template else ""


class _RateFields(serializers.Serializer):
    cgst = serializers.DecimalField(max_digits=7, decimal_places=4, min_value=0, max_value=100)
    sgst = serializers.DecimalField(max_digits=7, decimal_places=4, min_value=0, max_value=100)
    igst = serializers.DecimalField(max_digits=7, decimal_places=4, min_value=0, max_value=100)
    cess = serializers.DecimalField(
        max_digits=7, decimal_places=4, min_value=0, max_value=100, default=Decimal("0")
    )
    effective_from = serializers.DateField()
    effective_to = serializers.DateField(required=False, allow_null=True)


class TaxRateCreateSerializer(_RateFields):
    close_previous = serializers.BooleanField(default=False)


class TaxRateUpdateSerializer(_RateFields):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.required = False


class TaxCategoryCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    hsn_sac = serializers.CharField(max_length=8, required=False, allow_blank=True, default="")
    description = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default=""
    )
    rate = _RateFields(required=False, help_text="The first rate (optional)")


class TaxCategoryUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80, required=False)
    hsn_sac = serializers.CharField(max_length=8, required=False, allow_blank=True)
    description = serializers.CharField(max_length=200, required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    version = serializers.IntegerField()


class InvoiceSeriesSerializer(serializers.ModelSerializer):
    outlet: Any = serializers.SlugRelatedField(slug_field="public_id", read_only=True)
    next_document_number = serializers.SerializerMethodField()
    prefix_locked = serializers.SerializerMethodField()

    class Meta:
        model = InvoiceSeries
        fields = [
            "public_id",
            "outlet",
            "kind",
            "fy",
            "prefix",
            "next_number",
            "next_document_number",
            "prefix_locked",
            "version",
        ]
        read_only_fields = fields

    def get_next_document_number(self, obj: InvoiceSeries) -> str:
        return format_number(obj.prefix, obj.fy, obj.next_number)

    def get_prefix_locked(self, obj: InvoiceSeries) -> bool:
        return obj.has_issued


class InvoiceSeriesUpdateSerializer(serializers.Serializer):
    prefix = serializers.CharField(max_length=12)
    version = serializers.IntegerField()


class GoLiveCheckSerializer(serializers.Serializer):
    code = serializers.CharField()
    label = serializers.CharField()  # type: ignore[assignment]  # DRF pops declared fields
    ok = serializers.BooleanField()
    required = serializers.BooleanField()  # type: ignore[assignment]
    detail = serializers.CharField()


class GoLiveSerializer(serializers.Serializer):
    ready = serializers.BooleanField()
    checks = GoLiveCheckSerializer(many=True)


def _validated(serializer_class: type[serializers.Serializer], data: Any) -> dict[str, Any]:
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


# --- Views ---------------------------------------------------------------------------


@extend_schema(tags=["settings"])
class ProfileView(generics.GenericAPIView):
    serializer_class = ProfileSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"patch": "settings.manage"}

    def get(self, request: Request) -> Response:
        return Response(ProfileSerializer(services.get_profile()).data)

    @extend_schema(request=ProfileUpdateSerializer, responses={200: ProfileSerializer})
    def patch(self, request: Request) -> Response:
        data = _validated(ProfileUpdateSerializer, request.data)
        version = data.pop("version")
        profile = services.update_profile(request._request, version, data)
        return Response(ProfileSerializer(profile).data)


@extend_schema(tags=["settings"])
class TaxVerificationView(generics.GenericAPIView):
    """Tick (or untick) "Tax setup verified". Any later tax change unticks it."""

    serializer_class = ProfileSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "settings.manage"

    @extend_schema(request=TaxVerificationSerializer, responses={200: ProfileSerializer})
    def post(self, request: Request) -> Response:
        data = _validated(TaxVerificationSerializer, request.data)
        profile = services.set_tax_verified(request._request, data["verified"])
        return Response(ProfileSerializer(profile).data)


@extend_schema(tags=["settings"])
class TaxConfigurationListView(generics.ListCreateAPIView):
    serializer_class = TaxConfigurationSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"post": "settings.manage"}
    pagination_class = StandardPagination

    def get_queryset(self) -> Any:
        return TaxConfiguration.objects.select_related("outlet").order_by(
            "outlet_id", "-effective_from"
        )

    @extend_schema(
        request=TaxConfigurationCreateSerializer, responses={201: TaxConfigurationSerializer}
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(TaxConfigurationCreateSerializer, request.data)
        close_previous = data.pop("close_previous")
        outlet_id = data.pop("outlet", None)
        data["outlet"] = outlet_for(request, outlet_id) if outlet_id else None
        config = services.create_tax_configuration(
            request._request, data, close_previous=close_previous
        )
        return Response(TaxConfigurationSerializer(config).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["settings"])
class TaxConfigurationDetailView(generics.GenericAPIView):
    serializer_class = TaxConfigurationSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "settings.manage"

    @extend_schema(
        request=TaxConfigurationUpdateSerializer, responses={200: TaxConfigurationSerializer}
    )
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = _validated(TaxConfigurationUpdateSerializer, request.data)
        config = services.update_tax_configuration(request._request, public_id, data)
        return Response(TaxConfigurationSerializer(config).data)


def _categories() -> Any:
    return TaxCategory.objects.prefetch_related(
        Prefetch("rates", queryset=TaxRate.objects.order_by("effective_from"))
    )


@extend_schema(
    tags=["settings"],
    parameters=[OpenApiParameter("include_inactive", bool, required=False)],
)
class TaxCategoryListView(generics.ListCreateAPIView):
    serializer_class = TaxCategorySerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"post": "settings.manage"}
    pagination_class = StandardPagination

    def get_queryset(self) -> Any:
        qs = _categories()
        if self.request.query_params.get("include_inactive") not in ("true", "1"):
            qs = qs.filter(is_active=True)
        return qs

    @extend_schema(request=TaxCategoryCreateSerializer, responses={201: TaxCategorySerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(TaxCategoryCreateSerializer, request.data)
        rate = data.pop("rate", None)
        category = services.create_tax_category(
            request._request, data, dict(rate) if rate else None
        )
        return Response(
            TaxCategorySerializer(_categories().get(pk=category.pk)).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(tags=["settings"])
class TaxCategoryDetailView(generics.GenericAPIView):
    serializer_class = TaxCategorySerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"patch": "settings.manage"}

    def get(self, request: Request, public_id: UUID) -> Response:
        category = _categories().filter(public_id=public_id).first()
        if category is None:
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
        return Response(TaxCategorySerializer(category).data)

    @extend_schema(request=TaxCategoryUpdateSerializer, responses={200: TaxCategorySerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = _validated(TaxCategoryUpdateSerializer, request.data)
        version = data.pop("version")
        category = services.update_tax_category(request._request, public_id, version, data)
        return Response(TaxCategorySerializer(_categories().get(pk=category.pk)).data)


@extend_schema(tags=["settings"])
class TaxRateCreateView(generics.GenericAPIView):
    serializer_class = TaxRateSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "settings.manage"

    @extend_schema(request=TaxRateCreateSerializer, responses={201: TaxRateSerializer})
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(TaxRateCreateSerializer, request.data)
        close_previous = data.pop("close_previous")
        rate = services.create_tax_rate(
            request._request, public_id, data, close_previous=close_previous
        )
        return Response(TaxRateSerializer(rate).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["settings"])
class TaxRateDetailView(generics.GenericAPIView):
    serializer_class = TaxRateSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "settings.manage"

    @extend_schema(request=TaxRateUpdateSerializer, responses={200: TaxRateSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = _validated(TaxRateUpdateSerializer, request.data)
        rate = services.update_tax_rate(request._request, public_id, data)
        return Response(TaxRateSerializer(rate).data)


@extend_schema(
    tags=["settings"],
    parameters=[OpenApiParameter("outlet", UUID, required=False)],
)
class InvoiceSeriesListView(generics.ListAPIView):
    """Series rows, newest financial year first. Opening this list makes sure every
    active outlet has this year's rows, so the owner can set prefixes before the first
    bill."""

    serializer_class = InvoiceSeriesSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "settings.manage"
    pagination_class = StandardPagination

    def get_queryset(self) -> Any:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return InvoiceSeries.objects.none()
        qs = InvoiceSeries.objects.select_related("outlet").order_by("outlet__name", "-fy", "kind")
        outlet_id = self.request.query_params.get("outlet")
        if outlet_id:
            outlet = outlet_for(self.request, outlet_id)
            services.ensure_outlet_setup(outlet)
            return qs.filter(outlet=outlet)
        for outlet in Outlet.objects.filter(is_active=True):
            services.ensure_outlet_setup(outlet)
        return qs


@extend_schema(tags=["settings"])
class InvoiceSeriesDetailView(generics.GenericAPIView):
    serializer_class = InvoiceSeriesSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "settings.manage"

    @extend_schema(request=InvoiceSeriesUpdateSerializer, responses={200: InvoiceSeriesSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = _validated(InvoiceSeriesUpdateSerializer, request.data)
        series = services.update_series_prefix(
            request._request, public_id, data["version"], data["prefix"]
        )
        return Response(InvoiceSeriesSerializer(series).data)


@extend_schema(tags=["settings"])
class GoLiveView(generics.GenericAPIView):
    """The go-live checklist (PRD SET-09). ``ready`` is true when every required check
    passes."""

    serializer_class = GoLiveSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "settings.manage"

    def get(self, request: Request) -> Response:
        checks = services.go_live_checklist()
        return Response(
            GoLiveSerializer(
                {
                    "ready": all(c.ok for c in checks if c.required),
                    "checks": [c.__dict__ for c in checks],
                }
            ).data
        )
