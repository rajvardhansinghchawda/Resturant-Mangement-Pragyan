"""Today at one outlet (report R1, build plan §13.2).

Cached for at most 60 seconds per tenant (the cache key function adds the schema),
outlet and business date. A bill, payment or credit note drops it at once
(signals.py), so the money shown is never behind the invoices.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from django.core.cache import cache
from django.db.models import Count, Exists, OuterRef
from django.utils import timezone

from apps.tenant.inventory.selectors import summary as stock_summary
from apps.tenant.orders.models import TERMINAL, Order, OrderItem, OrderStatus
from apps.tenant.outlets.models import Outlet
from apps.tenant.reports import figures
from common.business_date import outlet_business_date
from common.money import ZERO

CACHE_SECONDS = 60


def _version_key(outlet_id: int) -> str:
    return f"dashboard-version:{outlet_id}"


def invalidate(outlet_id: int) -> None:
    cache.set(_version_key(outlet_id), uuid.uuid4().hex, 60 * 60 * 24)


def open_orders(outlet: Outlet) -> Any:
    """Orders that still need someone: not finished, and not an empty draft."""
    has_items = Exists(
        OrderItem.objects.filter(order=OuterRef("pk"), status=OrderItem.Status.ACTIVE)
    )
    return (
        Order.objects.filter(outlet=outlet)
        .exclude(status__in=TERMINAL)
        .annotate(has_items=has_items)
        .exclude(status=OrderStatus.DRAFT, has_items=False)
    )


def build(outlet: Outlet, day: date) -> dict[str, Any]:
    last_week = day - timedelta(days=7)
    before = figures.sales(outlet, last_week, last_week)
    by_status = {
        row["status"]: row["count"]
        for row in Order.objects.filter(outlet=outlet, business_date=day)
        .exclude(status=OrderStatus.DRAFT)
        .values("status")
        .annotate(count=Count("id"))
        .order_by("status")
    }
    waiting = open_orders(outlet)
    payments = figures.payments_by_method(outlet, day, day)
    stock = stock_summary(outlet)
    return {
        "business_date": day,
        "generated_at": timezone.now(),
        "sales": figures.sales(outlet, day, day),
        "refunds": figures.refunds(outlet, day, day),
        "payments": payments,
        "collections": sum((p["received"] for p in payments), ZERO),
        "orders": {
            "total": sum(by_status.values()),
            "by_status": [{"status": s, "count": c} for s, c in by_status.items()],
            "open": waiting.count(),
            "open_from_earlier_days": waiting.filter(business_date__lt=day).count(),
        },
        "top_items": figures.top_items(outlet, day, day),
        "low_stock": stock["low"] + stock["critical"] + stock["negative"],
        "last_week": {
            "business_date": last_week,
            "net": before["net"],
            "total_billed": before["total_billed"],
            "invoices": before["invoices"],
        },
    }


def dashboard(outlet: Outlet) -> dict[str, Any]:
    day = outlet_business_date(outlet)
    version = cache.get(_version_key(outlet.pk), "0")
    key = f"dashboard:{outlet.pk}:{day.isoformat()}:{version}"
    found: dict[str, Any] | None = cache.get(key)
    if found is None:
        found = build(outlet, day)
        cache.set(key, found, CACHE_SECONDS)
    return found
