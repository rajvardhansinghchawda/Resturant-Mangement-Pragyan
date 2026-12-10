"""Menu (tenant schema). Build plan §8, PRD MENU-01..11.

One menu per business, shared by its outlets. Per outlet, an item can be switched off
("86" - sold out today), get its own price, or be sent to a particular kitchen station
(``OutletMenuItem``). With no OutletMenuItem row an item is available at its normal
price and goes to the outlet's default station.

Price of one unit on an order (``pricing.unit_price``):

    outlet price override  ??  chosen variant's price  ??  item base price
    + the price_delta of every chosen modifier option

An item with variants ("Half", "Full") must be ordered as one of them, and then its
outlet price override is not used (variants carry their own prices; see ADR 0011).

Nothing is hard-deleted: categories, items, variants, groups and options are
deactivated so old orders still show what was sold. Prices and 86 toggles are audited.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from common.money import MoneyField


class FoodType(models.TextChoices):
    VEG = "VEG", "Veg"
    NON_VEG = "NON_VEG", "Non-veg"
    EGG = "EGG", "Egg"


class _MasterData(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class MenuCategory(_MasterData):
    name = models.CharField(max_length=80)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["sort_order", "name", "id"]
        verbose_name_plural = "menu categories"
        constraints = [
            models.UniqueConstraint(Lower("name"), name="menu_category_unique_name"),
        ]

    def __str__(self) -> str:
        return self.name


class MenuItem(_MasterData):
    category = models.ForeignKey(MenuCategory, on_delete=models.PROTECT, related_name="items")
    name = models.CharField(max_length=120)
    # Typed at the POS to find an item fast ("PBM"). Unique ignoring case, for ever:
    # a deactivated item keeps its code so old reports stay unambiguous.
    short_code = models.CharField(max_length=12)
    description = models.CharField(max_length=500, blank=True)
    food_type = models.CharField(max_length=10, choices=FoodType.choices, default=FoodType.VEG)
    base_price = MoneyField()
    tax_category = models.ForeignKey(
        "restaurant.TaxCategory", on_delete=models.PROTECT, related_name="menu_items"
    )
    hsn_sac = models.CharField(max_length=8, blank=True)  # blank = the tax category's
    image_url = models.URLField(blank=True)
    allow_fractional_qty = models.BooleanField(default=False)  # e.g. sold by weight
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["sort_order", "name", "id"]
        constraints = [
            models.UniqueConstraint(Lower("short_code"), name="menu_item_unique_short_code"),
            models.CheckConstraint(condition=Q(base_price__gte=0), name="menu_item_price_gte_0"),
        ]
        indexes = [models.Index(fields=["category", "is_active"])]

    def __str__(self) -> str:
        return f"{self.name} ({self.short_code})"


class MenuItemVariant(_MasterData):
    item = models.ForeignKey(MenuItem, on_delete=models.PROTECT, related_name="variants")
    name = models.CharField(max_length=60)  # "Half", "Full", "500 ml"
    price = MoneyField()
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ["item_id", "sort_order", "id"]
        constraints = [
            models.UniqueConstraint("item", Lower("name"), name="menu_variant_unique_name"),
            models.UniqueConstraint(
                fields=["item"],
                condition=Q(is_default=True, is_active=True),
                name="menu_variant_one_default",
            ),
            models.CheckConstraint(condition=Q(price__gte=0), name="menu_variant_price_gte_0"),
        ]

    def __str__(self) -> str:
        return self.name


class ModifierGroup(_MasterData):
    """A choice made with an item: "Spice level" (pick exactly 1), "Add-ons" (0 to 3).
    ``min_select`` 0 means optional."""

    name = models.CharField(max_length=80)
    min_select = models.PositiveSmallIntegerField(default=0)
    max_select = models.PositiveSmallIntegerField(default=1)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["sort_order", "name", "id"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="menu_modgroup_unique_name"),
            models.CheckConstraint(
                condition=Q(max_select__gte=1) & Q(min_select__lte=models.F("max_select")),
                name="menu_modgroup_min_le_max",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class ModifierOption(_MasterData):
    group = models.ForeignKey(ModifierGroup, on_delete=models.PROTECT, related_name="options")
    name = models.CharField(max_length=80)
    # Added to the unit price; may be negative ("No cheese -20"). The final unit price
    # is never allowed below zero (pricing.unit_price).
    price_delta = MoneyField(default=Decimal("0.00"))

    class Meta:
        ordering = ["group_id", "sort_order", "id"]
        constraints = [
            models.UniqueConstraint("group", Lower("name"), name="menu_modoption_unique_name"),
        ]

    def __str__(self) -> str:
        return self.name


class MenuItemModifierGroup(models.Model):
    item = models.ForeignKey(MenuItem, on_delete=models.CASCADE, related_name="modifier_links")
    group = models.ForeignKey(ModifierGroup, on_delete=models.PROTECT, related_name="item_links")
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["item_id", "sort_order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["item", "group"], name="menu_item_group_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.item_id} -> {self.group_id}"


class OutletMenuItem(models.Model):
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    item = models.ForeignKey(MenuItem, on_delete=models.PROTECT, related_name="outlet_rows")
    is_available = models.BooleanField(default=True)  # False = "86", sold out here
    price_override = MoneyField(null=True, blank=True, default=None)
    station = models.ForeignKey(
        "outlets.KitchenStation",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )  # NULL = the outlet's default station
    updated_by_id = models.BigIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["outlet", "item"], name="menu_outlet_item_unique"),
            models.CheckConstraint(
                condition=Q(price_override__isnull=True) | Q(price_override__gte=0),
                name="menu_outlet_item_price_gte_0",
            ),
        ]

    def __str__(self) -> str:
        return f"item {self.item_id} at outlet {self.outlet_id}"


class MenuState(models.Model):
    """One row: a counter bumped on every menu change. The POS menu payload is cached
    under this number, so any change makes every outlet's cached copy stale at once."""

    singleton = models.BooleanField(default=True, unique=True, editable=False)
    revision = models.PositiveBigIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"menu revision {self.revision}"
