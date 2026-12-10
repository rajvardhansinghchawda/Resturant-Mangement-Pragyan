"""The posting service: the ONLY code that changes stock (build plan §12.4).

    post_movements(Posting(outlet, MovementType.WASTAGE, "wastage", ...), [PostLine(...)])

In the caller's transaction it:

1. makes sure a balance row exists for every ingredient (created at 0 if this outlet has
   never had any, edge case I16);
2. locks those balance rows in ingredient-id order: two postings that touch the same
   ingredients always lock them in the same order, so they wait instead of deadlocking;
3. works out every new quantity and refuses the whole posting with
   ``409 insufficient_stock`` (listing each short ingredient) if a line would take a
   balance below zero where that isn't allowed (§12.7);
4. writes one movement per line and the new balance.

Cost (weighted average, §12.6):
- inbound with a cost (opening, receipt, reversal of a sale):
  ``new_avg = (old_qty x old_avg + qty x cost) / (old_qty + qty)``, or simply ``cost``
  when the balance was zero or negative (so negative stock can't make nonsense costs);
- an adjustment in, and everything outbound, is valued at the current average;
- ``keep_avg`` lines (the "food made" re-tag pair, I3) are valued at the given cost and
  leave the average alone, so the pair nets to zero in quantity AND value.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from django.db import transaction

from apps.tenant.inventory.models import (
    COST_DECIMALS,
    INBOUND,
    Ingredient,
    MovementType,
    StockBalance,
    StockMovement,
)
from apps.tenant.outlets.models import Outlet
from common.business_date import outlet_business_date
from common.errors import ApiError, ErrorCode
from common.money import round_money, round_qty

COST_PLACES = Decimal(1).scaleb(-COST_DECIMALS)


def round_cost(value: Decimal) -> Decimal:
    return Decimal(value).quantize(COST_PLACES, rounding=ROUND_HALF_UP)


class Negative(StrEnum):
    """What to do when a line would take a balance below zero."""

    BLOCK = "BLOCK"  # 409 insufficient_stock (wastage, adjustments, BLOCK-policy sales)
    ALLOW = "ALLOW"  # sales under ALLOW / ALLOW_WITH_ALERT, system corrections


@dataclass(frozen=True)
class PostLine:
    ingredient_id: int
    quantity: Decimal  # > 0, in base units; the movement type gives the sign
    unit_cost: Decimal | None = None  # inbound at a known cost; or the keep_avg cost
    order_item_id: int | None = None
    keep_avg: bool = False


@dataclass(frozen=True)
class Posting:
    outlet: Outlet
    movement_type: str
    reference_type: str
    reference_id: str = ""
    reason: str = ""
    note: str = ""
    actor_user_id: int | None = None
    approver_user_id: int | None = None
    business_date: date | None = None
    negative: Negative = Negative.BLOCK


def _lock_balances(outlet: Outlet, ingredient_ids: list[int]) -> dict[int, StockBalance]:
    existing = set(
        StockBalance.objects.filter(outlet=outlet, ingredient_id__in=ingredient_ids).values_list(
            "ingredient_id", flat=True
        )
    )
    missing = [i for i in ingredient_ids if i not in existing]
    if missing:  # ON CONFLICT DO NOTHING: another till may create the same row now
        StockBalance.objects.bulk_create(
            [StockBalance(outlet=outlet, ingredient_id=i) for i in missing],
            ignore_conflicts=True,
        )
    # ORDER BY is applied before the row locks, so rows are locked in ingredient order.
    rows = (
        StockBalance.objects.select_for_update()
        .filter(outlet=outlet, ingredient_id__in=ingredient_ids)
        .order_by("ingredient_id")
    )
    return {row.ingredient_id: row for row in rows}


def shortage_error(shortages: list[dict[str, str]]) -> ApiError:
    names = ", ".join(s["name"] for s in shortages)
    return ApiError(
        ErrorCode.INSUFFICIENT_STOCK,
        f"Not enough stock: {names}.",
        details={"shortages": shortages},
    )


@transaction.atomic
def post_movements(posting: Posting, lines: list[PostLine]) -> list[StockMovement]:
    if not lines:
        return []
    inbound = posting.movement_type in INBOUND
    sign = Decimal(1) if inbound else Decimal(-1)
    ordered = sorted(lines, key=lambda line: line.ingredient_id)
    for line in ordered:
        if round_qty(line.quantity) <= 0:
            raise ValueError("PostLine.quantity must be positive")
    ids = sorted({line.ingredient_id for line in ordered})
    balances = _lock_balances(posting.outlet, ids)

    # Pass 1: would anything go below zero where it mustn't?
    running = {i: Decimal(balances[i].quantity) for i in ids}
    shortages: list[dict[str, str]] = []
    short_ids: set[int] = set()
    for line in ordered:
        running[line.ingredient_id] += sign * round_qty(line.quantity)
        if (
            not inbound
            and posting.negative == Negative.BLOCK
            and running[line.ingredient_id] < 0
            and line.ingredient_id not in short_ids
        ):
            short_ids.add(line.ingredient_id)
    if short_ids:
        ingredients = Ingredient.objects.select_related("base_uom").in_bulk(list(short_ids))
        for i in sorted(short_ids):
            needed = sum(
                (round_qty(line.quantity) for line in ordered if line.ingredient_id == i),
                Decimal("0"),
            )
            shortages.append(
                {
                    "ingredient": str(ingredients[i].public_id),
                    "name": ingredients[i].name,
                    "available": str(balances[i].quantity),
                    "needed": str(needed),
                    "unit": ingredients[i].base_uom.code,
                }
            )
        raise shortage_error(shortages)

    # Pass 2: write.
    day = posting.business_date or outlet_business_date(posting.outlet)
    movements: list[StockMovement] = []
    for line in ordered:
        balance = balances[line.ingredient_id]
        qty = round_qty(line.quantity)
        old_qty, old_avg = Decimal(balance.quantity), Decimal(balance.avg_cost)
        if line.keep_avg:
            unit_cost = round_cost(line.unit_cost if line.unit_cost is not None else old_avg)
            new_avg = old_avg
        elif inbound and line.unit_cost is not None:
            unit_cost = round_cost(line.unit_cost)
            if old_qty <= 0:
                new_avg = unit_cost
            else:
                new_avg = round_cost((old_qty * old_avg + qty * unit_cost) / (old_qty + qty))
        else:
            unit_cost, new_avg = old_avg, old_avg
        signed = sign * qty
        balance.quantity = round_qty(old_qty + signed)
        balance.avg_cost = new_avg
        balance.save(update_fields=["quantity", "avg_cost", "updated_at"])
        movements.append(
            StockMovement.objects.create(
                outlet=posting.outlet,
                ingredient_id=line.ingredient_id,
                movement_type=posting.movement_type,
                quantity=signed,
                unit_cost=unit_cost,
                value=round_money(signed * unit_cost),
                balance_after=balance.quantity,
                avg_cost_after=new_avg,
                reference_type=posting.reference_type,
                reference_id=posting.reference_id,
                order_item_id=line.order_item_id,
                reason=posting.reason[:60],
                note=posting.note[:200],
                actor_user_id=posting.actor_user_id,
                approver_user_id=posting.approver_user_id,
                business_date=day,
            )
        )
    return movements


def current_avg_cost(outlet: Outlet, ingredient: Ingredient) -> Decimal:
    """The average cost now, without locking (for previews and approval checks)."""
    row = StockBalance.objects.filter(outlet=outlet, ingredient=ingredient).first()
    return Decimal(row.avg_cost) if row else Decimal("0")


def available(outlet: Outlet, ingredient: Ingredient) -> Decimal:
    row = StockBalance.objects.filter(outlet=outlet, ingredient=ingredient).first()
    return Decimal(row.quantity) if row else Decimal("0")


__all__ = [
    "MovementType",
    "Negative",
    "PostLine",
    "Posting",
    "available",
    "current_avg_cost",
    "post_movements",
    "round_cost",
    "shortage_error",
]
