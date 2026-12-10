"""Ledger reconciliation (build plan §12.12, §17): for every outlet and ingredient,

    StockBalance.quantity == sum(StockMovement.quantity)

Run as a test, by ``manage.py check_stock_ledger`` and nightly by Celery Beat. A
mismatch means something changed stock outside the posting service: a bug to fix, never
something to "correct" by editing rows.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Sum

from apps.tenant.inventory.models import StockBalance, StockMovement


@dataclass(frozen=True)
class Mismatch:
    outlet_id: int
    ingredient_id: int
    balance: Decimal
    ledger: Decimal


def mismatches() -> list[Mismatch]:
    """Every (outlet, ingredient) whose balance differs from its movements, in the
    current tenant schema. Movements without a balance row count as a mismatch too."""
    ledger = {
        (row["outlet_id"], row["ingredient_id"]): Decimal(row["total"])
        for row in StockMovement.objects.values("outlet_id", "ingredient_id").annotate(
            total=Sum("quantity")
        )
    }
    balances = {
        (b.outlet_id, b.ingredient_id): Decimal(b.quantity) for b in StockBalance.objects.all()
    }
    found = []
    for key in sorted(set(ledger) | set(balances)):
        have, should = balances.get(key, Decimal("0")), ledger.get(key, Decimal("0"))
        if have != should:
            found.append(Mismatch(key[0], key[1], have, should))
    return found
