"""Set up the demo restaurant "Desi Rasoi" (build plan task 2.7, PRD §5).

    python manage.py provision_tenant --slug desirasoi --name "Desi Rasoi" ...   # first
    python manage.py seed_desi_rasoi                     # then this, as often as you like

What it does, in the ``desirasoi`` tenant (or ``--slug``):

- Business profile: brand "Desi Rasoi", Vijaynagar, Jabalpur (Madhya Pradesh, state 23).
  The legal name, GSTIN, FSSAI number and phone are SAMPLE values, listed in
  ``placeholder_fields``: the go-live checklist stays red until someone replaces them
  (open decision D2). The sample GSTIN has the right shape and state code but is not a
  real registration.
- The MAIN outlet is named "Vijaynagar"; invoices are numbered DRV/<FY>/00001 and
  credit notes DRVC/<FY>/00001 (FY written short: 2627).
- Floor: Ground floor (T1-T8, 4 seats) and Terrace (R1-R4, 2 seats).
- Kitchen stations: Kitchen (default), Tandoor, Beverages.
- Menu: the 9 items of PRD §5 in 6 categories, all on the "Restaurant service 5%" tax
  template, with "Spice level" and "Extras" modifier groups. Breads, kebabs and tikka go
  to the Tandoor; drinks to Beverages; the rest to the Kitchen.
- Inventory: 21 ingredients with purchase units (gulab jamun bought by the box of 40),
  a recipe for every item, "Extra butter" and "Extra cheese" modifier recipes, opening
  stock and reorder/critical levels at MAIN.

It never overwrites something a person has changed: profile values are filled only
when empty or still a placeholder, and existing items, tables and stations (matched by
short code / code / name) are left alone. Every change is audited with source "seed".
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django_tenants.utils import tenant_context

from apps.shared.tenancy.models import Client
from apps.tenant.menu import services as menu
from apps.tenant.menu.models import FoodType, MenuCategory, MenuItem, ModifierGroup
from apps.tenant.outlets import services as floor
from apps.tenant.outlets.models import Area, KitchenStation, Outlet, RestaurantTable
from apps.tenant.restaurant import services
from apps.tenant.restaurant.models import InvoiceSeries, RestaurantProfile, TaxCategory

PROFILE = {
    "brand_name": "Desi Rasoi",
    "brand_color": "#B5452C",
    "state_code": "23",
    "address": "Vijaynagar",
    "city": "Jabalpur",
    "pincode": "482002",
    "timezone": "Asia/Kolkata",
}
# Sample values: shape-valid, clearly not real. Listed in placeholder_fields.
PLACEHOLDERS = {
    "legal_name": "Desi Rasoi (sample legal name)",
    "gstin": "23AAAAA0000A1Z5",
    "fssai_no": "10000000000000",
    "phone": "+91 00000 00000",
}
CATEGORIES = ["Starters", "Main Course", "Breads", "South Indian", "Beverages", "Desserts"]
# name, short code, category, price, food type, station
ITEMS = [
    ("Paneer Tikka", "PT", "Starters", "260", FoodType.VEG, "Tandoor"),
    ("Hara Bhara Kebab", "HBK", "Starters", "190", FoodType.VEG, "Tandoor"),
    ("Paneer Butter Masala", "PBM", "Main Course", "280", FoodType.VEG, None),
    ("Veg Biryani", "VB", "Main Course", "220", FoodType.VEG, None),
    ("Butter Naan", "BN", "Breads", "45", FoodType.VEG, "Tandoor"),
    ("Masala Dosa", "MD", "South Indian", "150", FoodType.VEG, None),
    ("Cold Coffee", "CC", "Beverages", "120", FoodType.VEG, "Beverages"),
    ("Fresh Lime Soda", "FLS", "Beverages", "80", FoodType.VEG, "Beverages"),
    ("Gulab Jamun", "GJ", "Desserts", "90", FoodType.VEG, None),
]
MODIFIER_GROUPS: list[tuple[str, int, int, list[tuple[str, str]], list[str]]] = [
    (
        "Spice level",
        0,
        1,
        [("Mild", "0"), ("Medium", "0"), ("Spicy", "0")],
        ["PBM", "VB", "PT", "HBK"],
    ),
    ("Extras", 0, 2, [("Extra butter", "20"), ("Extra cheese", "30")], ["PBM", "BN"]),
]
AREAS = [("Ground floor", "T", 8, 4), ("Terrace", "R", 4, 2)]
STATIONS = ["Tandoor", "Beverages"]
TAX_TEMPLATE = "Restaurant service 5%"

# Inventory (Sprint 5). name: category, base unit, purchase unit, (pack unit, base units
# per pack) or None, opening stock in the purchase unit, rate per purchase unit (ex GST),
# reorder and critical levels in base units.
INGREDIENTS: dict[str, tuple[str, str, str, tuple[str, str] | None, str, str, str, str]] = {
    "Paneer": ("Dairy", "g", "kg", None, "25", "380", "3000", "1000"),
    "Butter": ("Dairy", "g", "kg", None, "5", "520", "2000", "500"),
    "Fresh cream": ("Dairy", "ml", "l", None, "4", "220", "1000", "300"),
    "Milk": ("Dairy", "ml", "l", None, "20", "60", "5000", "2000"),
    "Curd": ("Dairy", "g", "kg", None, "5", "80", "2000", "500"),
    "Cheese": ("Dairy", "g", "kg", None, "2", "480", "500", "200"),
    "Basmati rice": ("Grains", "g", "kg", None, "25", "110", "5000", "2000"),
    "Maida": ("Grains", "g", "kg", None, "20", "40", "5000", "2000"),
    "Dosa batter": ("Prepared", "g", "kg", None, "10", "60", "3000", "1000"),
    "Onion": ("Vegetables", "g", "kg", None, "20", "35", "5000", "2000"),
    "Tomato": ("Vegetables", "g", "kg", None, "20", "40", "5000", "2000"),
    "Potato": ("Vegetables", "g", "kg", None, "15", "30", "4000", "1500"),
    "Mixed vegetables": ("Vegetables", "g", "kg", None, "10", "60", "3000", "1000"),
    "Spinach": ("Vegetables", "g", "kg", None, "3", "40", "1000", "300"),
    "Lime": ("Vegetables", "pc", "dozen", None, "5", "60", "24", "12"),
    "Spice mix": ("Spices", "g", "kg", None, "3", "600", "500", "200"),
    "Coffee powder": ("Beverages", "g", "kg", None, "1", "900", "300", "100"),
    "Soda": ("Beverages", "ml", "l", None, "24", "40", "5000", "2000"),
    "Sugar": ("Grocery", "g", "kg", None, "10", "45", "2000", "500"),
    "Cooking oil": ("Grocery", "ml", "l", None, "15", "150", "5000", "2000"),
    "Gulab jamun": ("Desserts", "pc", "box", ("box", "40"), "4", "400", "40", "20"),
}
# short code: yield, [(ingredient, quantity, unit, wastage %)]
RECIPES: dict[str, tuple[str, list[tuple[str, str, str, str]]]] = {
    "PT": (
        "1",
        [
            ("Paneer", "150", "g", "10"),
            ("Curd", "30", "g", "0"),
            ("Spice mix", "10", "g", "0"),
            ("Onion", "40", "g", "0"),
        ],
    ),
    "HBK": (
        "1",
        [
            ("Spinach", "80", "g", "0"),
            ("Potato", "60", "g", "0"),
            ("Spice mix", "5", "g", "0"),
            ("Cooking oil", "30", "ml", "0"),
        ],
    ),
    "PBM": (
        "1",
        [
            ("Paneer", "180", "g", "5"),
            ("Butter", "30", "g", "0"),
            ("Fresh cream", "40", "ml", "0"),
            ("Tomato", "150", "g", "0"),
            ("Spice mix", "8", "g", "0"),
        ],
    ),
    "VB": (
        "1",
        [
            ("Basmati rice", "150", "g", "0"),
            ("Mixed vegetables", "120", "g", "0"),
            ("Cooking oil", "20", "ml", "0"),
            ("Spice mix", "10", "g", "0"),
            ("Onion", "50", "g", "0"),
        ],
    ),
    # A batch of dough makes 12 naan.
    "BN": (
        "12",
        [("Maida", "1", "kg", "0"), ("Curd", "100", "g", "0"), ("Butter", "120", "g", "0")],
    ),
    "MD": (
        "1",
        [
            ("Dosa batter", "180", "g", "0"),
            ("Potato", "120", "g", "0"),
            ("Cooking oil", "15", "ml", "0"),
            ("Onion", "30", "g", "0"),
        ],
    ),
    "CC": (
        "1",
        [("Milk", "250", "ml", "0"), ("Coffee powder", "8", "g", "0"), ("Sugar", "25", "g", "0")],
    ),
    "FLS": ("1", [("Lime", "1", "pc", "0"), ("Soda", "250", "ml", "0"), ("Sugar", "20", "g", "0")]),
    "GJ": ("1", [("Gulab jamun", "2", "pc", "0")]),
}
MODIFIER_RECIPES = {"Extra butter": ("Butter", "15", "g"), "Extra cheese": ("Cheese", "25", "g")}


class Command(BaseCommand):
    help = "Set up the Desi Rasoi demo restaurant (profile, floor, stations, menu). Idempotent."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--slug", default="desirasoi")

    def handle(self, *args: Any, **options: Any) -> None:
        client = Client.objects.filter(slug=options["slug"]).first()
        if client is None or client.status != Client.Status.ACTIVE:
            raise CommandError(
                f"No active tenant '{options['slug']}'. Run provision_tenant first "
                "(see docs/DEVELOPMENT.md)."
            )
        with tenant_context(client), transaction.atomic():
            self.notes: list[str] = []
            self._profile()
            outlet = self._outlet()
            stations = self._floor(outlet)
            self._menu(outlet, stations)
            self._inventory(outlet)
            checks = services.go_live_checklist()
        connection.set_schema_to_public()  # type: ignore[attr-defined]
        for note in self.notes:
            self.stdout.write(f"  {note}")
        pending = [c.label for c in checks if c.required and not c.ok]
        self.stdout.write(self.style.SUCCESS(f"Desi Rasoi is set up in '{client.schema_name}'."))
        if pending:
            self.stdout.write("Go-live is blocked until these are done (expected for a demo):")
            for label in pending:
                self.stdout.write(f"  - {label}")

    # --- Steps ---------------------------------------------------------------------

    def _profile(self) -> None:
        profile = services.get_profile()
        changes: dict[str, Any] = {}
        for field, value in {**PROFILE, **PLACEHOLDERS}.items():
            replaceable = not getattr(profile, field) or field in profile.placeholder_fields
            if replaceable and getattr(profile, field) != value:
                changes[field] = value
        if changes:
            profile = services.update_profile(None, profile.version, changes)
            self.notes.append(f"profile: set {', '.join(sorted(changes))}")
        # update_profile drops changed fields from the list; mark the samples again.
        marks = [f for f, v in PLACEHOLDERS.items() if getattr(profile, f) == v]
        if sorted(profile.placeholder_fields) != sorted(marks):
            RestaurantProfile.objects.filter(pk=profile.pk).update(placeholder_fields=marks)

    def _outlet(self) -> Outlet:
        outlet = Outlet.objects.get(code="MAIN")
        updates = {
            k: v
            for k, v in {
                "name": "Vijaynagar",
                "address": "Vijaynagar",
                "city": "Jabalpur",
                "state_code": "23",
                "pincode": "482002",
            }.items()
            if not getattr(outlet, k) or (k == "name" and outlet.name == "Main outlet")
        }
        if updates:
            outlet, _ = floor.update_outlet(None, outlet.public_id, outlet.version, updates)
            self.notes.append(f"outlet MAIN: set {', '.join(sorted(updates))}")
        services.ensure_outlet_setup(outlet)
        for kind, prefix in [
            (InvoiceSeries.Kind.INVOICE, "DRV"),
            (InvoiceSeries.Kind.CREDIT_NOTE, "DRVC"),
        ]:
            for series in InvoiceSeries.objects.filter(outlet=outlet, kind=kind):
                if series.prefix != prefix and not series.has_issued:
                    services.update_series_prefix(None, series.public_id, series.version, prefix)
                    self.notes.append(f"invoice series {series.fy} {kind}: prefix {prefix}")
        return outlet

    def _floor(self, outlet: Outlet) -> dict[str, KitchenStation]:
        for index, (name, letter, count, seats) in enumerate(AREAS):
            area = Area.objects.filter(outlet=outlet, name=name, is_active=True).first()
            if area is None:
                area = floor.create_area(None, outlet, {"name": name, "sort_order": index})
                self.notes.append(f"area: {name}")
            for n in range(1, count + 1):
                code = f"{letter}{n}"
                if not RestaurantTable.objects.filter(
                    outlet=outlet, code__iexact=code, is_active=True
                ).exists():
                    floor.create_table(
                        None,
                        outlet,
                        {"code": code, "area": area, "seats": seats, "sort_order": index * 100 + n},
                    )
        for index, name in enumerate(STATIONS, start=1):
            if not KitchenStation.objects.filter(
                outlet=outlet, name__iexact=name, is_active=True
            ).exists():
                floor.create_station(None, outlet, {"name": name, "sort_order": index})
                self.notes.append(f"station: {name}")
        return {s.name: s for s in KitchenStation.objects.filter(outlet=outlet, is_active=True)}

    def _menu(self, outlet: Outlet, stations: dict[str, KitchenStation]) -> None:
        tax = TaxCategory.objects.get(name=TAX_TEMPLATE)
        categories: dict[str, MenuCategory] = {}
        for index, name in enumerate(CATEGORIES):
            category = MenuCategory.objects.filter(name__iexact=name).first()
            if category is None:
                category = menu.create_category(None, {"name": name, "sort_order": index})
                self.notes.append(f"category: {name}")
            categories[name] = category

        created = 0
        for index, (name, code, category_name, price, food, station) in enumerate(ITEMS):
            item = MenuItem.objects.filter(short_code__iexact=code).first()
            if item is None:
                item = menu.create_item(
                    None,
                    {
                        "category": categories[category_name],
                        "name": name,
                        "short_code": code,
                        "base_price": Decimal(price),
                        "food_type": food,
                        "tax_category": tax,
                        "sort_order": index,
                    },
                    source="seed",
                )
                created += 1
                if station:
                    menu.update_outlet_item(None, item, outlet, {"station": stations[station]})
        if created:
            self.notes.append(f"menu: {created} item(s)")

        for name, low, high, options, codes in MODIFIER_GROUPS:
            group = ModifierGroup.objects.filter(name__iexact=name).first()
            if group is None:
                group = menu.create_modifier_group(
                    None,
                    {"name": name, "min_select": low, "max_select": high},
                    [{"name": o, "price_delta": Decimal(d)} for o, d in options],
                )
                self.notes.append(f"modifier group: {name}")
                for code in codes:
                    item = MenuItem.objects.get(short_code__iexact=code)
                    groups = [link.group for link in item.modifier_links.select_related("group")]
                    menu.update_item(
                        None, item.public_id, item.version, {}, modifier_groups=[*groups, group]
                    )

    def _inventory(self, outlet: Outlet) -> None:
        """Ingredients, recipes and opening stock at MAIN (Sprint 5). Each part is added
        only when missing: an ingredient by name, a recipe when the item has none, opening
        stock when the ingredient has never moved here, levels when none are set."""
        from apps.tenant.inventory import services as stock
        from apps.tenant.inventory.models import (
            Ingredient,
            ModifierRecipe,
            OutletIngredientSetting,
            Recipe,
            StockMovement,
            UnitOfMeasure,
        )
        from apps.tenant.menu.models import ModifierOption

        units = {u.code: u for u in UnitOfMeasure.objects.all()}
        made: dict[str, Ingredient] = {}
        opening: list[stock.StockLineInput] = []
        added = 0
        for name, (category, base, buy, pack, qty, rate, reorder, critical) in INGREDIENTS.items():
            ingredient = Ingredient.objects.filter(name__iexact=name).first()
            if ingredient is None:
                ingredient = stock.create_ingredient(
                    None,
                    {
                        "name": name,
                        "category": category,
                        "base_uom": units[base],
                        "purchase_uom": units[buy],
                        "conversions": (
                            [{"uom": units[pack[0]], "factor": Decimal(pack[1])}] if pack else []
                        ),
                    },
                )
                added += 1
            made[name] = ingredient
            if not ingredient.is_active:
                continue
            if not StockMovement.objects.filter(outlet=outlet, ingredient=ingredient).exists():
                opening.append(
                    stock.StockLineInput(ingredient, Decimal(qty), units[buy], Decimal(rate))
                )
            if not OutletIngredientSetting.objects.filter(
                outlet=outlet, ingredient=ingredient
            ).exists():
                stock.set_levels(None, outlet, ingredient, Decimal(reorder), Decimal(critical))
        if added:
            self.notes.append(f"inventory: {added} ingredient(s)")
        if opening:
            stock.post_opening_stock(None, outlet, opening, note="Demo opening stock")
            self.notes.append(f"inventory: opening stock for {len(opening)} ingredient(s)")

        recipes = 0
        for code, (yield_qty, lines) in RECIPES.items():
            item = MenuItem.objects.filter(short_code__iexact=code).first()
            if item is None or Recipe.objects.filter(menu_item=item, is_active=True).exists():
                continue
            if any(not made[i].is_active for i, *_ in lines):
                continue
            stock.create_recipe(
                None,
                {
                    "menu_item": item,
                    "yield_qty": Decimal(yield_qty),
                    "lines": [
                        {
                            "ingredient": made[i],
                            "quantity": Decimal(q),
                            "uom": units[u],
                            "wastage_pct": Decimal(w),
                        }
                        for i, q, u, w in lines
                    ],
                },
            )
            recipes += 1
        if recipes:
            self.notes.append(f"inventory: {recipes} recipe(s)")

        for option_name, (i, q, u) in MODIFIER_RECIPES.items():
            option = ModifierOption.objects.filter(name__iexact=option_name).first()
            if option is None or not made[i].is_active:
                continue
            if not ModifierRecipe.objects.filter(modifier_option=option).exists():
                stock.set_modifier_recipe(
                    None, option, [{"ingredient": made[i], "quantity": Decimal(q), "uom": units[u]}]
                )
                self.notes.append(f"inventory: modifier recipe for {option_name}")
