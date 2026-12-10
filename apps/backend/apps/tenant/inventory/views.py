"""Inventory API (build plan §12, Sprint 5).

    GET  /api/v1/inventory/units/                         inventory.view
    POST /api/v1/inventory/units/                         inventory.manage
    GET  /api/v1/inventory/ingredients/?search=&category=&active=
                                                          inventory.view
    POST /api/v1/inventory/ingredients/                   inventory.manage
    GET  /api/v1/inventory/ingredients/{id}/              inventory.view
    PATCH /api/v1/inventory/ingredients/{id}/             inventory.manage  (version)
    PUT  /api/v1/inventory/ingredients/{id}/levels        inventory.manage  reorder/critical
                                                                            per outlet
    GET  /api/v1/inventory/recipes/?search=&active=       inventory.view
    POST /api/v1/inventory/recipes/                       inventory.manage
    GET  /api/v1/inventory/recipes/{id}/                  inventory.view
    PATCH /api/v1/inventory/recipes/{id}/                 inventory.manage  (version)
    GET  /api/v1/inventory/modifier-recipes/              inventory.view
    PUT  /api/v1/inventory/modifier-recipes/{option_id}/  inventory.manage
    GET  /api/v1/inventory/recipe-coverage?outlet=&from=&to=
                                                          inventory.view
    GET  /api/v1/inventory/stock/?outlet=&status=&search=&category=
                                                          inventory.view
    GET  /api/v1/inventory/stock/summary?outlet=          inventory.view
    GET  /api/v1/inventory/movements/?outlet=&ingredient=&type=&business_date=&reference=
                                                          inventory.view    (cursor)
    POST /api/v1/inventory/preview                        inventory.view    unit conversion
                                                                            and ₹ value (I17)
    POST /api/v1/inventory/opening-stock                  inventory.receive [key]
    GET  /api/v1/inventory/receipts/?outlet=&business_date=
                                                          inventory.view
    POST /api/v1/inventory/receipts/                      inventory.receive [key]
    GET  /api/v1/inventory/receipts/{id}/                 inventory.view
    GET  /api/v1/inventory/wastage/?outlet=&business_date=
                                                          inventory.view
    POST /api/v1/inventory/wastage/                       wastage.record or .approve [key]
    GET  /api/v1/inventory/adjustments/?outlet=           inventory.view
    POST /api/v1/inventory/adjustments/                   inventory.adjust or .approve [key]
    GET  /api/v1/inventory/counts/?outlet=&status=        inventory.view
    POST /api/v1/inventory/counts/                        inventory.adjust or .approve
    GET  /api/v1/inventory/counts/{id}/                   inventory.view
    POST /api/v1/inventory/counts/{id}/entries            inventory.adjust or .approve
    POST /api/v1/inventory/counts/{id}/post               inventory.adjust or .approve [key]
    POST /api/v1/inventory/counts/{id}/cancel             inventory.adjust or .approve

[key] = needs an ``Idempotency-Key`` (build plan §6.2: goods receipt, wastage,
adjustment, stock count post). Above the outlet's ₹ threshold, wastage, adjustments and
count posts need the ``.approve`` permission or that person's PIN in ``approval``.
Everything with an outlet is filtered to the outlets the user works in (ISO-8).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import Prefetch, Q, QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from apps.shared.identity.selectors import users_by_id
from apps.tenant.access.approvals import approve_with_pin
from apps.tenant.idempotency.decorators import idempotent
from apps.tenant.inventory import selectors, services
from apps.tenant.inventory.models import (
    GoodsReceipt,
    Ingredient,
    ModifierRecipe,
    Recipe,
    StockAdjustment,
    StockCount,
    StockCountLine,
    StockMovement,
    UnitOfMeasure,
    WastageReason,
    WastageRecord,
)
from apps.tenant.inventory.services import Approved, StockLineInput
from apps.tenant.inventory.units import factor_for, to_base_or_400
from apps.tenant.menu.models import MenuItem, MenuItemVariant, ModifierOption
from apps.tenant.orders.views import ApprovalSerializer
from apps.tenant.outlets.models import Outlet
from apps.tenant.outlets.views import outlet_for
from apps.tenant.restaurant.services import settings_for
from common.errors import ApiError, ErrorCode
from common.pagination import LedgerCursorPagination, StandardPagination
from common.permissions import (
    HasPermission,
    IsTenantMember,
    check_outlet,
    filter_by_outlets,
    require_access,
)
from common.validation import field_error

VIEW = "inventory.view"
MANAGE = "inventory.manage"
RECEIVE = "inventory.receive"
WASTE = ("inventory.wastage.record", "inventory.wastage.approve")
ADJUST = ("inventory.adjust", "inventory.adjust.approve")
QTY: dict[str, Any] = {"max_digits": 14, "decimal_places": 3}
COST: dict[str, Any] = {"max_digits": 16, "decimal_places": 6}
FACTOR: dict[str, Any] = {"max_digits": 14, "decimal_places": 4}
MONEY: dict[str, Any] = {"max_digits": 12, "decimal_places": 2}


def extend_schema_field_list(serializer_cls: type[serializers.Serializer]) -> Any:
    """Document a SerializerMethodField that returns a list of ``serializer_cls``."""
    return extend_schema_field(serializer_cls(many=True))


def _validated(serializer: serializers.Serializer) -> dict[str, Any]:
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _approval_dict(data: dict[str, Any]) -> dict[str, Any] | None:
    approval = data.get("approval")
    return (
        {"approver_id": str(approval["approver_id"]), "pin": approval["pin"]} if approval else None
    )


def _ingredient_field(**kwargs: Any) -> serializers.SlugRelatedField:
    return serializers.SlugRelatedField(
        slug_field="public_id", queryset=Ingredient.objects.select_related("base_uom"), **kwargs
    )


def _uom_field(**kwargs: Any) -> serializers.SlugRelatedField:
    return serializers.SlugRelatedField(
        slug_field="code", queryset=UnitOfMeasure.objects.all(), **kwargs
    )


def _outlet_param(request: Request, required: bool = True) -> Outlet | None:
    public_id = request.query_params.get("outlet")
    if not public_id:
        if required:
            raise field_error("outlet", "Choose an outlet.")
        return None
    return outlet_for(request, public_id, include_inactive=True)


def _required_outlet(request: Request) -> Outlet:
    outlet = _outlet_param(request)
    if outlet is None:  # pragma: no cover - _outlet_param raises first
        raise field_error("outlet", "Choose an outlet.")
    return outlet


def _date_param(request: Request, name: str) -> date | None:
    raw = request.query_params.get(name)
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise field_error(name, "Use YYYY-MM-DD.") from None


def _approved(
    request: Request,
    code: str,
    outlet: Outlet,
    estimate: Decimal,
    limit: Decimal,
    data: dict[str, Any],
) -> Approved:
    """Approved by the user's own permission, by a PIN sent with the request, or not at
    all (fine while the value stays under the limit; the service re-checks)."""
    if require_access(request).has(code):
        return Approved(ok=True)
    approval = _approval_dict(data)
    if approval is None and estimate <= limit:
        return Approved(ok=False)
    approver = approve_with_pin(
        request._request,
        code,
        outlet_id=outlet.pk,
        approval=approval,
        message=f"₹{estimate} is above the ₹{limit} limit: a manager must approve this "
        "with their PIN.",
        value=str(estimate),
        limit=str(limit),
    )
    return Approved(ok=True, approver_user_id=approver.user_id)


# --- Units ----------------------------------------------------------------------------------


class UnitSerializer(serializers.ModelSerializer):
    class Meta:
        model = UnitOfMeasure
        fields = ["public_id", "code", "name", "dimension", "factor", "is_system"]
        read_only_fields = ["public_id", "is_system"]
        extra_kwargs = {
            "factor": {"required": False, "allow_null": True},
            "name": {"required": False},
        }


@extend_schema(tags=["inventory"])
class UnitListView(generics.ListCreateAPIView):
    serializer_class = UnitSerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": VIEW, "post": MANAGE}
    queryset = UnitOfMeasure.objects.all()

    def get_queryset(self) -> QuerySet[UnitOfMeasure]:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return UnitOfMeasure.objects.none()
        return UnitOfMeasure.objects.order_by("dimension", "factor", "code")

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = UnitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        unit = services.create_unit(request._request, dict(serializer.validated_data))
        return Response(UnitSerializer(unit).data, status=status.HTTP_201_CREATED)


# --- Ingredients ----------------------------------------------------------------------------


class ConversionSerializer(serializers.Serializer):
    uom = _uom_field()
    factor = serializers.DecimalField(**FACTOR, min_value=Decimal("0.0001"))


class LevelSerializer(serializers.Serializer):
    outlet = serializers.UUIDField(read_only=True)
    outlet_name = serializers.CharField(read_only=True)
    reorder_level = serializers.DecimalField(**QTY, read_only=True)
    critical_level = serializers.DecimalField(**QTY, read_only=True)


class IngredientSerializer(serializers.ModelSerializer):
    base_uom = serializers.CharField(source="base_uom.code", read_only=True)
    purchase_uom = serializers.CharField(
        source="purchase_uom.code", read_only=True, allow_null=True, default=None
    )
    conversions = serializers.SerializerMethodField()
    levels = serializers.SerializerMethodField()

    class Meta:
        model = Ingredient
        fields = [
            "public_id",
            "name",
            "category",
            "base_uom",
            "purchase_uom",
            "is_active",
            "version",
            "conversions",
            "levels",
        ]

    @extend_schema_field_list(ConversionSerializer)
    def get_conversions(self, obj: Ingredient) -> list[dict[str, Any]]:
        return [{"uom": c.uom.code, "factor": str(c.factor)} for c in obj.conversions.all()]

    @extend_schema_field_list(LevelSerializer)
    def get_levels(self, obj: Ingredient) -> list[dict[str, Any]]:
        outlets: set[int] | None = self.context.get("outlet_ids")
        return [
            {
                "outlet": s.outlet.public_id,
                "outlet_name": s.outlet.name,
                "reorder_level": str(s.reorder_level),
                "critical_level": str(s.critical_level),
            }
            for s in obj.outlet_settings.all()
            if outlets is None or s.outlet_id in outlets
        ]


class IngredientWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    category = serializers.CharField(max_length=60, required=False, allow_blank=True)
    base_uom = _uom_field()
    purchase_uom = _uom_field(required=False, allow_null=True)
    conversions = ConversionSerializer(many=True, required=False)
    is_active = serializers.BooleanField(required=False)


class IngredientPatchSerializer(IngredientWriteSerializer):
    version = serializers.IntegerField()

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name != "version":
                field.required = False


def _ingredients() -> QuerySet[Ingredient]:
    return Ingredient.objects.select_related("base_uom", "purchase_uom").prefetch_related(
        "conversions__uom", "outlet_settings__outlet"
    )


def _ingredient_context(request: Request) -> dict[str, Any]:
    access = require_access(request)
    return {"outlet_ids": None if access.all_outlets else set(access.outlet_ids)}


def _get_ingredient(public_id: Any) -> Ingredient:
    found = _ingredients().filter(public_id=public_id).first()
    if found is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    return found


@extend_schema(tags=["inventory"])
class IngredientListView(generics.ListCreateAPIView):
    serializer_class = IngredientSerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": VIEW, "post": MANAGE}

    @extend_schema(
        parameters=[
            OpenApiParameter("search", str),
            OpenApiParameter("category", str),
            OpenApiParameter("active", str, description="true (default), false or all"),
        ]
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[Ingredient]:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return Ingredient.objects.none()
        qs = _ingredients()
        params = self.request.query_params
        active = params.get("active", "true").lower()
        if active in ("true", "1"):
            qs = qs.filter(is_active=True)
        elif active in ("false", "0"):
            qs = qs.filter(is_active=False)
        if search := params.get("search", "").strip():
            qs = qs.filter(Q(name__icontains=search) | Q(category__icontains=search))
        if category := params.get("category", "").strip():
            qs = qs.filter(category__iexact=category)
        return qs.order_by("name", "id")

    def get_serializer_context(self) -> dict[str, Any]:
        context = dict(super().get_serializer_context())
        if not getattr(self, "swagger_fake_view", False):
            context.update(_ingredient_context(self.request))
        return context

    @extend_schema(request=IngredientWriteSerializer, responses={201: IngredientSerializer})
    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(IngredientWriteSerializer(data=request.data))
        ingredient = services.create_ingredient(request._request, data)
        return Response(
            IngredientSerializer(
                _get_ingredient(ingredient.public_id), context=_ingredient_context(request)
            ).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(tags=["inventory"])
class IngredientDetailView(generics.GenericAPIView):
    serializer_class = IngredientSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": VIEW, "patch": MANAGE}

    def get(self, request: Request, public_id: UUID) -> Response:
        return Response(
            IngredientSerializer(
                _get_ingredient(public_id), context=_ingredient_context(request)
            ).data
        )

    @extend_schema(request=IngredientPatchSerializer, responses={200: IngredientSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = _validated(IngredientPatchSerializer(data=request.data))
        version = data.pop("version")
        services.update_ingredient(request._request, public_id, version, data)
        return Response(
            IngredientSerializer(
                _get_ingredient(public_id), context=_ingredient_context(request)
            ).data
        )


class LevelsInputSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    reorder_level = serializers.DecimalField(**QTY, min_value=Decimal("0"))
    critical_level = serializers.DecimalField(**QTY, min_value=Decimal("0"))


@extend_schema(tags=["inventory"])
class IngredientLevelsView(generics.GenericAPIView):
    """Reorder and critical levels (base units) of one ingredient at one outlet."""

    serializer_class = IngredientSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = MANAGE

    @extend_schema(request=LevelsInputSerializer, responses={200: IngredientSerializer})
    def put(self, request: Request, public_id: UUID) -> Response:
        data = _validated(LevelsInputSerializer(data=request.data))
        outlet = outlet_for(request, data["outlet"])
        ingredient = _get_ingredient(public_id)
        services.set_levels(
            request._request,
            outlet,
            ingredient,
            data["reorder_level"],
            data["critical_level"],
        )
        return Response(
            IngredientSerializer(
                _get_ingredient(public_id), context=_ingredient_context(request)
            ).data
        )


# --- Recipes --------------------------------------------------------------------------------


class RecipeLineSerializer(serializers.Serializer):
    ingredient = _ingredient_field()
    ingredient_name = serializers.CharField(read_only=True)
    quantity = serializers.DecimalField(**QTY, min_value=Decimal("0.001"))
    uom = _uom_field()
    wastage_pct = serializers.DecimalField(
        max_digits=7,
        decimal_places=4,
        min_value=Decimal("0"),
        max_value=Decimal("100"),
        required=False,
        default=Decimal("0"),
    )
    base_quantity = serializers.DecimalField(
        **QTY,
        read_only=True,
        help_text="Per portion, in the ingredient's base unit, incl. wastage",
    )
    base_uom = serializers.CharField(read_only=True)


class RecipeSerializer(serializers.ModelSerializer):
    menu_item = serializers.SerializerMethodField()
    menu_item_name = serializers.CharField(source="menu_item.name", read_only=True)
    variant = serializers.SerializerMethodField()
    variant_name = serializers.SerializerMethodField()
    lines = serializers.SerializerMethodField()

    class Meta:
        model = Recipe
        fields = [
            "public_id",
            "menu_item",
            "menu_item_name",
            "variant",
            "variant_name",
            "yield_qty",
            "notes",
            "is_active",
            "version",
            "lines",
            "updated_at",
        ]

    def get_menu_item(self, obj: Recipe) -> UUID:
        return obj.menu_item.public_id

    def get_variant(self, obj: Recipe) -> UUID | None:
        return obj.variant.public_id if obj.variant else None

    def get_variant_name(self, obj: Recipe) -> str:
        return obj.variant.name if obj.variant else ""

    @extend_schema_field_list(RecipeLineSerializer)
    def get_lines(self, obj: Recipe) -> list[dict[str, Any]]:
        result = []
        for ri in obj.lines.all():
            per = Decimal(ri.quantity) * factor_for(ri.ingredient, ri.uom)
            per = per * (1 + Decimal(ri.wastage_pct) / 100) / Decimal(obj.yield_qty)
            result.append(
                {
                    "ingredient": ri.ingredient.public_id,
                    "ingredient_name": ri.ingredient.name,
                    "quantity": str(ri.quantity),
                    "uom": ri.uom.code,
                    "wastage_pct": str(ri.wastage_pct),
                    "base_quantity": f"{per.quantize(Decimal('0.001'))}",
                    "base_uom": ri.ingredient.base_uom.code,
                }
            )
        return result


class RecipeWriteSerializer(serializers.Serializer):
    menu_item = serializers.SlugRelatedField(
        slug_field="public_id", queryset=MenuItem.objects.all()
    )
    variant = serializers.SlugRelatedField(
        slug_field="public_id",
        queryset=MenuItemVariant.objects.all(),
        required=False,
        allow_null=True,
    )
    yield_qty = serializers.DecimalField(
        **QTY,
        min_value=Decimal("0.001"),
        required=False,
        default=Decimal("1"),
    )
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True)
    lines = RecipeLineSerializer(many=True)


class RecipePatchSerializer(serializers.Serializer):
    version = serializers.IntegerField()
    yield_qty = serializers.DecimalField(**QTY, min_value=Decimal("0.001"), required=False)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)
    lines = RecipeLineSerializer(many=True, required=False)


def _recipes() -> QuerySet[Recipe]:
    from apps.tenant.inventory.models import RecipeIngredient

    return Recipe.objects.select_related("menu_item", "variant").prefetch_related(
        Prefetch(
            "lines",
            queryset=RecipeIngredient.objects.select_related(
                "ingredient__base_uom", "uom"
            ).order_by("sort_order", "id"),
        )
    )


def _get_recipe(public_id: Any) -> Recipe:
    found = _recipes().filter(public_id=public_id).first()
    if found is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    return found


@extend_schema(tags=["inventory"])
class RecipeListView(generics.ListCreateAPIView):
    serializer_class = RecipeSerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": VIEW, "post": MANAGE}

    @extend_schema(
        parameters=[
            OpenApiParameter("search", str),
            OpenApiParameter("menu_item", str),
            OpenApiParameter("active", str, description="true (default), false or all"),
        ]
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[Recipe]:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return Recipe.objects.none()
        qs = _recipes()
        params = self.request.query_params
        active = params.get("active", "true").lower()
        if active in ("true", "1"):
            qs = qs.filter(is_active=True)
        elif active in ("false", "0"):
            qs = qs.filter(is_active=False)
        if search := params.get("search", "").strip():
            qs = qs.filter(
                Q(menu_item__name__icontains=search) | Q(menu_item__short_code__iexact=search)
            )
        if item := params.get("menu_item"):
            qs = qs.filter(menu_item__public_id=item)
        return qs.order_by("menu_item__name", "variant__sort_order", "id")

    @extend_schema(request=RecipeWriteSerializer, responses={201: RecipeSerializer})
    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(RecipeWriteSerializer(data=request.data))
        recipe = services.create_recipe(request._request, data)
        return Response(
            RecipeSerializer(_get_recipe(recipe.public_id)).data, status=status.HTTP_201_CREATED
        )


@extend_schema(tags=["inventory"])
class RecipeDetailView(generics.GenericAPIView):
    serializer_class = RecipeSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": VIEW, "patch": MANAGE}

    def get(self, request: Request, public_id: UUID) -> Response:
        return Response(RecipeSerializer(_get_recipe(public_id)).data)

    @extend_schema(request=RecipePatchSerializer, responses={200: RecipeSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = _validated(RecipePatchSerializer(data=request.data))
        version = data.pop("version")
        services.update_recipe(request._request, public_id, version, data)
        return Response(RecipeSerializer(_get_recipe(public_id)).data)


class ModifierLineSerializer(serializers.Serializer):
    ingredient = _ingredient_field()
    ingredient_name = serializers.CharField(read_only=True)
    quantity = serializers.DecimalField(**QTY, min_value=Decimal("0.001"))
    uom = _uom_field()


class ModifierRecipeSerializer(serializers.Serializer):
    option = serializers.UUIDField(read_only=True)
    option_name = serializers.CharField(read_only=True)
    group_name = serializers.CharField(read_only=True)
    lines = ModifierLineSerializer(many=True, read_only=True)


class ModifierRecipeInputSerializer(serializers.Serializer):
    lines = ModifierLineSerializer(many=True)


def _modifier_data(option: ModifierOption) -> dict[str, Any]:
    rows = ModifierRecipe.objects.filter(modifier_option=option).select_related("ingredient", "uom")
    return {
        "option": option.public_id,
        "option_name": option.name,
        "group_name": option.group.name,
        "lines": [
            {
                "ingredient": r.ingredient.public_id,
                "ingredient_name": r.ingredient.name,
                "quantity": str(r.quantity),
                "uom": r.uom.code,
            }
            for r in rows
        ],
    }


@extend_schema(tags=["inventory"])
class ModifierRecipeListView(generics.ListAPIView):
    """Every active modifier option and what it uses ("Extra cheese" = 30 g cheese)."""

    serializer_class = ModifierRecipeSerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = VIEW

    def get_queryset(self) -> QuerySet[ModifierOption]:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return ModifierOption.objects.none()
        return (
            ModifierOption.objects.filter(is_active=True)
            .select_related("group")
            .order_by("group__name", "sort_order", "id")
        )

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response([_modifier_data(o) for o in page or []])


@extend_schema(tags=["inventory"])
class ModifierRecipeView(generics.GenericAPIView):
    serializer_class = ModifierRecipeSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = MANAGE

    @extend_schema(request=ModifierRecipeInputSerializer, responses={200: ModifierRecipeSerializer})
    def put(self, request: Request, public_id: UUID) -> Response:
        data = _validated(ModifierRecipeInputSerializer(data=request.data))
        option = ModifierOption.objects.select_related("group").filter(public_id=public_id).first()
        if option is None:
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
        services.set_modifier_recipe(request._request, option, data["lines"])
        return Response(_modifier_data(option))


class CoverageItemSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)
    short_code = serializers.CharField(read_only=True, required=False)
    quantity = serializers.DecimalField(**QTY, read_only=True, required=False)


class CoverageSerializer(serializers.Serializer):
    menu_items = serializers.IntegerField(read_only=True)
    menu_items_with_recipe = serializers.IntegerField(read_only=True)
    menu_coverage_pct = serializers.DecimalField(**MONEY, read_only=True)
    sold_quantity = serializers.DecimalField(**QTY, read_only=True)
    sold_with_recipe = serializers.DecimalField(**QTY, read_only=True)
    sales_coverage_pct = serializers.DecimalField(**MONEY, read_only=True)
    items_without_recipe = CoverageItemSerializer(many=True, read_only=True)
    sold_without_recipe = CoverageItemSerializer(many=True, read_only=True)


@extend_schema(tags=["inventory"])
class RecipeCoverageView(generics.GenericAPIView):
    """Recipe coverage % (build plan §12.5): menu items with a recipe, and the share of
    quantity sold (by business date) that had one."""

    serializer_class = CoverageSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = VIEW

    @extend_schema(
        parameters=[
            OpenApiParameter("outlet", str),
            OpenApiParameter("from", str, description="Business date YYYY-MM-DD"),
            OpenApiParameter("to", str),
        ]
    )
    def get(self, request: Request) -> Response:
        outlet = _outlet_param(request, required=not require_access(request).all_outlets)
        data = selectors.recipe_coverage(
            outlet, _date_param(request, "from"), _date_param(request, "to")
        )
        return Response(CoverageSerializer(data).data)


# --- Stock on hand and the ledger -----------------------------------------------------------


class StockRowSerializer(serializers.Serializer):
    ingredient = serializers.UUIDField(source="public_id", read_only=True)
    name = serializers.CharField(read_only=True)
    category = serializers.CharField(read_only=True)
    base_uom = serializers.CharField(source="base_uom.code", read_only=True)
    purchase_uom = serializers.SerializerMethodField()
    is_active = serializers.BooleanField(read_only=True)
    on_hand = serializers.DecimalField(**QTY, read_only=True)
    avg_cost = serializers.DecimalField(**COST, read_only=True)
    value = serializers.SerializerMethodField()
    reorder_level = serializers.DecimalField(**QTY, read_only=True)
    critical_level = serializers.DecimalField(**QTY, read_only=True)
    stock_status = serializers.ChoiceField(choices=list(selectors.STATUSES), read_only=True)

    def get_purchase_uom(self, obj: Ingredient) -> str | None:
        return obj.purchase_uom.code if obj.purchase_uom else None

    def get_value(self, obj: Any) -> str:
        qty = Decimal(obj.on_hand)
        return f"{(max(qty, Decimal(0)) * Decimal(obj.avg_cost)).quantize(Decimal('0.01'))}"


@extend_schema(tags=["inventory"])
class StockListView(generics.ListAPIView):
    """Stock on hand at one outlet. ``status=low`` = low, critical or negative."""

    serializer_class = StockRowSerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = VIEW

    @extend_schema(
        parameters=[
            OpenApiParameter("outlet", str, required=True),
            OpenApiParameter("status", str, description="all, low, negative, critical, ok"),
            OpenApiParameter("search", str),
            OpenApiParameter("category", str),
        ]
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[Ingredient]:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return Ingredient.objects.none()
        outlet = _required_outlet(self.request)
        params = self.request.query_params
        qs = selectors.filter_status(selectors.stock_rows(outlet), params.get("status", "all"))
        if search := params.get("search", "").strip():
            qs = qs.filter(Q(name__icontains=search) | Q(category__icontains=search))
        if category := params.get("category", "").strip():
            qs = qs.filter(category__iexact=category)
        return qs.order_by("name", "id")


class StockSummarySerializer(serializers.Serializer):
    ingredients = serializers.IntegerField(read_only=True)
    negative = serializers.IntegerField(read_only=True)
    critical = serializers.IntegerField(read_only=True)
    low = serializers.IntegerField(read_only=True)
    ok = serializers.IntegerField(read_only=True)
    stock_value = serializers.DecimalField(**MONEY, read_only=True)
    cost_missing = serializers.IntegerField(read_only=True)
    alerts = StockRowSerializer(many=True, read_only=True)


@extend_schema(tags=["inventory"])
class StockSummaryView(generics.GenericAPIView):
    """Counts per alert status, stock value and the worst 10 alerts (dashboard widget)."""

    serializer_class = StockSummarySerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = VIEW

    @extend_schema(parameters=[OpenApiParameter("outlet", str, required=True)])
    def get(self, request: Request) -> Response:
        outlet = _required_outlet(request)
        data = {**selectors.summary(outlet), "alerts": selectors.alerts(outlet)[:10]}
        return Response(StockSummarySerializer(data).data)


class MovementSerializer(serializers.ModelSerializer):
    outlet = serializers.UUIDField(source="outlet.public_id", read_only=True)
    ingredient = serializers.UUIDField(source="ingredient.public_id", read_only=True)
    ingredient_name = serializers.CharField(source="ingredient.name", read_only=True)
    base_uom = serializers.CharField(source="ingredient.base_uom.code", read_only=True)
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = StockMovement
        fields = [
            "public_id",
            "outlet",
            "ingredient",
            "ingredient_name",
            "base_uom",
            "movement_type",
            "quantity",
            "unit_cost",
            "value",
            "balance_after",
            "avg_cost_after",
            "reference_type",
            "reference_id",
            "reason",
            "note",
            "actor_name",
            "business_date",
            "created_at",
        ]

    def get_actor_name(self, obj: StockMovement) -> str:
        users = self.context.get("users", {})
        user = users.get(obj.actor_user_id)
        if user:
            return str(user["full_name"] or user["email"])
        return "System" if not obj.actor_user_id else ""


@extend_schema(tags=["inventory"])
class MovementListView(generics.ListAPIView):
    """The stock ledger, newest first (cursor pagination)."""

    serializer_class = MovementSerializer
    pagination_class = LedgerCursorPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = VIEW

    @extend_schema(
        parameters=[
            OpenApiParameter("outlet", str),
            OpenApiParameter("ingredient", str),
            OpenApiParameter("type", str, description="A movement type or a comma list"),
            OpenApiParameter("business_date", str),
            OpenApiParameter("reference", str, description="A document's public id"),
        ]
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[StockMovement]:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return StockMovement.objects.none()
        qs = filter_by_outlets(
            StockMovement.objects.select_related("outlet", "ingredient__base_uom"), self.request
        )
        params = self.request.query_params
        if outlet := _outlet_param(self.request, required=False):
            qs = qs.filter(outlet=outlet)
        if ingredient := params.get("ingredient"):
            qs = qs.filter(ingredient__public_id=ingredient)
        if kinds := params.get("type"):
            qs = qs.filter(movement_type__in=[k.strip().upper() for k in kinds.split(",")])
        if day := _date_param(self.request, "business_date"):
            qs = qs.filter(business_date=day)
        if ref := params.get("reference"):
            qs = qs.filter(reference_id=ref)
        return qs

    def get_serializer_context(self) -> dict[str, Any]:
        context = dict(super().get_serializer_context())
        page = getattr(self, "_page", None)
        if page is not None:
            context["users"] = users_by_id(m.actor_user_id for m in page)
        return context

    def paginate_queryset(self, queryset: Any) -> Any:
        page = super().paginate_queryset(queryset)
        self._page = list(page) if page is not None else None
        return page


# --- Preview (I17) --------------------------------------------------------------------------


class PreviewInputSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    ingredient = _ingredient_field()
    quantity = serializers.DecimalField(**QTY, min_value=Decimal("0.001"))
    uom = _uom_field()
    kind = serializers.ChoiceField(choices=["WASTAGE", "ADJUSTMENT"], default="WASTAGE")


class PreviewSerializer(serializers.Serializer):
    base_quantity = serializers.DecimalField(**QTY, read_only=True)
    base_uom = serializers.CharField(read_only=True)
    on_hand = serializers.DecimalField(**QTY, read_only=True)
    avg_cost = serializers.DecimalField(**COST, read_only=True)
    value = serializers.DecimalField(**MONEY, read_only=True)
    limit = serializers.DecimalField(**MONEY, read_only=True)
    needs_approval = serializers.BooleanField(read_only=True)


@extend_schema(tags=["inventory"])
class PreviewView(generics.GenericAPIView):
    """What a quantity typed in some unit means in base units and rupees, and whether
    it would need a manager (edge case I17: kg typed instead of g)."""

    serializer_class = PreviewSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = VIEW

    @extend_schema(request=PreviewInputSerializer, responses={200: PreviewSerializer})
    def post(self, request: Request) -> Response:
        data = _validated(PreviewInputSerializer(data=request.data))
        outlet = outlet_for(request, data["outlet"])
        ingredient: Ingredient = data["ingredient"]
        base = to_base_or_400(ingredient, data["quantity"], data["uom"])
        value = services.estimate_value(outlet, ingredient, base)
        settings = settings_for(outlet)
        if data["kind"] == "WASTAGE":
            limit, code = Decimal(settings.wastage_approval_value), services.WASTAGE_APPROVE
        else:
            limit, code = Decimal(settings.adjustment_approval_value), services.ADJUST_APPROVE
        from apps.tenant.inventory.posting import available, current_avg_cost

        return Response(
            PreviewSerializer(
                {
                    "base_quantity": base,
                    "base_uom": ingredient.base_uom.code,
                    "on_hand": available(outlet, ingredient),
                    "avg_cost": current_avg_cost(outlet, ingredient),
                    "value": value,
                    "limit": limit,
                    "needs_approval": value > limit and not require_access(request).has(code),
                }
            ).data
        )


# --- Opening stock and goods receipts -------------------------------------------------------


class StockLineSerializer(serializers.Serializer):
    ingredient = _ingredient_field()
    quantity = serializers.DecimalField(**QTY, min_value=Decimal("0.001"))
    uom = _uom_field(required=False, allow_null=True, help_text="Default: the base unit")
    rate = serializers.DecimalField(
        **COST,
        min_value=Decimal("0"),
        required=False,
        default=Decimal("0"),
        help_text="Cost per unit typed, excluding GST",
    )
    gst_pct = serializers.DecimalField(
        max_digits=7,
        decimal_places=4,
        min_value=Decimal("0"),
        max_value=Decimal("100"),
        required=False,
        default=Decimal("0"),
    )


def _lines(rows: list[dict[str, Any]]) -> list[StockLineInput]:
    return [
        StockLineInput(
            ingredient=row["ingredient"],
            quantity=row["quantity"],
            uom=row.get("uom") or row["ingredient"].base_uom,
            rate=row.get("rate") or Decimal("0"),
            gst_pct=row.get("gst_pct") or Decimal("0"),
        )
        for row in rows
    ]


class OpeningInputSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    lines = StockLineSerializer(many=True, min_length=1, max_length=200)  # type: ignore[call-arg]
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class OpeningResultSerializer(serializers.Serializer):
    movements = MovementSerializer(many=True, read_only=True)
    warnings = serializers.ListField(child=serializers.CharField(), read_only=True)


@extend_schema(tags=["inventory"])
class OpeningStockView(generics.GenericAPIView):
    """Opening stock, once per outlet and ingredient. ``rate`` is the cost per unit typed."""

    serializer_class = OpeningResultSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = RECEIVE

    @extend_schema(request=OpeningInputSerializer, responses={201: OpeningResultSerializer})
    @idempotent()
    def post(self, request: Request) -> Response:
        data = _validated(OpeningInputSerializer(data=request.data))
        outlet = outlet_for(request, data["outlet"])
        movements, warnings = services.post_opening_stock(
            request._request, outlet, _lines(data["lines"]), data["note"]
        )
        return Response(
            {
                "movements": MovementSerializer(movements, many=True).data,
                "warnings": warnings,
            },
            status=status.HTTP_201_CREATED,
        )


class ReceiptLineOutSerializer(serializers.Serializer):
    line_no = serializers.IntegerField(read_only=True)
    ingredient = serializers.UUIDField(source="ingredient.public_id", read_only=True)
    ingredient_name = serializers.CharField(source="ingredient.name", read_only=True)
    quantity = serializers.DecimalField(**QTY, read_only=True)
    uom = serializers.CharField(source="uom.code", read_only=True)
    base_quantity = serializers.DecimalField(**QTY, read_only=True)
    base_uom = serializers.CharField(source="ingredient.base_uom.code", read_only=True)
    rate = serializers.DecimalField(**COST, read_only=True)
    unit_cost = serializers.DecimalField(**COST, read_only=True)
    gst_pct = serializers.DecimalField(max_digits=7, decimal_places=4, read_only=True)
    taxable_value = serializers.DecimalField(**MONEY, read_only=True)
    tax_amount = serializers.DecimalField(**MONEY, read_only=True)
    total = serializers.DecimalField(**MONEY, read_only=True)


class ReceiptSerializer(serializers.ModelSerializer):
    outlet = serializers.UUIDField(source="outlet.public_id", read_only=True)
    lines = ReceiptLineOutSerializer(many=True, read_only=True)
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = GoodsReceipt
        fields = [
            "public_id",
            "outlet",
            "supplier_name",
            "supplier_invoice_no",
            "invoice_date",
            "notes",
            "taxable_total",
            "tax_total",
            "total",
            "business_date",
            "created_by_name",
            "created_at",
            "lines",
        ]

    def get_created_by_name(self, obj: GoodsReceipt) -> str:
        user = self.context.get("users", {}).get(obj.created_by_id)
        return str(user["full_name"] or user["email"]) if user else ""


class ReceiptInputSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    supplier_name = serializers.CharField(max_length=120)
    supplier_invoice_no = serializers.CharField(
        max_length=40, required=False, allow_blank=True, default=""
    )
    invoice_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    lines = StockLineSerializer(many=True, min_length=1, max_length=200)  # type: ignore[call-arg]


def _receipts() -> QuerySet[GoodsReceipt]:
    from apps.tenant.inventory.models import GoodsReceiptLine

    return GoodsReceipt.objects.select_related("outlet").prefetch_related(
        Prefetch(
            "lines",
            queryset=GoodsReceiptLine.objects.select_related(
                "ingredient__base_uom", "uom"
            ).order_by("line_no"),
        )
    )


def _documents_filter(request: Request, qs: QuerySet[Any]) -> QuerySet[Any]:
    qs = filter_by_outlets(qs, request)
    if outlet := _outlet_param(request, required=False):
        qs = qs.filter(outlet=outlet)
    if day := _date_param(request, "business_date"):
        qs = qs.filter(business_date=day)
    return qs


DOC_PARAMS = [OpenApiParameter("outlet", str), OpenApiParameter("business_date", str)]


@extend_schema(tags=["inventory"])
class ReceiptListView(generics.ListCreateAPIView):
    serializer_class = ReceiptSerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": VIEW, "post": RECEIVE}

    @extend_schema(parameters=DOC_PARAMS)
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[GoodsReceipt]:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return GoodsReceipt.objects.none()
        return _documents_filter(self.request, _receipts())

    def get_serializer_context(self) -> dict[str, Any]:
        context = dict(super().get_serializer_context())
        page = getattr(self, "_page", None)
        if page is not None:
            context["users"] = users_by_id(r.created_by_id for r in page)
        return context

    def paginate_queryset(self, queryset: Any) -> Any:
        page = super().paginate_queryset(queryset)
        self._page = list(page) if page is not None else None
        return page

    @extend_schema(request=ReceiptInputSerializer, responses={201: ReceiptSerializer})
    @idempotent()
    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(ReceiptInputSerializer(data=request.data))
        outlet = outlet_for(request, data.pop("outlet"))
        lines = _lines(data.pop("lines"))
        receipt = services.create_receipt(request._request, outlet, data, lines)
        fresh = _receipts().get(pk=receipt.pk)
        return Response(
            ReceiptSerializer(fresh, context={"users": users_by_id([fresh.created_by_id])}).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(tags=["inventory"])
class ReceiptDetailView(generics.GenericAPIView):
    serializer_class = ReceiptSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = VIEW

    def get(self, request: Request, public_id: UUID) -> Response:
        receipt = _receipts().filter(public_id=public_id).first()
        if receipt is None:
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
        check_outlet(request, receipt.outlet_id)
        return Response(
            ReceiptSerializer(receipt, context={"users": users_by_id([receipt.created_by_id])}).data
        )


# --- Wastage and adjustments ----------------------------------------------------------------


class WastageSerializer(serializers.ModelSerializer):
    outlet = serializers.UUIDField(source="outlet.public_id", read_only=True)
    ingredient = serializers.UUIDField(source="ingredient.public_id", read_only=True)
    ingredient_name = serializers.CharField(source="ingredient.name", read_only=True)
    uom = serializers.CharField(source="uom.code", read_only=True)
    base_uom = serializers.CharField(source="ingredient.base_uom.code", read_only=True)

    class Meta:
        model = WastageRecord
        fields = [
            "public_id",
            "outlet",
            "ingredient",
            "ingredient_name",
            "quantity",
            "uom",
            "base_quantity",
            "base_uom",
            "reason",
            "note",
            "unit_cost",
            "value",
            "business_date",
            "created_at",
        ]


class WastageInputSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    ingredient = _ingredient_field()
    quantity = serializers.DecimalField(**QTY, min_value=Decimal("0.001"))
    uom = _uom_field(required=False, allow_null=True)
    reason = serializers.ChoiceField(choices=WastageReason.choices)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    approval = ApprovalSerializer(required=False)


@extend_schema(tags=["inventory"])
class WastageListView(generics.ListCreateAPIView):
    """Record wastage. It can't take stock below zero. Above the outlet's
    ``wastage_approval_value`` it needs ``inventory.wastage.approve`` or a PIN."""

    serializer_class = WastageSerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": VIEW, "post": WASTE}

    @extend_schema(parameters=DOC_PARAMS)
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[WastageRecord]:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return WastageRecord.objects.none()
        return _documents_filter(
            self.request,
            WastageRecord.objects.select_related("outlet", "ingredient__base_uom", "uom"),
        )

    @extend_schema(request=WastageInputSerializer, responses={201: WastageSerializer})
    @idempotent()
    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(WastageInputSerializer(data=request.data))
        outlet = outlet_for(request, data["outlet"])
        line = _lines([data])[0]
        base = to_base_or_400(line.ingredient, line.quantity, line.uom)
        approved = _approved(
            request,
            services.WASTAGE_APPROVE,
            outlet,
            services.estimate_value(outlet, line.ingredient, base),
            Decimal(settings_for(outlet).wastage_approval_value),
            data,
        )
        record = services.record_wastage(
            request._request,
            outlet,
            line,
            reason=data["reason"],
            note=data["note"],
            approved=approved,
        )
        return Response(WastageSerializer(record).data, status=status.HTTP_201_CREATED)


class AdjustmentSerializer(serializers.ModelSerializer):
    outlet = serializers.UUIDField(source="outlet.public_id", read_only=True)
    ingredient = serializers.UUIDField(source="ingredient.public_id", read_only=True)
    ingredient_name = serializers.CharField(source="ingredient.name", read_only=True)
    uom = serializers.CharField(source="uom.code", read_only=True)
    base_uom = serializers.CharField(source="ingredient.base_uom.code", read_only=True)

    class Meta:
        model = StockAdjustment
        fields = [
            "public_id",
            "outlet",
            "ingredient",
            "ingredient_name",
            "direction",
            "quantity",
            "uom",
            "base_quantity",
            "base_uom",
            "reason",
            "note",
            "unit_cost",
            "value",
            "business_date",
            "created_at",
        ]


class AdjustmentInputSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    ingredient = _ingredient_field()
    direction = serializers.ChoiceField(choices=StockAdjustment.Direction.choices)
    quantity = serializers.DecimalField(**QTY, min_value=Decimal("0.001"))
    uom = _uom_field(required=False, allow_null=True)
    reason = serializers.CharField(max_length=120)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    approval = ApprovalSerializer(required=False)


@extend_schema(tags=["inventory"])
class AdjustmentListView(generics.ListCreateAPIView):
    """Manual adjustment in or out, with a reason. Out can't go below zero."""

    serializer_class = AdjustmentSerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": VIEW, "post": ADJUST}

    @extend_schema(parameters=DOC_PARAMS)
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[StockAdjustment]:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return StockAdjustment.objects.none()
        return _documents_filter(
            self.request,
            StockAdjustment.objects.select_related("outlet", "ingredient__base_uom", "uom"),
        )

    @extend_schema(request=AdjustmentInputSerializer, responses={201: AdjustmentSerializer})
    @idempotent()
    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(AdjustmentInputSerializer(data=request.data))
        outlet = outlet_for(request, data["outlet"])
        line = _lines([data])[0]
        base = to_base_or_400(line.ingredient, line.quantity, line.uom)
        approved = _approved(
            request,
            services.ADJUST_APPROVE,
            outlet,
            services.estimate_value(outlet, line.ingredient, base),
            Decimal(settings_for(outlet).adjustment_approval_value),
            data,
        )
        adjustment = services.adjust_stock(
            request._request,
            outlet,
            line,
            direction=data["direction"],
            reason=data["reason"],
            note=data["note"],
            approved=approved,
        )
        return Response(AdjustmentSerializer(adjustment).data, status=status.HTTP_201_CREATED)


# --- Stock counts ---------------------------------------------------------------------------


class CountLineSerializer(serializers.ModelSerializer):
    ingredient = serializers.UUIDField(source="ingredient.public_id", read_only=True)
    ingredient_name = serializers.CharField(source="ingredient.name", read_only=True)
    category = serializers.CharField(source="ingredient.category", read_only=True)
    base_uom = serializers.CharField(source="ingredient.base_uom.code", read_only=True)

    class Meta:
        model = StockCountLine
        fields = [
            "ingredient",
            "ingredient_name",
            "category",
            "base_uom",
            "system_qty_at_start",
            "counted_qty",
            "counted_at",
            "system_qty_at_post",
            "variance_qty",
            "unit_cost",
            "variance_value",
        ]


class CountSummarySerializer(serializers.ModelSerializer):
    outlet = serializers.UUIDField(source="outlet.public_id", read_only=True)
    outlet_name = serializers.CharField(source="outlet.name", read_only=True)
    lines_total = serializers.IntegerField(read_only=True)
    lines_counted = serializers.IntegerField(read_only=True)

    class Meta:
        model = StockCount
        fields = [
            "public_id",
            "outlet",
            "outlet_name",
            "status",
            "note",
            "started_at",
            "posted_at",
            "cancelled_at",
            "business_date",
            "variance_value",
            "version",
            "lines_total",
            "lines_counted",
        ]


class CountSerializer(CountSummarySerializer):
    lines = CountLineSerializer(many=True, read_only=True)

    class Meta(CountSummarySerializer.Meta):
        fields = [*CountSummarySerializer.Meta.fields, "lines"]


class CountStartSerializer(serializers.Serializer):
    outlet = serializers.UUIDField()
    ingredients = serializers.ListField(
        child=serializers.UUIDField(), required=False, allow_empty=True, max_length=1000
    )
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class CountEntrySerializer(serializers.Serializer):
    ingredient = _ingredient_field()
    quantity = serializers.DecimalField(
        **QTY,
        min_value=Decimal("0"),
        allow_null=True,
    )
    uom = _uom_field(required=False, allow_null=True)


class CountEntriesSerializer(serializers.Serializer):
    entries = CountEntrySerializer(many=True, min_length=1, max_length=1000)  # type: ignore[call-arg]


class CountPostSerializer(serializers.Serializer):
    approval = ApprovalSerializer(required=False)


def _counts() -> QuerySet[StockCount]:
    from django.db.models import Count

    return StockCount.objects.select_related("outlet").annotate(
        lines_total=Count("lines"),
        lines_counted=Count("lines", filter=Q(lines__counted_qty__isnull=False)),
    )


def _count_for(request: Request, public_id: Any) -> StockCount:
    count = (
        _counts()
        .prefetch_related(
            Prefetch(
                "lines",
                queryset=StockCountLine.objects.select_related("ingredient__base_uom").order_by(
                    "ingredient__name", "id"
                ),
            )
        )
        .filter(public_id=public_id)
        .first()
    )
    if count is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    check_outlet(request, count.outlet_id)
    return count


@extend_schema(tags=["inventory"])
class CountListView(generics.ListCreateAPIView):
    serializer_class = CountSummarySerializer
    pagination_class = StandardPagination
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"get": VIEW, "post": ADJUST}

    @extend_schema(parameters=[OpenApiParameter("outlet", str), OpenApiParameter("status", str)])
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[StockCount]:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return StockCount.objects.none()
        qs = filter_by_outlets(_counts(), self.request)
        if outlet := _outlet_param(self.request, required=False):
            qs = qs.filter(outlet=outlet)
        if wanted := self.request.query_params.get("status"):
            qs = qs.filter(status=wanted.upper())
        return qs.order_by("-started_at", "-id")

    @extend_schema(request=CountStartSerializer, responses={201: CountSerializer})
    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = _validated(CountStartSerializer(data=request.data))
        outlet = outlet_for(request, data["outlet"])
        chosen = None
        if data.get("ingredients"):
            chosen = list(
                Ingredient.objects.filter(public_id__in=data["ingredients"], is_active=True)
            )
        count = services.start_count(
            request._request, outlet, ingredients=chosen, note=data["note"]
        )
        return Response(
            CountSerializer(_count_for(request, count.public_id)).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(tags=["inventory"])
class CountDetailView(generics.GenericAPIView):
    serializer_class = CountSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = VIEW

    def get(self, request: Request, public_id: UUID) -> Response:
        return Response(CountSerializer(_count_for(request, public_id)).data)


@extend_schema(tags=["inventory"])
class CountEntriesView(generics.GenericAPIView):
    """Save counted quantities (in the unit given, default the base unit); null clears."""

    serializer_class = CountSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = ADJUST

    @extend_schema(request=CountEntriesSerializer, responses={200: CountSerializer})
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(CountEntriesSerializer(data=request.data))
        _count_for(request, public_id)
        services.enter_counts(
            request._request,
            public_id,
            [
                services.CountEntry(
                    ingredient=e["ingredient"], quantity=e["quantity"], uom=e.get("uom")
                )
                for e in data["entries"]
            ],
        )
        return Response(CountSerializer(_count_for(request, public_id)).data)


@extend_schema(tags=["inventory"])
class CountPostView(generics.GenericAPIView):
    """Post the count: variances against the system quantity now become adjustments."""

    serializer_class = CountSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = ADJUST

    @extend_schema(request=CountPostSerializer, responses={200: CountSerializer})
    @idempotent()
    def post(self, request: Request, public_id: UUID) -> Response:
        data = _validated(CountPostSerializer(data=request.data or {}))
        count = _count_for(request, public_id)
        approved = _approved(
            request,
            services.ADJUST_APPROVE,
            count.outlet,
            services.count_variance_estimate(count),
            Decimal(settings_for(count.outlet).adjustment_approval_value),
            data,
        )
        services.post_count(request._request, public_id, approved=approved)
        return Response(CountSerializer(_count_for(request, public_id)).data)


@extend_schema(tags=["inventory"])
class CountCancelView(generics.GenericAPIView):
    serializer_class = CountSerializer
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = ADJUST

    @extend_schema(request=None, responses={200: CountSerializer})
    def post(self, request: Request, public_id: UUID) -> Response:
        _count_for(request, public_id)
        services.cancel_count(request._request, public_id)
        return Response(CountSerializer(_count_for(request, public_id)).data)
