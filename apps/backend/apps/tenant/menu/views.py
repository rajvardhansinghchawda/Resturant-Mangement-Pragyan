"""Menu endpoints (build plan §8, PRD MENU-01..11).

    GET    /api/v1/menu/categories/                          menu.view
    POST   /api/v1/menu/categories/                          menu.edit
    GET    /api/v1/menu/categories/{id}/                     menu.view
    PATCH  /api/v1/menu/categories/{id}/                     menu.edit  (send "version")
    GET    /api/v1/menu/items/?search=&category=&status=     menu.view  (paginated)
    POST   /api/v1/menu/items/                               menu.edit
    GET    /api/v1/menu/items/{id}/                          menu.view
    PATCH  /api/v1/menu/items/{id}/                          menu.edit  (send "version")
    PATCH  /api/v1/menu/items/{id}/availability              menu.availability (86 / back)
    PATCH  /api/v1/menu/items/{id}/outlets/{outlet_id}/      menu.edit  (outlet price, station)
    GET    /api/v1/menu/modifier-groups/                     menu.view
    POST   /api/v1/menu/modifier-groups/                     menu.edit
    GET    /api/v1/menu/modifier-groups/{id}/                menu.view
    PATCH  /api/v1/menu/modifier-groups/{id}/                menu.edit  (send "version")
    POST   /api/v1/menu/import                               menu.edit  (CSV, multipart)
    GET    /api/v1/menu/pos-menu/?outlet=                    menu.view  (ETag / 304)

Variants are written with their item (``variants`` = the full list) and options with
their group (``options``), so one save is one transaction and one audit trail.
Per-outlet actions also check that the user works in that outlet.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import Prefetch, Q
from django.http import HttpResponse
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_field,
)
from rest_framework import generics, serializers, status
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from apps.tenant.access.context import accessible_outlets
from apps.tenant.menu import csv_import, pos, services
from apps.tenant.menu.models import (
    FoodType,
    MenuCategory,
    MenuItem,
    MenuItemModifierGroup,
    MenuItemVariant,
    ModifierGroup,
    ModifierOption,
)
from apps.tenant.outlets.models import KitchenStation
from apps.tenant.outlets.views import outlet_for
from apps.tenant.restaurant.models import TaxCategory
from common.errors import ApiError, ErrorCode
from common.pagination import StandardPagination
from common.permissions import HasPermission, IsTenantMember, require_access

# --- Serializers: read ---------------------------------------------------------------


class CategorySerializer(serializers.ModelSerializer):
    item_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = MenuCategory
        fields = ["public_id", "name", "sort_order", "is_active", "item_count", "version"]
        read_only_fields = fields


class CategoryUpdateResultSerializer(CategorySerializer):
    warnings = serializers.ListField(child=serializers.CharField(), read_only=True)

    class Meta(CategorySerializer.Meta):
        fields = [*CategorySerializer.Meta.fields, "warnings"]


class VariantSerializer(serializers.ModelSerializer):
    class Meta:
        model = MenuItemVariant
        fields = ["public_id", "name", "price", "is_default", "sort_order"]
        read_only_fields = fields


class OutletItemSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    outlet_name = serializers.CharField()
    is_available = serializers.BooleanField()
    price_override = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    station = serializers.UUIDField(allow_null=True, help_text="Empty = the default station")


class ItemSerializer(serializers.ModelSerializer):
    category: Any = serializers.SlugRelatedField(slug_field="public_id", read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)
    tax_category: Any = serializers.SlugRelatedField(slug_field="public_id", read_only=True)
    tax_category_name = serializers.CharField(source="tax_category.name", read_only=True)
    variants = serializers.SerializerMethodField()
    modifier_group_ids = serializers.SerializerMethodField()
    outlets = serializers.SerializerMethodField()

    class Meta:
        model = MenuItem
        fields = [
            "public_id",
            "category",
            "category_name",
            "name",
            "short_code",
            "description",
            "food_type",
            "base_price",
            "tax_category",
            "tax_category_name",
            "hsn_sac",
            "image_url",
            "is_active",
            "sort_order",
            "allow_fractional_qty",
            "variants",
            "modifier_group_ids",
            "outlets",
            "version",
        ]
        read_only_fields = fields

    @extend_schema_field(VariantSerializer(many=True))
    def get_variants(self, obj: MenuItem) -> list[dict[str, Any]]:
        active = [v for v in obj.variants.all() if v.is_active]
        return [dict(VariantSerializer(v).data) for v in active]

    def get_modifier_group_ids(self, obj: MenuItem) -> list[UUID]:
        return [link.group.public_id for link in obj.modifier_links.all()]

    @extend_schema_field(OutletItemSerializer(many=True))
    def get_outlets(self, obj: MenuItem) -> list[dict[str, Any]]:
        outlets = self.context.get("outlets", [])
        rows = {r.outlet_id: r for r in obj.outlet_rows.all()}
        stations = self.context.get("stations", {})
        result = []
        for outlet in outlets:
            row = rows.get(outlet.pk)
            result.append(
                {
                    "outlet": outlet.public_id,
                    "outlet_name": outlet.name,
                    "is_available": row.is_available if row else True,
                    "price_override": row.price_override if row else None,
                    "station": stations.get(row.station_id) if row and row.station_id else None,
                }
            )
        return [dict(OutletItemSerializer(r).data) for r in result]


class OptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ModifierOption
        fields = ["public_id", "name", "price_delta", "sort_order"]
        read_only_fields = fields


class ModifierGroupSerializer(serializers.ModelSerializer):
    options = serializers.SerializerMethodField()

    class Meta:
        model = ModifierGroup
        fields = [
            "public_id",
            "name",
            "min_select",
            "max_select",
            "is_active",
            "sort_order",
            "options",
            "version",
        ]
        read_only_fields = fields

    @extend_schema_field(OptionSerializer(many=True))
    def get_options(self, obj: ModifierGroup) -> list[dict[str, Any]]:
        return [dict(OptionSerializer(o).data) for o in obj.options.all() if o.is_active]


# --- Serializers: write --------------------------------------------------------------


def _money_field(**kwargs: Any) -> serializers.DecimalField:
    return serializers.DecimalField(max_digits=12, decimal_places=2, **kwargs)


class CategoryCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    sort_order = serializers.IntegerField(min_value=0, required=False, default=0)


class CategoryUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80, required=False)
    sort_order = serializers.IntegerField(min_value=0, required=False)
    is_active = serializers.BooleanField(required=False)
    version = serializers.IntegerField()


class VariantInputSerializer(serializers.Serializer):
    public_id = serializers.UUIDField(required=False, allow_null=True)
    name = serializers.CharField(max_length=60)
    price = _money_field(min_value=0)
    is_default = serializers.BooleanField(required=False, default=False)


class ItemWriteSerializer(serializers.Serializer):
    category: Any = serializers.SlugRelatedField(
        slug_field="public_id", queryset=MenuCategory.objects.all()
    )
    name = serializers.CharField(max_length=120)
    short_code = serializers.CharField(max_length=12)
    description = serializers.CharField(max_length=500, required=False, allow_blank=True)
    food_type = serializers.ChoiceField(choices=FoodType.choices, required=False)
    base_price = _money_field(min_value=0)
    tax_category: Any = serializers.SlugRelatedField(
        slug_field="public_id", queryset=TaxCategory.objects.all()
    )
    hsn_sac = serializers.CharField(max_length=8, required=False, allow_blank=True)
    image_url = serializers.URLField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    sort_order = serializers.IntegerField(min_value=0, required=False)
    allow_fractional_qty = serializers.BooleanField(required=False)
    variants = VariantInputSerializer(many=True, required=False)
    modifier_group_ids = serializers.ListField(child=serializers.UUIDField(), required=False)


class ItemUpdateSerializer(ItemWriteSerializer):
    version = serializers.IntegerField()

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name != "version":
                field.required = False


class AvailabilitySerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    is_available = serializers.BooleanField()


class OutletItemUpdateSerializer(serializers.Serializer):
    price_override = _money_field(min_value=0, required=False, allow_null=True)
    station = serializers.UUIDField(required=False, allow_null=True)


class OptionInputSerializer(serializers.Serializer):
    public_id = serializers.UUIDField(required=False, allow_null=True)
    name = serializers.CharField(max_length=80)
    price_delta = _money_field(required=False, default=Decimal("0"))


class ModifierGroupCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    min_select = serializers.IntegerField(min_value=0, default=0)
    max_select = serializers.IntegerField(min_value=1, default=1)
    sort_order = serializers.IntegerField(min_value=0, required=False, default=0)
    options = OptionInputSerializer(many=True)


class ModifierGroupUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80, required=False)
    min_select = serializers.IntegerField(min_value=0, required=False)
    max_select = serializers.IntegerField(min_value=1, required=False)
    sort_order = serializers.IntegerField(min_value=0, required=False)
    is_active = serializers.BooleanField(required=False)
    options = OptionInputSerializer(many=True, required=False)
    version = serializers.IntegerField()


class ImportRequestSerializer(serializers.Serializer):
    file = serializers.FileField()
    dry_run = serializers.BooleanField(required=False, default=False)


class ImportResultSerializer(serializers.Serializer):
    dry_run = serializers.BooleanField()
    rows = serializers.IntegerField()
    created = serializers.IntegerField()
    updated = serializers.IntegerField()
    unchanged = serializers.IntegerField()
    categories_created = serializers.ListField(child=serializers.CharField())
    warnings = serializers.ListField(child=serializers.CharField())


# POS menu payload, described for OpenAPI / the generated frontend types.


class PosStationSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    is_default = serializers.BooleanField()


class PosTaxCategorySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    cgst = serializers.CharField()
    sgst = serializers.CharField()
    igst = serializers.CharField()
    cess = serializers.CharField()


class PosOptionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    price_delta = serializers.CharField()


class PosModifierGroupSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    min_select = serializers.IntegerField()
    max_select = serializers.IntegerField()
    options = PosOptionSerializer(many=True)


class PosVariantSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    price = serializers.CharField()
    is_default = serializers.BooleanField()


class PosItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    short_code = serializers.CharField()
    food_type = serializers.ChoiceField(choices=FoodType.choices)
    price = serializers.CharField(help_text="This outlet's price (items without variants)")
    is_available = serializers.BooleanField()
    station = serializers.UUIDField(allow_null=True)
    tax_category = serializers.UUIDField()
    hsn_sac = serializers.CharField()
    allow_fractional_qty = serializers.BooleanField()
    variants = PosVariantSerializer(many=True)
    modifier_groups = serializers.ListField(child=serializers.UUIDField())


class PosCategorySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    items = PosItemSerializer(many=True)


class PosMenuSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    revision = serializers.IntegerField()
    business_date = serializers.DateField()
    generated_at = serializers.DateTimeField()
    registration_type = serializers.CharField()
    prices_include_tax = serializers.BooleanField()
    stations = PosStationSerializer(many=True)
    tax_categories = PosTaxCategorySerializer(many=True)
    modifier_groups = PosModifierGroupSerializer(many=True)
    categories = PosCategorySerializer(many=True)


# --- Helpers -------------------------------------------------------------------------


def _validated(serializer: serializers.Serializer) -> dict[str, Any]:
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _items() -> Any:
    return MenuItem.objects.select_related("category", "tax_category").prefetch_related(
        Prefetch("variants", queryset=MenuItemVariant.objects.order_by("sort_order", "id")),
        Prefetch(
            "modifier_links",
            queryset=MenuItemModifierGroup.objects.select_related("group").order_by("sort_order"),
        ),
        "outlet_rows",
    )


def _item_context(request: Request) -> dict[str, Any]:
    outlets = list(accessible_outlets(require_access(request)))
    stations = dict(
        KitchenStation.objects.filter(outlet__in=outlets).values_list("id", "public_id")
    )
    return {"request": request, "outlets": outlets, "stations": stations}


def _groups(public_ids: list[UUID]) -> list[ModifierGroup]:
    found = {g.public_id: g for g in ModifierGroup.objects.filter(public_id__in=public_ids)}
    missing = [str(p) for p in public_ids if p not in found]
    if missing:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "Some fields are invalid.",
            details={"field_errors": {"modifier_group_ids": [f"Unknown: {', '.join(missing)}"]}},
        )
    return [found[p] for p in public_ids]


def _item_or_404(public_id: UUID) -> MenuItem:
    item: MenuItem | None = MenuItem.objects.filter(public_id=public_id).first()
    if item is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    return item


def _split_item_data(data: dict[str, Any]) -> tuple[dict[str, Any], Any, Any]:
    variants = data.pop("variants", None)
    group_ids = data.pop("modifier_group_ids", None)
    groups = _groups(group_ids) if group_ids is not None else None
    rows = [dict(v) for v in variants] if variants is not None else None
    return data, rows, groups


# --- Categories ----------------------------------------------------------------------


@extend_schema(tags=["menu"], parameters=[OpenApiParameter("include_inactive", bool)])
class CategoryListView(generics.ListCreateAPIView):
    serializer_class = CategorySerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": "menu.view", "post": "menu.edit"}
    pagination_class = StandardPagination

    def get_queryset(self) -> Any:
        from django.db.models import Count

        qs = MenuCategory.objects.annotate(
            item_count=Count("items", filter=Q(items__is_active=True))
        ).order_by("sort_order", "name", "id")
        if self.request.query_params.get("include_inactive") not in ("true", "1"):
            qs = qs.filter(is_active=True)
        return qs

    @extend_schema(request=CategoryCreateSerializer, responses={201: CategorySerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(CategoryCreateSerializer(data=request.data))
        category = services.create_category(request._request, data)
        return Response(CategorySerializer(category).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["menu"])
class CategoryDetailView(generics.GenericAPIView):
    serializer_class = CategorySerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": "menu.view", "patch": "menu.edit"}

    def get(self, request: Request, public_id: UUID) -> Response:
        category = MenuCategory.objects.filter(public_id=public_id).first()
        if category is None:
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
        return Response(CategorySerializer(category).data)

    @extend_schema(
        request=CategoryUpdateSerializer, responses={200: CategoryUpdateResultSerializer}
    )
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = _validated(CategoryUpdateSerializer(data=request.data))
        version = data.pop("version")
        category, warnings = services.update_category(request._request, public_id, version, data)
        return Response({**CategorySerializer(category).data, "warnings": warnings})


# --- Items ---------------------------------------------------------------------------


@extend_schema(
    tags=["menu"],
    parameters=[
        OpenApiParameter("search", str, description="Name or short code"),
        OpenApiParameter("category", UUID),
        OpenApiParameter("status", str, enum=["active", "inactive", "all"]),
    ],
)
class ItemListView(generics.ListCreateAPIView):
    serializer_class = ItemSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": "menu.view", "post": "menu.edit"}
    pagination_class = StandardPagination

    def get_queryset(self) -> Any:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return MenuItem.objects.none()
        qs = _items().order_by("category__sort_order", "category__name", "sort_order", "name")
        params = self.request.query_params
        if search := params.get("search", "").strip():
            qs = qs.filter(Q(name__icontains=search) | Q(short_code__icontains=search))
        if category := params.get("category"):
            try:
                qs = qs.filter(category__public_id=UUID(category))
            except ValueError:
                qs = qs.none()
        state = params.get("status", "active")
        if state == "active":
            qs = qs.filter(is_active=True)
        elif state == "inactive":
            qs = qs.filter(is_active=False)
        return qs

    def get_serializer_context(self) -> dict[str, Any]:
        context = dict(super().get_serializer_context())
        if not getattr(self, "swagger_fake_view", False):
            context.update(_item_context(self.request))
        return context

    @extend_schema(request=ItemWriteSerializer, responses={201: ItemSerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data, variants, groups = _split_item_data(
            _validated(ItemWriteSerializer(data=request.data))
        )
        item = services.create_item(
            request._request, data, variants=variants, modifier_groups=groups
        )
        return Response(
            ItemSerializer(_items().get(pk=item.pk), context=_item_context(request)).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(tags=["menu"])
class ItemDetailView(generics.GenericAPIView):
    serializer_class = ItemSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": "menu.view", "patch": "menu.edit"}

    def _render(self, request: Request, pk: int) -> Response:
        return Response(ItemSerializer(_items().get(pk=pk), context=_item_context(request)).data)

    def get(self, request: Request, public_id: UUID) -> Response:
        return self._render(request, _item_or_404(public_id).pk)

    @extend_schema(request=ItemUpdateSerializer, responses={200: ItemSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        data, variants, groups = _split_item_data(
            _validated(ItemUpdateSerializer(data=request.data))
        )
        version = data.pop("version")
        item = services.update_item(
            request._request, public_id, version, data, variants=variants, modifier_groups=groups
        )
        return self._render(request, item.pk)


@extend_schema(tags=["menu"])
class ItemAvailabilityView(generics.GenericAPIView):
    """Mark an item sold out ("86") at one outlet, or available again. Audited."""

    serializer_class = ItemSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "menu.availability"

    @extend_schema(request=AvailabilitySerializer, responses={200: ItemSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = _validated(AvailabilitySerializer(data=request.data))
        item = _item_or_404(public_id)
        outlet = outlet_for(request, data["outlet"])
        services.set_availability(request._request, item, outlet, data["is_available"])
        return Response(
            ItemSerializer(_items().get(pk=item.pk), context=_item_context(request)).data
        )


@extend_schema(tags=["menu"])
class ItemOutletView(generics.GenericAPIView):
    """This outlet's price and kitchen station for the item."""

    serializer_class = ItemSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "menu.edit"

    @extend_schema(request=OutletItemUpdateSerializer, responses={200: ItemSerializer})
    def patch(self, request: Request, public_id: UUID, outlet_id: UUID) -> Response:
        data = _validated(OutletItemUpdateSerializer(data=request.data))
        item = _item_or_404(public_id)
        outlet = outlet_for(request, outlet_id)
        if "station" in data:
            data["station"] = (
                services.outlet_station(outlet, data["station"]) if data["station"] else None
            )
        services.update_outlet_item(request._request, item, outlet, data)
        return Response(
            ItemSerializer(_items().get(pk=item.pk), context=_item_context(request)).data
        )


# --- Modifier groups -----------------------------------------------------------------


def _modifier_groups() -> Any:
    return ModifierGroup.objects.prefetch_related(
        Prefetch("options", queryset=ModifierOption.objects.order_by("sort_order", "id"))
    )


@extend_schema(tags=["menu"], parameters=[OpenApiParameter("include_inactive", bool)])
class ModifierGroupListView(generics.ListCreateAPIView):
    serializer_class = ModifierGroupSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": "menu.view", "post": "menu.edit"}
    pagination_class = StandardPagination

    def get_queryset(self) -> Any:
        qs = _modifier_groups()
        if self.request.query_params.get("include_inactive") not in ("true", "1"):
            qs = qs.filter(is_active=True)
        return qs

    @extend_schema(request=ModifierGroupCreateSerializer, responses={201: ModifierGroupSerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(ModifierGroupCreateSerializer(data=request.data))
        options = [dict(o) for o in data.pop("options")]
        group = services.create_modifier_group(request._request, data, options)
        return Response(
            ModifierGroupSerializer(_modifier_groups().get(pk=group.pk)).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(tags=["menu"])
class ModifierGroupDetailView(generics.GenericAPIView):
    serializer_class = ModifierGroupSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": "menu.view", "patch": "menu.edit"}

    def get(self, request: Request, public_id: UUID) -> Response:
        group = _modifier_groups().filter(public_id=public_id).first()
        if group is None:
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
        return Response(ModifierGroupSerializer(group).data)

    @extend_schema(request=ModifierGroupUpdateSerializer, responses={200: ModifierGroupSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = _validated(ModifierGroupUpdateSerializer(data=request.data))
        version = data.pop("version")
        options = data.pop("options", None)
        group = services.update_modifier_group(
            request._request,
            public_id,
            version,
            data,
            [dict(o) for o in options] if options is not None else None,
        )
        return Response(ModifierGroupSerializer(_modifier_groups().get(pk=group.pk)).data)


# --- Import and POS menu -------------------------------------------------------------


@extend_schema(tags=["menu"])
class MenuImportView(generics.GenericAPIView):
    """Import items from a CSV file. All or nothing: on any problem, nothing is saved
    and ``error.details.rows`` lists each one as {line, column, message}."""

    serializer_class = ImportResultSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "menu.edit"
    parser_classes = [MultiPartParser]

    @extend_schema(request=ImportRequestSerializer, responses={200: ImportResultSerializer})
    def post(self, request: Request) -> Response:
        data = _validated(ImportRequestSerializer(data=request.data))
        result = csv_import.import_menu(
            request._request, data["file"].read(), dry_run=data["dry_run"]
        )
        return Response(ImportResultSerializer(result.__dict__).data)


@extend_schema(
    tags=["menu"],
    parameters=[OpenApiParameter("outlet", UUID, required=True)],
    responses={200: PosMenuSerializer, 304: OpenApiResponse(description="Not modified")},
)
class PosMenuView(generics.GenericAPIView):
    """Everything the POS needs to show the menu of one outlet. Send the ETag back in
    ``If-None-Match``: 304 means your copy is current."""

    serializer_class = PosMenuSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "menu.view"

    def get(self, request: Request) -> HttpResponse:
        outlet_id = request.query_params.get("outlet")
        if not outlet_id:
            raise ApiError(
                ErrorCode.VALIDATION_ERROR,
                "Some fields are invalid.",
                details={"field_errors": {"outlet": ["Choose an outlet."]}},
            )
        outlet = outlet_for(request, outlet_id)
        body, etag = pos.cached_pos_menu(outlet)
        headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
        if etag in request.headers.get("If-None-Match", ""):
            return HttpResponse(status=304, headers=headers)
        return HttpResponse(body, content_type="application/json", headers=headers)
