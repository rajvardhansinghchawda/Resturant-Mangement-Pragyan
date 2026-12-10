"""The menu the POS loads for one outlet (build plan §8 ``pos-menu``, edge case M13).

One JSON document with everything the POS needs to take orders offline-fast: active
categories in order, their active items with this outlet's price, availability (86)
and kitchen station, variants, modifier groups, and today's tax rates.

- Items in a deactivated category are left out (M10). Items switched off at this outlet
  are included with ``is_available: false`` so the POS can grey them out.
- The document is cached in Redis under (schema, outlet, menu revision, date). Any menu
  change bumps the revision (services.bump_menu_revision), so a stale copy is never
  served; the date is in the key because tax rates are effective-dated.
- The response has an ETag; a POS that sends ``If-None-Match`` gets 304 when nothing
  changed. 500 items stay well under 300 KB gzipped (tested).
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from typing import Any

from django.core.cache import cache
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.utils import timezone

from apps.tenant.menu.models import (
    MenuCategory,
    MenuItem,
    MenuItemModifierGroup,
    MenuItemVariant,
    ModifierGroup,
    ModifierOption,
    OutletMenuItem,
)
from apps.tenant.menu.services import menu_revision
from apps.tenant.outlets.models import KitchenStation, Outlet
from apps.tenant.restaurant.models import TaxCategory
from apps.tenant.restaurant.services import rate_for, tax_configuration_for
from common.business_date import outlet_business_date
from common.money import money_str

CACHE_SECONDS = 24 * 60 * 60


def _id(value: Any) -> str:
    return str(value)


def build_pos_menu(outlet: Outlet) -> dict[str, Any]:
    today = outlet_business_date(outlet)
    config = tax_configuration_for(outlet, today)
    stations = list(KitchenStation.objects.filter(outlet=outlet, is_active=True))
    default_station = next((s for s in stations if s.is_default), None)
    station_ids = {s.pk: s.public_id for s in stations}

    rows = {r.item_id: r for r in OutletMenuItem.objects.filter(outlet=outlet)}
    categories = list(MenuCategory.objects.filter(is_active=True))
    items = list(
        MenuItem.objects.filter(is_active=True, category__is_active=True).select_related(
            "tax_category"
        )
    )
    variants: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for v in MenuItemVariant.objects.filter(is_active=True, item__is_active=True):
        variants[v.item_id].append(
            {
                "id": _id(v.public_id),
                "name": v.name,
                "price": money_str(v.price),
                "is_default": v.is_default,
            }
        )
    groups = {g.pk: g for g in ModifierGroup.objects.filter(is_active=True)}
    links: dict[int, list[str]] = defaultdict(list)
    for link in MenuItemModifierGroup.objects.filter(group_id__in=groups):
        links[link.item_id].append(_id(groups[link.group_id].public_id))
    options: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for o in ModifierOption.objects.filter(is_active=True, group_id__in=groups):
        options[o.group_id].append(
            {"id": _id(o.public_id), "name": o.name, "price_delta": money_str(o.price_delta)}
        )

    by_category: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        row = rows.get(item.pk)
        override = row.price_override if row else None
        station_pk = row.station_id if row and row.station_id in station_ids else None
        station = (
            station_ids.get(station_pk)
            if station_pk
            else (default_station.public_id if default_station else None)
        )
        by_category[item.category_id].append(
            {
                "id": _id(item.public_id),
                "name": item.name,
                "short_code": item.short_code,
                "food_type": item.food_type,
                "price": money_str(
                    override if override is not None and not variants[item.pk] else item.base_price
                ),
                "is_available": row.is_available if row else True,
                "station": _id(station) if station else None,
                "tax_category": _id(item.tax_category.public_id),
                "hsn_sac": item.hsn_sac or item.tax_category.hsn_sac,
                "allow_fractional_qty": item.allow_fractional_qty,
                "variants": variants.get(item.pk, []),
                "modifier_groups": links.get(item.pk, []),
            }
        )

    tax_categories = []
    for category in TaxCategory.objects.filter(is_active=True):
        rate = rate_for(category, today)
        tax_categories.append(
            {
                "id": _id(category.public_id),
                "name": category.name,
                "cgst": str(rate.cgst) if rate else "0",
                "sgst": str(rate.sgst) if rate else "0",
                "igst": str(rate.igst) if rate else "0",
                "cess": str(rate.cess) if rate else "0",
            }
        )

    return {
        "outlet": _id(outlet.public_id),
        "revision": menu_revision(),
        "business_date": today.isoformat(),
        "generated_at": timezone.now(),
        "registration_type": config.registration_type if config else "REGULAR",
        "prices_include_tax": config.prices_include_tax if config else False,
        "stations": [
            {"id": _id(s.public_id), "name": s.name, "is_default": s.is_default} for s in stations
        ],
        "tax_categories": tax_categories,
        "modifier_groups": [
            {
                "id": _id(g.public_id),
                "name": g.name,
                "min_select": g.min_select,
                "max_select": g.max_select,
                "options": options.get(g.pk, []),
            }
            for g in groups.values()
        ],
        "categories": [
            {"id": _id(c.public_id), "name": c.name, "items": by_category[c.pk]}
            for c in categories
            if by_category[c.pk]
        ],
    }


def cached_pos_menu(outlet: Outlet) -> tuple[bytes, str]:
    """(JSON body, ETag) for the outlet, from cache when the menu hasn't changed."""
    key = (
        f"posmenu:{connection.schema_name}:{outlet.pk}:"  # type: ignore[attr-defined]
        f"{menu_revision()}:{outlet_business_date(outlet).isoformat()}"
    )
    hit = cache.get(key)
    if hit is not None:
        return hit["body"], hit["etag"]
    body = json.dumps(build_pos_menu(outlet), cls=DjangoJSONEncoder, separators=(",", ":"))
    data = body.encode()
    etag = '"' + hashlib.sha256(data).hexdigest()[:32] + '"'
    cache.set(key, {"body": data, "etag": etag}, CACHE_SECONDS)
    return data, etag
