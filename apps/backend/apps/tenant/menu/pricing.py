"""What one unit of a menu item costs at an outlet (build plan §8, PRD MENU-03..05).

    unit price = outlet price override ?? chosen variant's price ?? base price
                 + price_delta of each chosen modifier option

An item with active variants must be ordered as one of them; its outlet price override
is then not used (variants carry their own price; ADR 0011). Modifier choices must
respect each linked group's min/max. The result is never below zero.

The order service (Sprint 3) calls ``unit_price`` when an item is added to a cart and
stores the result on the order line, so later menu price changes never alter it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from decimal import Decimal

from apps.tenant.menu.models import (
    MenuItem,
    MenuItemVariant,
    ModifierOption,
    OutletMenuItem,
)
from common.money import ZERO, round_money, to_decimal
from common.validation import field_error


def unit_price(
    item: MenuItem,
    outlet_id: int,
    *,
    variant: MenuItemVariant | None = None,
    options: Iterable[ModifierOption] = (),
    overrides: Mapping[int, Decimal | None] | None = None,
) -> Decimal:
    """``overrides``: this outlet's price overrides by item id, when the caller has
    already read them (pricing a whole cart); otherwise they are looked up here."""
    variants = [v for v in item.variants.all() if v.is_active]
    if variants and variant is None:
        names = ", ".join(v.name for v in variants)
        raise field_error("variant", f"Choose one of: {names}.")
    if variant is not None and (variant.item_id != item.pk or not variant.is_active):
        raise field_error("variant", "This option doesn't belong to the item.")

    if variant is not None:
        price = Decimal(variant.price)
    else:
        if overrides is None:
            row = OutletMenuItem.objects.filter(outlet_id=outlet_id, item=item).first()
            override = row.price_override if row else None
        else:
            override = overrides.get(item.pk)
        price = Decimal(override if override is not None else item.base_price)

    chosen = list(options)
    _check_modifiers(item, chosen)
    price += sum((Decimal(o.price_delta) for o in chosen), ZERO)
    return round_money(max(price, ZERO))


def _check_modifiers(item: MenuItem, chosen: list[ModifierOption]) -> None:
    # .all() keeps a prefetch the caller made; .select_related() would query again.
    links = list(item.modifier_links.all())
    groups = {link.group_id: link.group for link in links if link.group.is_active}
    per_group = Counter(o.group_id for o in chosen)
    for option in chosen:
        if option.group_id not in groups or not option.is_active:
            raise field_error("modifiers", f"'{option.name}' can't be added to {item.name}.")
    if len({o.pk for o in chosen}) != len(chosen):
        raise field_error("modifiers", "The same option was chosen twice.")
    for group_id, group in groups.items():
        count = per_group.get(group_id, 0)
        if count < group.min_select:
            raise field_error("modifiers", f"{group.name}: choose at least {group.min_select}.")
        if count > group.max_select:
            raise field_error("modifiers", f"{group.name}: choose at most {group.max_select}.")


def check_quantity(item: MenuItem, quantity: Decimal | int | str) -> Decimal:
    """M12: fractions (0.5 kg) only for items that allow them; always above zero."""
    qty = to_decimal(quantity)
    if qty <= 0:
        raise field_error("quantity", "Quantity must be more than zero.")
    if not item.allow_fractional_qty and qty != qty.to_integral_value():
        raise field_error("quantity", f"{item.name} is sold in whole units.")
    return qty
