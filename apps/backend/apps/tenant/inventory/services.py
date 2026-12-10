"""Inventory services: every change to inventory goes through here (build plan §12).

Master data (units, ingredients, recipes) is versioned and audited like the menu.
Stock documents (opening stock, goods receipts, wastage, adjustments, stock counts)
post movements through ``posting.post_movements`` in the same transaction, so a document
and its movements are saved together or not at all.

Approvals (build plan §3, §12.8): wastage and adjustments above the outlet's
``wastage_approval_value`` / ``adjustment_approval_value`` (₹) need a user holding
``inventory.wastage.approve`` / ``inventory.adjust.approve``, or that person's PIN. The
view checks an estimate first (and asks for the PIN); the service re-checks the real
value of what it posted and rolls everything back if it is over the limit without an
approval.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.utils import timezone

from apps.tenant.access.context import get_access
from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from apps.tenant.inventory.models import (
    BASE_UNIT_CODES,
    Dimension,
    GoodsReceipt,
    GoodsReceiptLine,
    Ingredient,
    IngredientUnitConversion,
    ModifierRecipe,
    MovementType,
    OutletIngredientSetting,
    Recipe,
    RecipeIngredient,
    StockAdjustment,
    StockBalance,
    StockCount,
    StockCountLine,
    StockMovement,
    UnitOfMeasure,
    WastageRecord,
)
from apps.tenant.inventory.posting import (
    Negative,
    Posting,
    PostLine,
    post_movements,
    round_cost,
)
from apps.tenant.inventory.units import ConversionError, factor_for, to_base_or_400
from apps.tenant.menu.models import MenuItem, MenuItemVariant, ModifierOption
from apps.tenant.outlets.models import Outlet
from common.changes import diff, snapshot
from common.errors import ApiError, ErrorCode
from common.money import round_money, round_qty
from common.validation import field_error
from common.versioning import bump_and_save, lock_versioned

INGREDIENT_FIELDS = ["name", "category", "base_uom", "purchase_uom", "is_active"]
RECIPE_FIELDS = ["yield_qty", "notes", "is_active"]
HUNDRED = Decimal("100")
WASTAGE_APPROVE = "inventory.wastage.approve"
ADJUST_APPROVE = "inventory.adjust.approve"


def _user_id(request: HttpRequest | None) -> int | None:
    access = get_access(request) if request is not None else None
    return access.user_id if access else None


def _settings(outlet: Outlet) -> Any:
    from apps.tenant.restaurant.services import settings_for

    return settings_for(outlet)


@dataclass(frozen=True)
class Approved:
    """How a thresholded action was allowed. ``ok`` False = nobody approved it (fine
    while it stays under the threshold)."""

    ok: bool
    approver_user_id: int | None = None


def _approval_needed(code: str, value: Decimal, limit: Decimal) -> ApiError:
    return ApiError(
        ErrorCode.APPROVAL_REQUIRED,
        f"₹{value} is above the ₹{limit} limit: a manager must approve this with their PIN.",
        details={"permission": code, "value": str(value), "limit": str(limit)},
    )


# --- Units ---------------------------------------------------------------------------------


@transaction.atomic
def create_unit(request: HttpRequest | None, data: dict[str, Any]) -> UnitOfMeasure:
    code = str(data["code"]).strip()
    if not code or " " in code:
        raise field_error("code", "Use a short code without spaces, e.g. crate.")
    if UnitOfMeasure.objects.filter(code__iexact=code).exists():
        raise field_error("code", "This unit already exists.")
    dimension = data["dimension"]
    factor = data.get("factor")
    if dimension == Dimension.PACK:
        factor = None
    elif not factor or Decimal(factor) <= 0:
        raise field_error(
            "factor", f"How many {BASE_UNIT_CODES[Dimension(dimension)]} is one {code}?"
        )
    unit = UnitOfMeasure.objects.create(
        code=code, name=str(data.get("name") or code).strip(), dimension=dimension, factor=factor
    )
    record_event(
        actions.UNIT_CREATED,
        request=request,
        target_type="unit",
        target_id=unit.public_id,
        data={"code": unit.code, "dimension": unit.dimension, "factor": str(unit.factor)},
    )
    return unit


# --- Ingredients ---------------------------------------------------------------------------


def _check_base(uom: UnitOfMeasure) -> None:
    if BASE_UNIT_CODES.get(Dimension(uom.dimension)) != uom.code.lower():
        raise field_error("base_uom", "Keep stock in g, ml or pc; other units convert to these.")


def _set_conversions(ingredient: Ingredient, conversions: list[dict[str, Any]]) -> None:
    seen: set[int] = set()
    for conv in conversions:
        uom = conv["uom"]
        if uom.pk == ingredient.base_uom_id:
            raise field_error("conversions", f"{uom.code} is the base unit already.")
        if uom.pk in seen:
            raise field_error("conversions", f"{uom.code} is listed twice.")
        if Decimal(conv["factor"]) <= 0:
            raise field_error("conversions", "A conversion must be more than 0.")
        seen.add(uom.pk)
    removed = IngredientUnitConversion.objects.filter(ingredient=ingredient).exclude(
        uom_id__in=seen
    )
    used = _units_in_use(ingredient) & set(removed.values_list("uom_id", flat=True))
    if used:
        codes = ", ".join(
            sorted(UnitOfMeasure.objects.filter(pk__in=used).values_list("code", flat=True))
        )
        raise field_error("conversions", f"Recipes still use {codes}; change them first.")
    removed.delete()
    for conv in conversions:
        IngredientUnitConversion.objects.update_or_create(
            ingredient=ingredient, uom=conv["uom"], defaults={"factor": conv["factor"]}
        )


def _units_in_use(ingredient: Ingredient) -> set[int]:
    units = set(
        RecipeIngredient.objects.filter(ingredient=ingredient, recipe__is_active=True).values_list(
            "uom_id", flat=True
        )
    )
    units |= set(
        ModifierRecipe.objects.filter(ingredient=ingredient).values_list("uom_id", flat=True)
    )
    return units


def _check_purchase_uom(ingredient: Ingredient) -> None:
    if ingredient.purchase_uom is None:
        return
    try:
        factor_for(ingredient, ingredient.purchase_uom)
    except ConversionError as exc:
        raise field_error("purchase_uom", str(exc)) from None


def recipes_using(ingredient: Ingredient) -> list[str]:
    names = [
        f"{ri.recipe.menu_item.name}"
        + (f" ({ri.recipe.variant.name})" if ri.recipe.variant else "")
        for ri in RecipeIngredient.objects.filter(
            ingredient=ingredient, recipe__is_active=True
        ).select_related("recipe__menu_item", "recipe__variant")
    ]
    names += [
        f"{mr.modifier_option.group.name}: {mr.modifier_option.name}"
        for mr in ModifierRecipe.objects.filter(ingredient=ingredient).select_related(
            "modifier_option__group"
        )
    ]
    return sorted(set(names))


@transaction.atomic
def create_ingredient(request: HttpRequest | None, data: dict[str, Any]) -> Ingredient:
    name = str(data["name"]).strip()
    if Ingredient.objects.filter(name__iexact=name).exists():
        raise field_error("name", "An ingredient with this name already exists.")
    _check_base(data["base_uom"])
    ingredient = Ingredient.objects.create(
        name=name,
        category=str(data.get("category") or "").strip(),
        base_uom=data["base_uom"],
        purchase_uom=data.get("purchase_uom"),
        created_by_id=_user_id(request),
    )
    _set_conversions(ingredient, data.get("conversions") or [])
    _check_purchase_uom(ingredient)
    record_event(
        actions.INGREDIENT_CREATED,
        request=request,
        target_type="ingredient",
        target_id=ingredient.public_id,
        after=snapshot(ingredient, INGREDIENT_FIELDS),
    )
    return ingredient


@transaction.atomic
def update_ingredient(
    request: HttpRequest | None, public_id: Any, version: int | None, data: dict[str, Any]
) -> Ingredient:
    ingredient = lock_versioned(Ingredient.objects.all(), public_id, version)
    before = snapshot(ingredient, INGREDIENT_FIELDS)
    if "name" in data:
        name = str(data["name"]).strip()
        if Ingredient.objects.filter(name__iexact=name).exclude(pk=ingredient.pk).exists():
            raise field_error("name", "An ingredient with this name already exists.")
        ingredient.name = name
    if "category" in data:
        ingredient.category = str(data["category"] or "").strip()
    if "base_uom" in data and data["base_uom"].pk != ingredient.base_uom_id:
        _check_base(data["base_uom"])
        if StockMovement.objects.filter(ingredient=ingredient).exists() or recipes_using(
            ingredient
        ):
            raise field_error(
                "base_uom", "Stock or recipes already use this ingredient; its unit is fixed."
            )
        ingredient.base_uom = data["base_uom"]
    if "purchase_uom" in data:
        ingredient.purchase_uom = data["purchase_uom"]
    if data.get("is_active") is False and ingredient.is_active:
        used = recipes_using(ingredient)
        if used:  # I7
            raise ApiError(
                ErrorCode.VALIDATION_ERROR,
                "Remove this ingredient from its recipes before archiving it.",
                details={"field_errors": {"is_active": [", ".join(used)]}, "recipes": used},
            )
    if "is_active" in data:
        ingredient.is_active = bool(data["is_active"])
    if "conversions" in data:
        _set_conversions(ingredient, data["conversions"] or [])
    _check_purchase_uom(ingredient)
    bump_and_save(ingredient)
    changed = diff(before, snapshot(ingredient, INGREDIENT_FIELDS))
    record_event(
        actions.INGREDIENT_UPDATED,
        request=request,
        target_type="ingredient",
        target_id=ingredient.public_id,
        before=changed["before"],
        after=changed["after"],
        data={"conversions_changed": "conversions" in data},
    )
    return ingredient


@transaction.atomic
def set_levels(
    request: HttpRequest | None,
    outlet: Outlet,
    ingredient: Ingredient,
    reorder_level: Decimal,
    critical_level: Decimal,
) -> OutletIngredientSetting:
    if critical_level < 0 or reorder_level < 0:
        raise field_error("reorder_level", "Levels can't be negative.")
    if critical_level > reorder_level:
        raise field_error("critical_level", "The critical level must not be above reorder.")
    row, _ = OutletIngredientSetting.objects.select_for_update().get_or_create(
        outlet=outlet, ingredient=ingredient
    )
    before = {"reorder_level": str(row.reorder_level), "critical_level": str(row.critical_level)}
    row.reorder_level, row.critical_level = round_qty(reorder_level), round_qty(critical_level)
    row.updated_by_id = _user_id(request)
    row.save()
    record_event(
        actions.INGREDIENT_LEVELS_UPDATED,
        request=request,
        outlet_id=outlet.pk,
        target_type="ingredient",
        target_id=ingredient.public_id,
        before=before,
        after={"reorder_level": str(row.reorder_level), "critical_level": str(row.critical_level)},
    )
    return row


# --- Recipes -------------------------------------------------------------------------------


def _check_lines(lines: list[dict[str, Any]], field: str = "lines") -> None:
    if not lines:
        raise field_error(field, "Add at least one ingredient.")
    seen: set[int] = set()
    for n, line in enumerate(lines):
        ingredient: Ingredient = line["ingredient"]
        if not ingredient.is_active:
            raise field_error(f"{field}[{n}].ingredient", f"{ingredient.name} is archived.")
        if ingredient.pk in seen:
            raise field_error(f"{field}[{n}].ingredient", f"{ingredient.name} is listed twice.")
        seen.add(ingredient.pk)
        if Decimal(line["quantity"]) <= 0:
            raise field_error(f"{field}[{n}].quantity", "Must be more than 0.")
        pct = Decimal(line.get("wastage_pct") or 0)
        if pct < 0 or pct > HUNDRED:
            raise field_error(f"{field}[{n}].wastage_pct", "Between 0 and 100.")
        try:  # I8: the recipe unit must convert to the ingredient's base unit
            factor_for(ingredient, line["uom"])
        except ConversionError as exc:
            raise field_error(f"{field}[{n}].uom", str(exc)) from None


def _write_lines(recipe: Recipe, lines: list[dict[str, Any]]) -> None:
    recipe.lines.all().delete()
    RecipeIngredient.objects.bulk_create(
        [
            RecipeIngredient(
                recipe=recipe,
                ingredient=line["ingredient"],
                quantity=round_qty(line["quantity"]),
                uom=line["uom"],
                wastage_pct=line.get("wastage_pct") or Decimal("0"),
                sort_order=n,
            )
            for n, line in enumerate(lines)
        ]
    )


def _lines_snapshot(recipe: Recipe) -> list[dict[str, str]]:
    return [
        {
            "ingredient": ri.ingredient.name,
            "quantity": str(ri.quantity),
            "uom": ri.uom.code,
            "wastage_pct": str(ri.wastage_pct),
        }
        for ri in recipe.lines.select_related("ingredient", "uom")
    ]


@transaction.atomic
def create_recipe(request: HttpRequest | None, data: dict[str, Any]) -> Recipe:
    item: MenuItem = data["menu_item"]
    variant: MenuItemVariant | None = data.get("variant")
    if variant is not None and variant.item_id != item.pk:
        raise field_error("variant", "This variant belongs to another item.")
    if Decimal(data.get("yield_qty") or 1) <= 0:
        raise field_error("yield_qty", "Must be more than 0.")
    _check_lines(data["lines"])
    exists = Recipe.objects.filter(menu_item=item, variant=variant, is_active=True).exists()
    if exists:
        raise field_error(
            "variant" if variant else "menu_item", "This item already has a recipe; edit it."
        )
    try:
        with transaction.atomic():
            recipe = Recipe.objects.create(
                menu_item=item,
                variant=variant,
                yield_qty=round_qty(data.get("yield_qty") or 1),
                notes=str(data.get("notes") or "").strip(),
                created_by_id=_user_id(request),
            )
    except IntegrityError:
        raise ApiError(
            ErrorCode.CONCURRENT_UPDATE, "Someone just added this recipe. Reload and edit it."
        ) from None
    _write_lines(recipe, data["lines"])
    record_event(
        actions.RECIPE_CREATED,
        request=request,
        target_type="recipe",
        target_id=recipe.public_id,
        data={
            "item": item.name,
            "variant": variant.name if variant else None,
            "yield_qty": str(recipe.yield_qty),
            "lines": _lines_snapshot(recipe),
        },
    )
    return recipe


@transaction.atomic
def update_recipe(
    request: HttpRequest | None, public_id: Any, version: int | None, data: dict[str, Any]
) -> Recipe:
    """Changes apply to sales from now on; stock already used is never recalculated (I6)."""
    recipe = lock_versioned(Recipe.objects.select_related("menu_item"), public_id, version)
    before = {**snapshot(recipe, RECIPE_FIELDS), "lines": _lines_snapshot(recipe)}
    if "yield_qty" in data:
        if Decimal(data["yield_qty"]) <= 0:
            raise field_error("yield_qty", "Must be more than 0.")
        recipe.yield_qty = round_qty(data["yield_qty"])
    if "notes" in data:
        recipe.notes = str(data["notes"] or "").strip()
    if data.get("is_active") is True and not recipe.is_active:
        clash = Recipe.objects.filter(
            menu_item_id=recipe.menu_item_id, variant_id=recipe.variant_id, is_active=True
        ).exists()
        if clash:
            raise field_error("is_active", "Another recipe for this item is active.")
    if "is_active" in data:
        recipe.is_active = bool(data["is_active"])
    if "lines" in data:
        _check_lines(data["lines"])
        _write_lines(recipe, data["lines"])
    bump_and_save(recipe)
    after = {**snapshot(recipe, RECIPE_FIELDS), "lines": _lines_snapshot(recipe)}
    changed = diff(before, after)
    record_event(
        actions.RECIPE_UPDATED,
        request=request,
        target_type="recipe",
        target_id=recipe.public_id,
        before=changed["before"],
        after=changed["after"],
        data={"item": recipe.menu_item.name},
    )
    return recipe


@transaction.atomic
def set_modifier_recipe(
    request: HttpRequest | None, option: ModifierOption, lines: list[dict[str, Any]]
) -> list[ModifierRecipe]:
    """Replace what a modifier option uses. An empty list clears it."""
    if lines:
        _check_lines(lines)
    ModifierRecipe.objects.filter(modifier_option=option).delete()
    rows = ModifierRecipe.objects.bulk_create(
        [
            ModifierRecipe(
                modifier_option=option,
                ingredient=line["ingredient"],
                quantity=round_qty(line["quantity"]),
                uom=line["uom"],
                updated_by_id=_user_id(request),
            )
            for line in lines
        ]
    )
    record_event(
        actions.MODIFIER_RECIPE_UPDATED,
        request=request,
        target_type="modifier_option",
        target_id=option.public_id,
        data={
            "option": option.name,
            "lines": [
                {
                    "ingredient": line["ingredient"].name,
                    "quantity": str(line["quantity"]),
                    "uom": line["uom"].code,
                }
                for line in lines
            ],
        },
    )
    return rows


# --- Opening stock and goods receipts --------------------------------------------------------


@dataclass(frozen=True)
class StockLineInput:
    ingredient: Ingredient
    quantity: Decimal
    uom: UnitOfMeasure
    rate: Decimal = Decimal("0")  # per ``uom``, before GST
    gst_pct: Decimal = Decimal("0")


def _active(ingredient: Ingredient, field: str) -> None:
    if not ingredient.is_active:
        raise field_error(field, f"{ingredient.name} is archived.")


@transaction.atomic
def post_opening_stock(
    request: HttpRequest | None, outlet: Outlet, lines: list[StockLineInput], note: str = ""
) -> tuple[list[StockMovement], list[str]]:
    """Opening stock: once per outlet and ingredient (build plan §12.8). Allowed after
    sales have started, with a warning (I11). Returns the movements and warnings."""
    if not lines:
        raise field_error("lines", "Add at least one ingredient.")
    post: list[PostLine] = []
    warnings: list[str] = []
    seen: set[int] = set()
    for n, line in enumerate(lines):
        _active(line.ingredient, f"lines[{n}].ingredient")
        if line.ingredient.pk in seen:
            raise field_error(f"lines[{n}].ingredient", f"{line.ingredient.name} is listed twice.")
        seen.add(line.ingredient.pk)
        opening = StockMovement.objects.filter(
            outlet=outlet, ingredient=line.ingredient, movement_type=MovementType.OPENING
        ).exists()
        if opening:
            raise field_error(
                f"lines[{n}].ingredient",
                f"{line.ingredient.name} already has opening stock here; use an adjustment.",
            )
        if StockMovement.objects.filter(outlet=outlet, ingredient=line.ingredient).exists():
            warnings.append(
                f"{line.ingredient.name} has had stock movements already; the opening stock "
                "is added to what is there."
            )
        if line.rate < 0:
            raise field_error(f"lines[{n}].rate", "Can't be negative.")
        base = to_base_or_400(line.ingredient, line.quantity, line.uom, f"lines[{n}].uom")
        unit_cost = round_cost(Decimal(line.rate) * Decimal(line.quantity) / base)
        post.append(PostLine(ingredient_id=line.ingredient.pk, quantity=base, unit_cost=unit_cost))
        if line.rate == 0:
            warnings.append(f"{line.ingredient.name} has no cost; stock value will show it.")
    batch = str(uuid.uuid4())
    try:
        with transaction.atomic():
            movements = post_movements(
                Posting(
                    outlet=outlet,
                    movement_type=MovementType.OPENING,
                    reference_type="opening",
                    reference_id=batch,
                    reason="opening stock",
                    note=note,
                    actor_user_id=_user_id(request),
                ),
                post,
            )
    except IntegrityError:  # two people entered it at the same moment
        raise ApiError(
            ErrorCode.CONCURRENT_UPDATE, "Opening stock was just entered by someone else."
        ) from None
    record_event(
        actions.OPENING_STOCK_POSTED,
        request=request,
        outlet_id=outlet.pk,
        target_type="opening",
        target_id=batch,
        data={
            "lines": [
                {
                    "ingredient": m.ingredient.name,
                    "quantity": str(m.quantity),
                    "unit_cost": str(m.unit_cost),
                }
                for m in movements
            ],
            "value": str(sum((m.value for m in movements), Decimal("0.00"))),
        },
    )
    return movements, warnings


@transaction.atomic
def create_receipt(
    request: HttpRequest | None, outlet: Outlet, data: dict[str, Any], lines: list[StockLineInput]
) -> GoodsReceipt:
    """Post a direct goods receipt. Rates exclude GST: the GST is stored on the line for
    the accountant; stock cost is the taxable rate (build plan §12.6)."""
    supplier = str(data.get("supplier_name") or "").strip()
    if not supplier:
        raise field_error("supplier_name", "Who supplied it?")
    if not lines:
        raise field_error("lines", "Add at least one line.")
    rows: list[GoodsReceiptLine] = []
    for n, line in enumerate(lines, start=1):
        field = f"lines[{n - 1}]"
        _active(line.ingredient, f"{field}.ingredient")
        if line.rate < 0:
            raise field_error(f"{field}.rate", "Can't be negative.")
        if line.gst_pct < 0 or line.gst_pct > HUNDRED:
            raise field_error(f"{field}.gst_pct", "Between 0 and 100.")
        base = to_base_or_400(line.ingredient, line.quantity, line.uom, f"{field}.uom")  # I9
        taxable = round_money(Decimal(line.quantity) * Decimal(line.rate))
        tax = round_money(taxable * Decimal(line.gst_pct) / HUNDRED)
        rows.append(
            GoodsReceiptLine(
                line_no=n,
                ingredient=line.ingredient,
                quantity=round_qty(line.quantity),
                uom=line.uom,
                base_quantity=base,
                rate=round_cost(line.rate),
                unit_cost=round_cost(Decimal(line.quantity) * Decimal(line.rate) / base),
                gst_pct=line.gst_pct,
                taxable_value=taxable,
                tax_amount=tax,
                total=taxable + tax,
            )
        )
    user_id = _user_id(request)
    from common.business_date import outlet_business_date

    receipt = GoodsReceipt.objects.create(
        outlet=outlet,
        supplier_name=supplier,
        supplier_invoice_no=str(data.get("supplier_invoice_no") or "").strip(),
        invoice_date=data.get("invoice_date"),
        notes=str(data.get("notes") or "").strip(),
        taxable_total=sum((r.taxable_value for r in rows), Decimal("0.00")),
        tax_total=sum((r.tax_amount for r in rows), Decimal("0.00")),
        total=sum((r.total for r in rows), Decimal("0.00")),
        business_date=outlet_business_date(outlet),
        created_by_id=user_id,
    )
    for row in rows:
        row.receipt = receipt
    GoodsReceiptLine.objects.bulk_create(rows)
    post_movements(
        Posting(
            outlet=outlet,
            movement_type=MovementType.PURCHASE_RECEIPT,
            reference_type="goods_receipt",
            reference_id=str(receipt.public_id),
            reason=supplier[:60],
            note=receipt.supplier_invoice_no,
            actor_user_id=user_id,
            business_date=receipt.business_date,
        ),
        [
            PostLine(ingredient_id=r.ingredient.pk, quantity=r.base_quantity, unit_cost=r.unit_cost)
            for r in rows
        ],
    )
    record_event(
        actions.GOODS_RECEIVED,
        request=request,
        outlet_id=outlet.pk,
        target_type="goods_receipt",
        target_id=receipt.public_id,
        data={
            "supplier": supplier,
            "invoice_no": receipt.supplier_invoice_no,
            "lines": len(rows),
            "taxable_total": str(receipt.taxable_total),
            "total": str(receipt.total),
        },
    )
    return receipt


# --- Wastage and adjustments ---------------------------------------------------------------


def estimate_value(outlet: Outlet, ingredient: Ingredient, base_quantity: Decimal) -> Decimal:
    row = StockBalance.objects.filter(outlet=outlet, ingredient=ingredient).first()
    avg = Decimal(row.avg_cost) if row else Decimal("0")
    return round_money(base_quantity * avg)


@transaction.atomic
def record_wastage(
    request: HttpRequest | None,
    outlet: Outlet,
    line: StockLineInput,
    *,
    reason: str,
    note: str,
    approved: Approved,
) -> WastageRecord:
    """You can't waste what you don't have: wastage never takes stock below zero."""
    _active(line.ingredient, "ingredient")
    base = to_base_or_400(line.ingredient, line.quantity, line.uom)
    user_id = _user_id(request)
    record = WastageRecord.objects.create(
        outlet=outlet,
        ingredient=line.ingredient,
        quantity=round_qty(line.quantity),
        uom=line.uom,
        base_quantity=base,
        reason=reason,
        note=note.strip(),
        actor_user_id=user_id,
        approver_user_id=approved.approver_user_id,
        business_date=_business_date(outlet),
    )
    (movement,) = post_movements(
        Posting(
            outlet=outlet,
            movement_type=MovementType.WASTAGE,
            reference_type="wastage",
            reference_id=str(record.public_id),
            reason=reason,
            note=note,
            actor_user_id=user_id,
            approver_user_id=approved.approver_user_id,
            business_date=record.business_date,
        ),
        [PostLine(ingredient_id=line.ingredient.pk, quantity=base)],
    )
    value = -Decimal(movement.value)
    limit = Decimal(_settings(outlet).wastage_approval_value)
    if value > limit and not approved.ok:
        raise _approval_needed(WASTAGE_APPROVE, value, limit)
    record.unit_cost, record.value = movement.unit_cost, value
    record.save(update_fields=["unit_cost", "value"])
    record_event(
        actions.WASTAGE_RECORDED,
        request=request,
        approver_user_id=approved.approver_user_id,
        outlet_id=outlet.pk,
        target_type="wastage",
        target_id=record.public_id,
        data={
            "ingredient": line.ingredient.name,
            "quantity": f"{record.quantity} {line.uom.code}",
            "base_quantity": str(base),
            "reason": reason,
            "value": str(value),
        },
    )
    return record


def _business_date(outlet: Outlet) -> Any:
    from common.business_date import outlet_business_date

    return outlet_business_date(outlet)


@transaction.atomic
def adjust_stock(
    request: HttpRequest | None,
    outlet: Outlet,
    line: StockLineInput,
    *,
    direction: str,
    reason: str,
    note: str,
    approved: Approved,
) -> StockAdjustment:
    if not reason.strip():
        raise field_error("reason", "Say why the stock is adjusted.")
    _active(line.ingredient, "ingredient")
    base = to_base_or_400(line.ingredient, line.quantity, line.uom)
    user_id = _user_id(request)
    adjustment = StockAdjustment.objects.create(
        outlet=outlet,
        ingredient=line.ingredient,
        direction=direction,
        quantity=round_qty(line.quantity),
        uom=line.uom,
        base_quantity=base,
        reason=reason.strip(),
        note=note.strip(),
        actor_user_id=user_id,
        approver_user_id=approved.approver_user_id,
        business_date=_business_date(outlet),
    )
    inbound = direction == StockAdjustment.Direction.IN
    (movement,) = post_movements(
        Posting(
            outlet=outlet,
            movement_type=MovementType.ADJUSTMENT_IN if inbound else MovementType.ADJUSTMENT_OUT,
            reference_type="adjustment",
            reference_id=str(adjustment.public_id),
            reason=reason.strip()[:60],
            note=note,
            actor_user_id=user_id,
            approver_user_id=approved.approver_user_id,
            business_date=adjustment.business_date,
        ),
        [PostLine(ingredient_id=line.ingredient.pk, quantity=base)],
    )
    value = abs(Decimal(movement.value))
    limit = Decimal(_settings(outlet).adjustment_approval_value)
    if value > limit and not approved.ok:
        raise _approval_needed(ADJUST_APPROVE, value, limit)
    adjustment.unit_cost, adjustment.value = movement.unit_cost, value
    adjustment.save(update_fields=["unit_cost", "value"])
    record_event(
        actions.STOCK_ADJUSTED,
        request=request,
        approver_user_id=approved.approver_user_id,
        outlet_id=outlet.pk,
        target_type="adjustment",
        target_id=adjustment.public_id,
        data={
            "ingredient": line.ingredient.name,
            "direction": direction,
            "base_quantity": str(base),
            "reason": adjustment.reason,
            "value": str(value),
        },
    )
    return adjustment


# --- Stock counts -------------------------------------------------------------------------


def _balance_qty(outlet: Outlet, ids: list[int]) -> dict[int, Decimal]:
    return {
        row["ingredient_id"]: Decimal(row["quantity"])
        for row in StockBalance.objects.filter(outlet=outlet, ingredient_id__in=ids).values(
            "ingredient_id", "quantity"
        )
    }


@transaction.atomic
def start_count(
    request: HttpRequest | None,
    outlet: Outlet,
    *,
    ingredients: list[Ingredient] | None,
    note: str = "",
) -> StockCount:
    """Snapshot the system quantity of each ingredient (all active ones by default)."""
    chosen = ingredients or list(Ingredient.objects.filter(is_active=True))
    if not chosen:
        raise field_error("ingredients", "There are no ingredients to count yet.")
    try:
        with transaction.atomic():
            count = StockCount.objects.create(
                outlet=outlet, note=note.strip(), started_by_id=_user_id(request)
            )
    except IntegrityError:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "A stock count is already open at this outlet. Finish or cancel it first.",
        ) from None
    qty = _balance_qty(outlet, [i.pk for i in chosen])
    StockCountLine.objects.bulk_create(
        [
            StockCountLine(
                count=count, ingredient=i, system_qty_at_start=qty.get(i.pk, Decimal("0"))
            )
            for i in chosen
        ]
    )
    record_event(
        actions.STOCK_COUNT_STARTED,
        request=request,
        outlet_id=outlet.pk,
        target_type="stock_count",
        target_id=count.public_id,
        data={"ingredients": len(chosen)},
    )
    return count


def _lock_open_count(public_id: Any) -> StockCount:
    count = StockCount.objects.select_for_update().filter(public_id=public_id).first()
    if count is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    if count.status != StockCount.Status.OPEN:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION, f"This count is {count.get_status_display().lower()}."
        )
    return count


@dataclass(frozen=True)
class CountEntry:
    ingredient: Ingredient
    quantity: Decimal | None  # None clears the count
    uom: UnitOfMeasure | None = None


@transaction.atomic
def enter_counts(
    request: HttpRequest | None, public_id: Any, entries: list[CountEntry]
) -> StockCount:
    """Save counted quantities (several people may count different shelves). An
    ingredient not on the count is added to it."""
    count = _lock_open_count(public_id)
    user_id, now = _user_id(request), timezone.now()
    lines = {line.ingredient_id: line for line in count.lines.select_for_update()}
    for n, entry in enumerate(entries):
        line = lines.get(entry.ingredient.pk)
        if line is None:
            qty = _balance_qty(count.outlet, [entry.ingredient.pk]).get(entry.ingredient.pk)
            line = StockCountLine.objects.create(
                count=count,
                ingredient=entry.ingredient,
                system_qty_at_start=qty if qty is not None else Decimal("0"),
            )
            lines[entry.ingredient.pk] = line
        if entry.quantity is None:
            line.counted_qty, line.counted_by_id, line.counted_at = None, None, None  # type: ignore[assignment]
        else:
            if entry.quantity < 0:
                raise field_error(f"entries[{n}].quantity", "Can't be negative.")
            uom = entry.uom or entry.ingredient.base_uom
            line.counted_qty = (
                Decimal("0")
                if entry.quantity == 0
                else to_base_or_400(entry.ingredient, entry.quantity, uom, f"entries[{n}].uom")
            )
            line.counted_by_id, line.counted_at = user_id, now
        line.save(update_fields=["counted_qty", "counted_by_id", "counted_at"])
    count.version += 1
    count.save(update_fields=["version", "updated_at"])
    return count


def count_variance_estimate(count: StockCount) -> Decimal:
    """Gross ₹ variance if the count were posted now (sum of |line value|)."""
    lines = [line for line in count.lines.all() if line.counted_qty is not None]
    balances = {
        b.ingredient_id: b
        for b in StockBalance.objects.filter(
            outlet=count.outlet, ingredient_id__in=[line.ingredient_id for line in lines]
        )
    }
    total = Decimal("0.00")
    for line in lines:
        b = balances.get(line.ingredient_id)
        qty, avg = (Decimal(b.quantity), Decimal(b.avg_cost)) if b else (Decimal(0), Decimal(0))
        total += abs(round_money((Decimal(line.counted_qty or 0) - qty) * avg))
    return total


@transaction.atomic
def post_count(request: HttpRequest | None, public_id: Any, *, approved: Approved) -> StockCount:
    """Variance = counted - system quantity NOW (I12), posted as ADJUSTMENT_IN/OUT."""
    count = _lock_open_count(public_id)
    lines = [line for line in count.lines.select_for_update() if line.counted_qty is not None]
    if not lines:
        raise field_error("entries", "Enter at least one counted quantity before posting.")
    outlet = count.outlet
    ids = sorted(line.ingredient_id for line in lines)
    # Lock every balance first (ingredient order); the posting below re-locks the same rows.
    StockBalance.objects.bulk_create(
        [StockBalance(outlet=outlet, ingredient_id=i) for i in ids], ignore_conflicts=True
    )
    current = {
        b.ingredient_id: Decimal(b.quantity)
        for b in StockBalance.objects.select_for_update()
        .filter(outlet=outlet, ingredient_id__in=ids)
        .order_by("ingredient_id")
    }
    ins: list[PostLine] = []
    outs: list[PostLine] = []
    for line in lines:
        line.system_qty_at_post = current[line.ingredient_id]
        line.variance_qty = round_qty(Decimal(line.counted_qty or 0) - line.system_qty_at_post)
        if line.variance_qty > 0:
            ins.append(PostLine(ingredient_id=line.ingredient_id, quantity=line.variance_qty))
        elif line.variance_qty < 0:
            outs.append(PostLine(ingredient_id=line.ingredient_id, quantity=-line.variance_qty))
    user_id = _user_id(request)
    business_date = _business_date(outlet)
    common: dict[str, Any] = {
        "outlet": outlet,
        "reference_type": "stock_count",
        "reference_id": str(count.public_id),
        "reason": "stock count",
        "actor_user_id": user_id,
        "approver_user_id": approved.approver_user_id,
        "business_date": business_date,
        "negative": Negative.BLOCK,
    }
    movements = post_movements(Posting(movement_type=MovementType.ADJUSTMENT_IN, **common), ins)
    movements += post_movements(Posting(movement_type=MovementType.ADJUSTMENT_OUT, **common), outs)
    by_ingredient = {m.ingredient_id: m for m in movements}
    gross = Decimal("0.00")
    net = Decimal("0.00")
    for line in lines:
        moved = by_ingredient.get(line.ingredient_id)
        line.unit_cost = moved.unit_cost if moved else Decimal("0")
        line.variance_value = Decimal(moved.value) if moved else Decimal("0.00")
        gross += abs(line.variance_value)
        net += line.variance_value
        line.save(
            update_fields=["system_qty_at_post", "variance_qty", "unit_cost", "variance_value"]
        )
    limit = Decimal(_settings(outlet).adjustment_approval_value)
    if gross > limit and not approved.ok:
        raise _approval_needed(ADJUST_APPROVE, gross, limit)
    count.status = StockCount.Status.POSTED
    count.posted_by_id = user_id
    count.approver_user_id = approved.approver_user_id
    count.posted_at = timezone.now()
    count.business_date = business_date
    count.variance_value = net
    count.version += 1
    count.save()
    record_event(
        actions.STOCK_COUNT_POSTED,
        request=request,
        approver_user_id=approved.approver_user_id,
        outlet_id=outlet.pk,
        target_type="stock_count",
        target_id=count.public_id,
        data={
            "lines_counted": len(lines),
            "lines_changed": len(movements),
            "variance_value": str(net),
            "gross_variance": str(gross),
        },
    )
    return count


@transaction.atomic
def cancel_count(request: HttpRequest | None, public_id: Any) -> StockCount:
    count = _lock_open_count(public_id)
    count.status = StockCount.Status.CANCELLED
    count.cancelled_at = timezone.now()
    count.version += 1
    count.save()
    record_event(
        actions.STOCK_COUNT_CANCELLED,
        request=request,
        outlet_id=count.outlet_id,
        target_type="stock_count",
        target_id=count.public_id,
    )
    return count
