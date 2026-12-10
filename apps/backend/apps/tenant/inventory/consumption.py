"""Stock used by sales, and given back by cancellations (build plan §12.5, edge cases
I2-I6, I13-I16).

Called by the order service, inside its transaction, after the order row is locked:

- ``after_send``      lines just sent to the kitchen. Posted now when the order's
                      trigger is PLACED (the default, decision D3).
- ``after_ready``     posts lines whose kitchen ticket is READY/DONE when the trigger
                      is READY.
- ``after_cancel``    lines just cancelled (or the whole order cancelled/voided).

Rules
-----
- The trigger is copied onto the order when it is placed
  (``Order.consumption_trigger_snapshot``), so changing the setting while orders are
  open never posts a line twice or skips it (I5).
- Each line is posted once (``OrderItem.stock_posted_at``). Its movements carry the
  line's id, so a cancel reverses exactly what was taken, at the cost it was taken at,
  whatever the recipe says today (I2, I6).
- Quantity per ingredient = recipe qty x (1 + wastage %) x line qty / yield, plus the
  chosen modifiers' ingredients x line qty, in base units, rounded to 3 decimals (I13,
  I14, I15). Variant recipe -> item recipe -> none: a line with no recipe is sold
  normally and flagged (``stock_has_recipe = False``) for recipe coverage.
- Cancel, food not made: CONSUMPTION_REVERSAL of what is still outstanding on the line
  (or the cancelled share of it when part of a line is cancelled, O18).
- Cancel/void, food made: the stock stays used. It is re-tagged with an equal pair,
  CONSUMPTION_REVERSAL + WASTAGE "void - food made", so reports show it as waste (I3).
  A line that was cooked but not yet posted (trigger READY) is posted as WASTAGE.
- Negative stock: with the outlet's BLOCK policy, a sale that would go below zero is
  refused (``409 insufficient_stock``) unless a manager overrides it; otherwise it is
  allowed and the stock screen shows the alert. Postings by the system (reversals,
  READY-trigger consumption, food-made wastage) are never blocked: the food is cooked.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.db.models import Prefetch, Sum
from django.utils import timezone

from apps.tenant.inventory.models import (
    ModifierRecipe,
    MovementType,
    Recipe,
    RecipeIngredient,
    StockMovement,
)
from apps.tenant.inventory.posting import Negative, Posting, PostLine, post_movements, round_cost
from apps.tenant.inventory.units import ConversionError, factor_for
from apps.tenant.menu.models import ModifierOption
from apps.tenant.orders.models import KitchenTicket, Order, OrderItem
from common.money import round_qty

PLACED, READY = "PLACED", "READY"
FOOD_MADE_REASON = "void - food made"
CANCEL_REASON = "order cancelled"
HUNDRED = Decimal("100")


@dataclass(frozen=True)
class StockOverride:
    """A manager allowed this sale to take stock below zero under the BLOCK policy.
    ``approver_user_id`` None = the person placing it holds the permission."""

    approver_user_id: int | None


def _settings(order: Order) -> Any:
    from apps.tenant.restaurant.services import settings_for

    return settings_for(order.outlet)


def trigger_for(order: Order) -> str:
    """The order's trigger, copied from the outlet setting the first time it is needed
    (when the order is placed)."""
    if not order.consumption_trigger_snapshot:
        order.consumption_trigger_snapshot = _settings(order).consumption_trigger
        order.save(update_fields=["consumption_trigger_snapshot"])
    return str(order.consumption_trigger_snapshot)


# --- what a line uses ---------------------------------------------------------------------


Recipes = dict[tuple[int, int | None], Recipe]  # (menu item id, variant id or None)


def recipes_for(lines: list[OrderItem]) -> Recipes:
    """The active recipes of these lines' dishes, with their ingredients, in two queries
    however many lines there are."""
    found = Recipe.objects.filter(
        menu_item_id__in={line.menu_item_id for line in lines}, is_active=True
    ).prefetch_related(
        Prefetch(
            "lines",
            queryset=RecipeIngredient.objects.select_related("ingredient__base_uom", "uom"),
        )
    )
    return {(r.menu_item_id, r.variant_id): r for r in found}


def requirements(
    line: OrderItem, quantity: Decimal | None = None, recipes: Recipes | None = None
) -> tuple[dict[int, Decimal], bool]:
    """Base-unit quantity per ingredient id for ``quantity`` (default: the line's) of
    this line, and whether the item had a recipe."""
    qty = Decimal(line.quantity if quantity is None else quantity)
    needs: dict[int, Decimal] = defaultdict(Decimal)
    if recipes is None:
        recipes = recipes_for([line])
    # The variant's own recipe wins, else the dish's.
    recipe = recipes.get((line.menu_item_id, line.variant_id)) or recipes.get(
        (line.menu_item_id, None)
    )
    if recipe is not None:
        yield_qty = Decimal(recipe.yield_qty)
        for ri in recipe.lines.all():
            try:
                factor = factor_for(ri.ingredient, ri.uom)
            except ConversionError:  # pragma: no cover - recipes are validated on save
                continue
            extra = Decimal(1) + Decimal(ri.wastage_pct) / HUNDRED
            needs[ri.ingredient_id] += Decimal(ri.quantity) * factor * extra * qty / yield_qty
    option_ids = [m.get("id") for m in (line.modifiers_snapshot or []) if m.get("id")]
    if option_ids:
        options = list(
            ModifierOption.objects.filter(public_id__in=option_ids).values_list("pk", flat=True)
        )
        for mr in ModifierRecipe.objects.filter(modifier_option_id__in=options).select_related(
            "ingredient__base_uom", "uom"
        ):
            try:
                factor = factor_for(mr.ingredient, mr.uom)
            except ConversionError:  # pragma: no cover - validated on save
                continue
            needs[mr.ingredient_id] += Decimal(mr.quantity) * factor * qty
    rounded = {i: round_qty(q) for i, q in needs.items()}
    return {i: q for i, q in rounded.items() if q > 0}, recipe is not None


# --- posting -------------------------------------------------------------------------------


def _consume(
    order: Order,
    lines: list[OrderItem],
    *,
    negative: Negative,
    user_id: int | None,
    approver_user_id: int | None,
    now: datetime,
) -> list[StockMovement]:
    post: list[PostLine] = []
    with_recipe: list[int] = []
    without: list[int] = []
    recipes = recipes_for(lines)
    for line in sorted(lines, key=lambda x: x.pk):
        needs, has_recipe = requirements(line, recipes=recipes)
        (with_recipe if has_recipe else without).append(line.pk)
        post.extend(
            PostLine(ingredient_id=i, quantity=q, order_item_id=line.pk) for i, q in needs.items()
        )
    movements = post_movements(
        Posting(
            outlet=order.outlet,
            movement_type=MovementType.SALE_CONSUMPTION,
            reference_type="order",
            reference_id=str(order.public_id),
            reason=f"order {order.order_no or ''}".strip(),
            actor_user_id=user_id,
            approver_user_id=approver_user_id,
            negative=negative,
        ),
        post,
    )
    if with_recipe:
        OrderItem.objects.filter(pk__in=with_recipe).update(
            stock_posted_at=now, stock_has_recipe=True
        )
    if without:
        OrderItem.objects.filter(pk__in=without).update(stock_posted_at=now, stock_has_recipe=False)
    return movements


def after_send(
    order: Order,
    lines: list[OrderItem],
    *,
    user_id: int | None,
    override: StockOverride | None = None,
    now: datetime | None = None,
) -> list[StockMovement]:
    """Lines just sent to the kitchen: posted now if the order's trigger is PLACED."""
    if trigger_for(order) != PLACED:
        return []
    todo = [line for line in lines if line.stock_posted_at is None]
    if not todo:
        return []
    block = _settings(order).negative_stock_policy == "BLOCK"
    movements = _consume(
        order,
        todo,
        negative=Negative.BLOCK if block and override is None else Negative.ALLOW,
        user_id=user_id,
        approver_user_id=override.approver_user_id if override else None,
        now=now or timezone.now(),
    )
    if block and override is not None:
        went_negative = [m for m in movements if m.balance_after < 0]
        if went_negative:
            from apps.tenant.audit import actions
            from apps.tenant.audit.services import record_event

            record_event(
                actions.STOCK_NEGATIVE_OVERRIDE,
                actor_user_id=user_id,
                approver_user_id=override.approver_user_id,
                outlet_id=order.outlet_id,
                target_type="order",
                target_id=order.public_id,
                data={
                    "order_no": order.order_no,
                    "ingredients": sorted({m.ingredient.name for m in went_negative}),
                },
            )
    return movements


def after_ready(order: Order, *, now: datetime | None = None) -> list[StockMovement]:
    """Trigger READY: post the lines whose kitchen ticket is now READY or DONE."""
    if order.consumption_trigger_snapshot != READY:
        return []
    lines = list(
        order.items.filter(
            status=OrderItem.Status.ACTIVE,
            stock_posted_at__isnull=True,
            kot__status__in=[KitchenTicket.Status.READY, KitchenTicket.Status.DONE],
        )
    )
    if not lines:
        return []
    return _consume(
        order,
        lines,
        negative=Negative.ALLOW,
        user_id=None,
        approver_user_id=None,
        now=now or timezone.now(),
    )


def _outstanding(source_id: int) -> dict[int, tuple[Decimal, Decimal]]:
    """Per ingredient: what is still consumed by this line (positive, base units) and
    the unit cost it was taken at."""
    rows = (
        StockMovement.objects.filter(
            order_item_id=source_id,
            movement_type__in=[
                MovementType.SALE_CONSUMPTION,
                MovementType.CONSUMPTION_REVERSAL,
            ],
        )
        .values("ingredient_id")
        .annotate(qty=Sum("quantity"))
    )
    taken = (
        StockMovement.objects.filter(
            order_item_id=source_id, movement_type=MovementType.SALE_CONSUMPTION
        )
        .values("ingredient_id")
        .annotate(qty=Sum("quantity"), value=Sum("value"))
    )
    cost = {
        r["ingredient_id"]: (
            round_cost(Decimal(r["value"]) / Decimal(r["qty"])) if r["qty"] else Decimal("0")
        )
        for r in taken
    }
    return {
        r["ingredient_id"]: (-Decimal(r["qty"]), cost.get(r["ingredient_id"], Decimal("0")))
        for r in rows
        if Decimal(r["qty"]) < 0
    }


def after_cancel(
    order: Order,
    lines: list[OrderItem],
    *,
    food_made: bool | None,
    user_id: int | None,
    approver_user_id: int | None,
    reason: str,
    now: datetime | None = None,
) -> list[StockMovement]:
    """Lines just cancelled. Reverse (food not made) or re-tag as waste (food made)."""
    if not lines:
        return []
    now = now or timezone.now()
    fresh = {
        row.pk: row
        for row in OrderItem.objects.filter(pk__in=[line.pk for line in lines]).select_related(
            "split_from"
        )
    }
    reverse: list[PostLine] = []
    waste: list[PostLine] = []
    cooked_unposted: list[OrderItem] = []
    for pk in sorted(fresh):
        line = fresh[pk]
        if line.stock_posted_at is None:
            if food_made and line.kot_id is not None:
                cooked_unposted.append(line)
            continue
        source, fraction = line, Decimal(1)
        own = StockMovement.objects.filter(order_item_id=line.pk).exists()
        if not own and line.split_from is not None:  # part of a line was cancelled (O18)
            source = line.split_from
            whole = Decimal(source.quantity) + Decimal(line.quantity)
            fraction = Decimal(line.quantity) / whole
        for ingredient_id, (qty, cost) in _outstanding(source.pk).items():
            back = qty if fraction == 1 else round_qty(qty * fraction)
            if back <= 0:
                continue
            reverse.append(
                PostLine(
                    ingredient_id=ingredient_id,
                    quantity=back,
                    unit_cost=cost,
                    order_item_id=source.pk,
                    keep_avg=bool(food_made),
                )
            )
            if food_made:
                waste.append(
                    PostLine(
                        ingredient_id=ingredient_id,
                        quantity=back,
                        unit_cost=cost,
                        order_item_id=source.pk,
                        keep_avg=True,
                    )
                )
    for line in cooked_unposted:
        needs, _ = requirements(line)
        waste.extend(
            PostLine(ingredient_id=i, quantity=q, order_item_id=line.pk) for i, q in needs.items()
        )
    base: dict[str, Any] = {
        "outlet": order.outlet,
        "reference_type": "order",
        "reference_id": str(order.public_id),
        "actor_user_id": user_id,
        "approver_user_id": approver_user_id,
        "note": reason[:200],
        "negative": Negative.ALLOW,
    }
    label = FOOD_MADE_REASON if food_made else CANCEL_REASON
    movements = post_movements(
        Posting(movement_type=MovementType.CONSUMPTION_REVERSAL, reason=label, **base), reverse
    )
    movements += post_movements(
        Posting(movement_type=MovementType.WASTAGE, reason=FOOD_MADE_REASON, **base), waste
    )
    if cooked_unposted:
        OrderItem.objects.filter(pk__in=[line.pk for line in cooked_unposted]).update(
            stock_posted_at=now
        )
    return movements
