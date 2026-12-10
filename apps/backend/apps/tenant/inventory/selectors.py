"""Inventory reads: stock on hand, alerts, value and recipe coverage (build plan §12.9,
§12.5). Alerts are worked out live from the balances, never stored:

    NEGATIVE  quantity < 0
    CRITICAL  quantity <= critical level (when one is set)
    LOW       quantity <= reorder level (when one is set)
    OK        otherwise
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from django.db.models import (
    Case,
    DecimalField,
    Exists,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce

from apps.tenant.inventory.models import (
    Ingredient,
    OutletIngredientSetting,
    Recipe,
    StockBalance,
)
from apps.tenant.menu.models import MenuItem
from apps.tenant.orders.models import OrderItem
from apps.tenant.outlets.models import Outlet
from common.money import round_money

ZERO_Q = Value(Decimal("0"), output_field=DecimalField(max_digits=14, decimal_places=3))
ZERO_C = Value(Decimal("0"), output_field=DecimalField(max_digits=16, decimal_places=6))
STATUSES = ("NEGATIVE", "CRITICAL", "LOW", "OK")


def stock_rows(outlet: Outlet, *, include_inactive: bool = False) -> QuerySet[Ingredient]:
    """Every ingredient with its quantity, average cost, levels and alert status at the
    outlet. Ingredients never stocked here show 0."""
    balance = StockBalance.objects.filter(outlet=outlet, ingredient=OuterRef("pk"))
    levels = OutletIngredientSetting.objects.filter(outlet=outlet, ingredient=OuterRef("pk"))
    qs = Ingredient.objects.select_related("base_uom", "purchase_uom")
    if not include_inactive:
        qs = qs.filter(is_active=True)
    return qs.annotate(
        on_hand=Coalesce(Subquery(balance.values("quantity")[:1]), ZERO_Q),
        avg_cost=Coalesce(Subquery(balance.values("avg_cost")[:1]), ZERO_C),
        reorder_level=Coalesce(Subquery(levels.values("reorder_level")[:1]), ZERO_Q),
        critical_level=Coalesce(Subquery(levels.values("critical_level")[:1]), ZERO_Q),
    ).annotate(
        stock_status=Case(
            When(on_hand__lt=0, then=Value("NEGATIVE")),
            When(
                Q(critical_level__gt=0) & Q(on_hand__lte=F("critical_level")),
                then=Value("CRITICAL"),
            ),
            When(Q(reorder_level__gt=0) & Q(on_hand__lte=F("reorder_level")), then=Value("LOW")),
            default=Value("OK"),
        )
    )


def filter_status(qs: QuerySet[Ingredient], wanted: str) -> QuerySet[Ingredient]:
    """``low`` means anything that needs attention (LOW, CRITICAL or NEGATIVE)."""
    wanted = wanted.strip().upper()
    if wanted in ("", "ALL"):
        return qs
    if wanted in ("LOW", "ALERTS"):
        return qs.filter(**{"stock_status__in": ["LOW", "CRITICAL", "NEGATIVE"]})
    return qs.filter(**{"stock_status": wanted})


def summary(outlet: Outlet) -> dict[str, Any]:
    fields = ("stock_status", "on_hand", "avg_cost")
    rows = list(stock_rows(outlet).values(*fields))
    counts = {status: 0 for status in STATUSES}
    value = Decimal("0.00")
    cost_missing = 0
    for row in rows:
        counts[row["stock_status"]] += 1
        qty, avg = Decimal(row["on_hand"]), Decimal(row["avg_cost"])
        if qty > 0:
            value += qty * avg
            if avg == 0:
                cost_missing += 1
    return {
        "ingredients": len(rows),
        "negative": counts["NEGATIVE"],
        "critical": counts["CRITICAL"],
        "low": counts["LOW"],
        "ok": counts["OK"],
        "stock_value": round_money(value),
        "cost_missing": cost_missing,
    }


def alerts(outlet: Outlet) -> list[Any]:
    """The ingredients that need attention, worst first (for the digest)."""
    order = {"NEGATIVE": 0, "CRITICAL": 1, "LOW": 2}
    rows = list(filter_status(stock_rows(outlet), "low"))
    return sorted(rows, key=lambda r: (order[r.stock_status], r.name.lower()))


def recipe_coverage(outlet: Outlet | None, start: date | None, end: date | None) -> dict[str, Any]:
    """Menu coverage: active items with a recipe (item or any variant). Sales coverage:
    quantity sold with a recipe / quantity sold (lines whose stock was posted)."""
    has_recipe = Exists(Recipe.objects.filter(menu_item=OuterRef("pk"), is_active=True))
    items = MenuItem.objects.filter(is_active=True).annotate(has_recipe=has_recipe)
    total_items = items.count()
    covered = items.filter(has_recipe=True).count()
    missing = list(
        items.filter(has_recipe=False)
        .order_by("name")
        .values("public_id", "name", "short_code")[:50]
    )
    sold = OrderItem.objects.filter(status=OrderItem.Status.ACTIVE, stock_posted_at__isnull=False)
    if outlet is not None:
        sold = sold.filter(order__outlet=outlet)
    if start is not None:
        sold = sold.filter(order__business_date__gte=start)
    if end is not None:
        sold = sold.filter(order__business_date__lte=end)
    totals = sold.aggregate(
        all=Coalesce(Sum("quantity"), ZERO_Q),
        with_recipe=Coalesce(Sum("quantity", filter=Q(stock_has_recipe=True)), ZERO_Q),
    )
    sold_qty, with_recipe = Decimal(totals["all"]), Decimal(totals["with_recipe"])
    top_missing = list(
        sold.filter(stock_has_recipe=False)
        .values("menu_item__public_id", "name_snapshot")
        .annotate(quantity=Sum("quantity"))
        .order_by("-quantity", "name_snapshot")[:10]
    )

    def pct(part: Decimal, whole: Decimal) -> Decimal:
        return round_money(part * 100 / whole) if whole else Decimal("0.00")

    return {
        "menu_items": total_items,
        "menu_items_with_recipe": covered,
        "menu_coverage_pct": pct(Decimal(covered), Decimal(total_items)),
        "sold_quantity": sold_qty,
        "sold_with_recipe": with_recipe,
        "sales_coverage_pct": pct(with_recipe, sold_qty),
        "items_without_recipe": [
            {"id": m["public_id"], "name": m["name"], "short_code": m["short_code"]}
            for m in missing
        ],
        "sold_without_recipe": [
            {"id": m["menu_item__public_id"], "name": m["name_snapshot"], "quantity": m["quantity"]}
            for m in top_missing
        ],
    }
