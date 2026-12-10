"""Menu changes: every write goes through here (build plan §8).

Each function runs in one transaction, checks ``version`` on the row it edits (409 when
someone else saved first) and writes audit events. Price changes (base price, variant
price, outlet override, modifier price) are always recorded as ``menu.price_changed``,
and switching an item off or on at an outlet as ``menu.availability_changed``.

Every change also bumps the menu revision, so cached POS menus are rebuilt (pos.py).

Rules:
- M6: a price may be zero (complimentary water) but never negative.
- M7: two items may share a name if their short codes differ; short codes are unique
  ignoring case.
- M10: deactivating a category hides its items from the POS; the response warns how many.
- M11: every item needs a tax category.
- Variants: the list sent is the full set; ones left out are deactivated. Exactly one
  active variant is the default (the first, if none is marked).
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.db.models import F
from django.http import HttpRequest

from apps.tenant.access.context import get_access
from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from apps.tenant.menu.models import (
    MenuCategory,
    MenuItem,
    MenuItemModifierGroup,
    MenuItemVariant,
    MenuState,
    ModifierGroup,
    ModifierOption,
    OutletMenuItem,
)
from apps.tenant.outlets.models import KitchenStation, Outlet
from apps.tenant.restaurant.models import TaxCategory
from common.changes import diff, snapshot
from common.errors import ApiError, ErrorCode
from common.india import HSN_SAC_PATTERN
from common.money import round_money
from common.validation import field_error, field_errors
from common.versioning import bump_and_save, lock_versioned

SHORT_CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,11}$")
CATEGORY_FIELDS = ["name", "sort_order", "is_active"]
ITEM_FIELDS = [
    "category",
    "name",
    "short_code",
    "description",
    "food_type",
    "base_price",
    "tax_category",
    "hsn_sac",
    "image_url",
    "is_active",
    "sort_order",
    "allow_fractional_qty",
]
GROUP_FIELDS = ["name", "min_select", "max_select", "is_active", "sort_order"]


def _actor(request: HttpRequest | None) -> int | None:
    access = get_access(request) if request is not None else None
    return access.user_id if access else None


# --- Revision (POS menu cache key) --------------------------------------------------


def bump_menu_revision() -> None:
    if not MenuState.objects.filter(singleton=True).update(revision=F("revision") + 1):
        MenuState.objects.get_or_create(singleton=True)


def menu_revision() -> int:
    state, _ = MenuState.objects.get_or_create(singleton=True)
    return int(state.revision)


# --- Categories ----------------------------------------------------------------------


@transaction.atomic
def create_category(request: HttpRequest | None, data: dict[str, Any]) -> MenuCategory:
    name = data["name"].strip()
    if MenuCategory.objects.filter(name__iexact=name).exists():
        raise field_error("name", "A category with this name already exists.")
    category = MenuCategory.objects.create(**{**data, "name": name}, created_by_id=_actor(request))
    record_event(
        actions.MENU_CATEGORY_CREATED,
        request=request,
        target_type="menu_category",
        target_id=category.public_id,
        after=snapshot(category, CATEGORY_FIELDS),
    )
    bump_menu_revision()
    return category


@transaction.atomic
def update_category(
    request: HttpRequest | None, public_id: Any, version: int | None, data: dict[str, Any]
) -> tuple[MenuCategory, list[str]]:
    category = lock_versioned(MenuCategory.objects.all(), public_id, version)
    if "name" in data:
        data = {**data, "name": data["name"].strip()}
        if MenuCategory.objects.filter(name__iexact=data["name"]).exclude(pk=category.pk).exists():
            raise field_error("name", "A category with this name already exists.")
    warnings: list[str] = []
    if data.get("is_active") is False and category.is_active:
        hidden = category.items.filter(is_active=True).count()
        if hidden:
            warnings.append(
                f"{hidden} active item(s) in this category are now hidden from the POS."
            )
    before = snapshot(category, CATEGORY_FIELDS)
    for key, value in data.items():
        setattr(category, key, value)
    bump_and_save(category)
    changed = diff(before, snapshot(category, CATEGORY_FIELDS))
    if changed["after"]:
        record_event(
            actions.MENU_CATEGORY_UPDATED,
            request=request,
            target_type="menu_category",
            target_id=category.public_id,
            **changed,
        )
        bump_menu_revision()
    return category, warnings


# --- Items ---------------------------------------------------------------------------


def _clean_item(data: dict[str, Any], item: MenuItem | None) -> dict[str, Any]:
    clean = dict(data)
    errors: dict[str, list[str]] = {}
    if "name" in clean:
        clean["name"] = clean["name"].strip()
    if "short_code" in clean:
        clean["short_code"] = clean["short_code"].strip().upper()
        if not SHORT_CODE_PATTERN.match(clean["short_code"]):
            errors["short_code"] = ["Use 1-12 letters, digits or hyphens, e.g. PBM."]
        else:
            taken = MenuItem.objects.filter(short_code__iexact=clean["short_code"])
            if item is not None:
                taken = taken.exclude(pk=item.pk)
            if taken.exists():
                errors["short_code"] = ["Another item already uses this short code."]
    if "base_price" in clean:
        clean["base_price"] = round_money(clean["base_price"])
        if clean["base_price"] < 0:
            errors["base_price"] = ["A price can't be negative."]
    category = clean.get("category")
    if (
        category is not None
        and not category.is_active
        and (item is None or item.category_id != category.pk)
    ):
        errors["category"] = ["Choose an active category."]
    tax = clean.get("tax_category")
    if tax is not None and not tax.is_active:
        errors["tax_category"] = ["Choose an active tax category."]
    if clean.get("hsn_sac") and not HSN_SAC_PATTERN.match(clean["hsn_sac"]):
        errors["hsn_sac"] = ["An HSN/SAC code has 4 to 8 digits."]
    if errors:
        raise field_errors(errors)
    return clean


def _record_price(
    request: HttpRequest | None,
    item: MenuItem,
    before: Any,
    after: Any,
    *,
    what: str,
    outlet_id: int | None = None,
    source: str = "",
) -> None:
    data: dict[str, Any] = {"item": item.name, "short_code": item.short_code, "price": what}
    if source:
        data["source"] = source
    record_event(
        actions.MENU_PRICE_CHANGED,
        request=request,
        outlet_id=outlet_id,
        target_type="menu_item",
        target_id=item.public_id,
        before={"price": str(before) if before is not None else None},
        after={"price": str(after) if after is not None else None},
        data=data,
    )


@transaction.atomic
def create_item(
    request: HttpRequest | None,
    data: dict[str, Any],
    *,
    variants: list[dict[str, Any]] | None = None,
    modifier_groups: list[ModifierGroup] | None = None,
    source: str = "",
) -> MenuItem:
    for required in ("category", "tax_category", "name", "short_code"):
        if data.get(required) is None:
            raise field_error(required, "This field is required.")
    clean = _clean_item(data, None)
    if not clean.get("hsn_sac"):
        clean["hsn_sac"] = clean["tax_category"].hsn_sac
    item = MenuItem.objects.create(**clean, created_by_id=_actor(request))
    if variants:
        _sync_variants(request, item, variants, source=source)
    if modifier_groups:
        _sync_groups(item, modifier_groups)
    record_event(
        actions.MENU_ITEM_CREATED,
        request=request,
        target_type="menu_item",
        target_id=item.public_id,
        after=snapshot(item, ITEM_FIELDS),
        data={"source": source} if source else None,
    )
    bump_menu_revision()
    return item


@transaction.atomic
def update_item(
    request: HttpRequest | None,
    public_id: Any,
    version: int | None,
    data: dict[str, Any],
    *,
    variants: list[dict[str, Any]] | None = None,
    modifier_groups: list[ModifierGroup] | None = None,
    source: str = "",
) -> MenuItem:
    item = lock_versioned(MenuItem.objects.all(), public_id, version)
    return apply_item_update(
        request, item, data, variants=variants, modifier_groups=modifier_groups, source=source
    )


def apply_item_update(
    request: HttpRequest | None,
    item: MenuItem,
    data: dict[str, Any],
    *,
    variants: list[dict[str, Any]] | None,
    modifier_groups: list[ModifierGroup] | None,
    source: str = "",
) -> MenuItem:
    clean = _clean_item(data, item)
    before = snapshot(item, ITEM_FIELDS)
    for key, value in clean.items():
        setattr(item, key, value)
    bump_and_save(item)
    changed = diff(before, snapshot(item, ITEM_FIELDS))
    variants_changed = (
        _sync_variants(request, item, variants, source=source) if variants is not None else False
    )
    groups_changed = _sync_groups(item, modifier_groups) if modifier_groups is not None else False

    price_before = changed["before"].pop("base_price", None)
    price_after = changed["after"].pop("base_price", None)
    if price_after is not None:
        _record_price(request, item, price_before, price_after, what="base", source=source)
    if changed["after"] or groups_changed:
        extra: dict[str, Any] = {}
        if groups_changed:
            extra["modifier_groups"] = [g.name for g in modifier_groups or []]
        if source:
            extra["source"] = source
        record_event(
            actions.MENU_ITEM_UPDATED,
            request=request,
            target_type="menu_item",
            target_id=item.public_id,
            data=extra or None,
            **changed,
        )
    if changed["after"] or price_after is not None or variants_changed or groups_changed:
        bump_menu_revision()
    return item


def _sync_variants(
    request: HttpRequest | None, item: MenuItem, rows: list[dict[str, Any]], *, source: str = ""
) -> bool:
    """Make the item's active variants exactly ``rows``. Returns True if anything changed."""
    names = [r["name"].strip().lower() for r in rows]
    if len(set(names)) != len(names):
        raise field_error("variants", "Two variants have the same name.")
    for r in rows:
        if round_money(r["price"]) < 0:
            raise field_error("variants", "A price can't be negative.")
    existing = {v.public_id: v for v in item.variants.select_for_update()}
    by_name = {v.name.lower(): v for v in existing.values()}
    keep: set[int] = set()
    changed = False
    defaults = [i for i, r in enumerate(rows) if r.get("is_default")]
    default_index = defaults[0] if defaults else 0

    # Clear defaults first so the "one default" constraint holds at every step.
    if rows:
        item.variants.filter(is_default=True).update(is_default=False)
    for index, row in enumerate(rows):
        price = round_money(row["price"])
        variant = existing.get(row["public_id"]) if row.get("public_id") else None
        if row.get("public_id") and variant is None:
            raise field_error("variants", "A variant doesn't belong to this item.")
        variant = variant or by_name.get(row["name"].strip().lower())
        if variant is None:
            variant = MenuItemVariant.objects.create(
                item=item,
                name=row["name"].strip(),
                price=price,
                sort_order=index,
                created_by_id=_actor(request),
            )
            changed = True
        else:
            if Decimal(variant.price) != price:
                _record_price(
                    request,
                    item,
                    variant.price,
                    price,
                    what=f"variant {variant.name}",
                    source=source,
                )
                changed = True
            if variant.name != row["name"].strip() or not variant.is_active:
                changed = True
            variant.name = row["name"].strip()
            variant.price = price
            variant.is_active = True
            variant.sort_order = index
        variant.is_default = index == default_index
        variant.save()
        keep.add(variant.pk)
    gone = item.variants.filter(is_active=True).exclude(pk__in=keep)
    if gone.exists():
        changed = True
        gone.update(is_active=False, is_default=False)
    if rows:
        # Variants carry their own prices; an outlet override would be ignored (ADR 0011).
        # Clearing one is a price change, so it is audited like any other.
        for link in OutletMenuItem.objects.select_for_update().filter(
            item=item, price_override__isnull=False
        ):
            _record_price(
                request,
                item,
                link.price_override,
                None,
                what="outlet override",
                outlet_id=link.outlet_id,
                source=source or "variants added",
            )
            link.price_override = None  # type: ignore[assignment]  # nullable; stubs say no
            link.save(update_fields=["price_override", "updated_at"])
    return changed


def _sync_groups(item: MenuItem, groups: list[ModifierGroup]) -> bool:
    current = list(item.modifier_links.order_by("sort_order").values_list("group_id", flat=True))
    wanted = [g.pk for g in groups]
    if len(set(wanted)) != len(wanted):
        raise field_error("modifier_group_ids", "A modifier group is listed twice.")
    if current == wanted:
        return False
    item.modifier_links.all().delete()
    MenuItemModifierGroup.objects.bulk_create(
        [MenuItemModifierGroup(item=item, group=g, sort_order=i) for i, g in enumerate(groups)]
    )
    return True


# --- Per outlet: 86 and overrides ------------------------------------------------------


def _outlet_row(item: MenuItem, outlet: Outlet) -> OutletMenuItem:
    row, _ = OutletMenuItem.objects.select_for_update().get_or_create(outlet=outlet, item=item)
    return row


@transaction.atomic
def set_availability(
    request: HttpRequest | None, item: MenuItem, outlet: Outlet, is_available: bool
) -> OutletMenuItem:
    row = _outlet_row(item, outlet)
    if row.is_available != is_available:
        row.is_available = is_available
        row.updated_by_id = _actor(request)
        row.save()
        record_event(
            actions.MENU_AVAILABILITY_CHANGED,
            request=request,
            outlet_id=outlet.pk,
            target_type="menu_item",
            target_id=item.public_id,
            before={"is_available": not is_available},
            after={"is_available": is_available},
            data={"item": item.name, "short_code": item.short_code, "outlet": outlet.code},
        )
        bump_menu_revision()
    return row


@transaction.atomic
def update_outlet_item(
    request: HttpRequest | None, item: MenuItem, outlet: Outlet, data: dict[str, Any]
) -> OutletMenuItem:
    row = _outlet_row(item, outlet)
    if "price_override" in data and data["price_override"] is not None:
        if item.variants.filter(is_active=True).exists():
            raise field_error(
                "price_override",
                "This item has variants; their prices are used instead of an outlet price.",
            )
        if Decimal(data["price_override"]) < 0:
            raise field_error("price_override", "A price can't be negative.")
        data = {**data, "price_override": round_money(data["price_override"])}
    station = data.get("station")
    if station is not None and (station.outlet_id != outlet.pk or not station.is_active):
        raise field_error("station", "Choose an active station of this outlet.")
    changed = False
    if "price_override" in data and data["price_override"] != row.price_override:
        _record_price(
            request,
            item,
            row.price_override,
            data["price_override"],
            what="outlet override",
            outlet_id=outlet.pk,
        )
        row.price_override = data["price_override"]
        changed = True
    if "station" in data and (station.pk if station else None) != row.station_id:
        record_event(
            actions.MENU_OUTLET_ITEM_UPDATED,
            request=request,
            outlet_id=outlet.pk,
            target_type="menu_item",
            target_id=item.public_id,
            before={"station": row.station.name if row.station else None},
            after={"station": station.name if station else None},
            data={"item": item.name},
        )
        row.station = station
        changed = True
    if changed:
        row.updated_by_id = _actor(request)
        row.save()
        bump_menu_revision()
    return row


# --- Modifier groups -----------------------------------------------------------------


def _check_group_limits(min_select: int, max_select: int, option_count: int) -> None:
    errors: dict[str, list[str]] = {}
    if max_select < 1:
        errors["max_select"] = ["At least 1."]
    if min_select > max_select:
        errors["min_select"] = ["Can't be more than the maximum."]
    if min_select > option_count:
        errors["min_select"] = [f"The group has only {option_count} active option(s)."]
    if errors:
        raise field_errors(errors)


def _sync_options(
    request: HttpRequest | None, group: ModifierGroup, rows: list[dict[str, Any]]
) -> bool:
    names = [r["name"].strip().lower() for r in rows]
    if len(set(names)) != len(names):
        raise field_error("options", "Two options have the same name.")
    existing = {o.public_id: o for o in group.options.select_for_update()}
    by_name = {o.name.lower(): o for o in existing.values()}
    keep: set[int] = set()
    changed = False
    for index, row in enumerate(rows):
        delta = round_money(row.get("price_delta", "0"))
        option = existing.get(row["public_id"]) if row.get("public_id") else None
        if row.get("public_id") and option is None:
            raise field_error("options", "An option doesn't belong to this group.")
        option = option or by_name.get(row["name"].strip().lower())
        if option is None:
            option = ModifierOption(group=group, created_by_id=_actor(request))
            changed = True
        elif Decimal(option.price_delta) != delta:
            record_event(
                actions.MENU_PRICE_CHANGED,
                request=request,
                target_type="modifier_option",
                target_id=option.public_id,
                before={"price_delta": str(option.price_delta)},
                after={"price_delta": str(delta)},
                data={"group": group.name, "option": option.name},
            )
            changed = True
        elif option.name != row["name"].strip() or not option.is_active:
            changed = True
        option.name = row["name"].strip()
        option.price_delta = delta
        option.is_active = True
        option.sort_order = index
        option.save()
        keep.add(option.pk)
    gone = group.options.filter(is_active=True).exclude(pk__in=keep)
    if gone.exists():
        changed = True
        gone.update(is_active=False)
    return changed


@transaction.atomic
def create_modifier_group(
    request: HttpRequest | None, data: dict[str, Any], options: list[dict[str, Any]]
) -> ModifierGroup:
    name = data["name"].strip()
    if ModifierGroup.objects.filter(name__iexact=name).exists():
        raise field_error("name", "A modifier group with this name already exists.")
    _check_group_limits(data.get("min_select", 0), data.get("max_select", 1), len(options))
    group = ModifierGroup.objects.create(**{**data, "name": name}, created_by_id=_actor(request))
    _sync_options(request, group, options)
    record_event(
        actions.MENU_MODIFIER_GROUP_CREATED,
        request=request,
        target_type="modifier_group",
        target_id=group.public_id,
        after={**snapshot(group, GROUP_FIELDS), "options": [o["name"] for o in options]},
    )
    bump_menu_revision()
    return group


@transaction.atomic
def update_modifier_group(
    request: HttpRequest | None,
    public_id: Any,
    version: int | None,
    data: dict[str, Any],
    options: list[dict[str, Any]] | None,
) -> ModifierGroup:
    group = lock_versioned(ModifierGroup.objects.all(), public_id, version)
    if "name" in data:
        data = {**data, "name": data["name"].strip()}
        if ModifierGroup.objects.filter(name__iexact=data["name"]).exclude(pk=group.pk).exists():
            raise field_error("name", "A modifier group with this name already exists.")
    option_count = (
        len(options) if options is not None else group.options.filter(is_active=True).count()
    )
    _check_group_limits(
        data.get("min_select", group.min_select),
        data.get("max_select", group.max_select),
        option_count,
    )
    before = snapshot(group, GROUP_FIELDS)
    for key, value in data.items():
        setattr(group, key, value)
    bump_and_save(group)
    options_changed = _sync_options(request, group, options) if options is not None else False
    changed = diff(before, snapshot(group, GROUP_FIELDS))
    if changed["after"] or options_changed:
        record_event(
            actions.MENU_MODIFIER_GROUP_UPDATED,
            request=request,
            target_type="modifier_group",
            target_id=group.public_id,
            data={"options": [o["name"] for o in options]} if options_changed and options else None,
            **changed,
        )
        bump_menu_revision()
    return group


# --- Lookups used by views and the importer ---------------------------------------------


def active_tax_category(public_id: Any) -> TaxCategory:
    category = TaxCategory.objects.filter(public_id=public_id).first()
    if category is None:
        raise field_error("tax_category", "Unknown tax category.")
    return category


def outlet_station(outlet: Outlet, public_id: Any) -> KitchenStation:
    station = KitchenStation.objects.filter(public_id=public_id, outlet=outlet).first()
    if station is None:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "Some fields are invalid.",
            details={"field_errors": {"station": ["Unknown station for this outlet."]}},
        )
    return station
