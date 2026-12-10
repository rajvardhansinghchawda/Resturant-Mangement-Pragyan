"""Menu (build plan Sprint 2 tasks 2.5-2.7, §8 edge cases M1-M13)."""

import gzip
import io
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command

from apps.tenant.audit.models import TenantAuditEvent
from apps.tenant.menu import pricing
from apps.tenant.menu.models import (
    MenuCategory,
    MenuItem,
    MenuItemModifierGroup,
    MenuItemVariant,
    ModifierGroup,
    ModifierOption,
    OutletMenuItem,
)
from apps.tenant.outlets.models import Outlet
from apps.tenant.restaurant.models import TaxCategory
from common.errors import ApiError
from tests.conftest import in_tenant

pytestmark = pytest.mark.django_db


def _events(env, action):
    return in_tenant(env, lambda: list(TenantAuditEvent.objects.filter(action=action)))


def _refs(env):
    def get():
        category = MenuCategory.objects.get_or_create(name="Main Course")[0]
        tax = TaxCategory.objects.get(name="Restaurant service 5%")
        return category, tax

    return in_tenant(env, get)


def _create(client, env, **fields):
    category, tax = _refs(env)
    body = {
        "category": str(category.public_id),
        "tax_category": str(tax.public_id),
        "name": "Paneer Butter Masala",
        "short_code": "PBM",
        "base_price": "280.00",
        **fields,
    }
    return client.post("/api/v1/menu/items/", body, format="json")


# --- Items --------------------------------------------------------------------------------


def test_create_item_and_read_it_back(env_a):
    owner = env_a.login("OWNER")
    response = _create(owner, env_a, short_code="pbm")
    assert response.status_code == 201, response.content
    item = response.json()
    assert item["short_code"] == "PBM"
    assert item["base_price"] == "280.00"  # money is a string
    assert item["hsn_sac"] == "996331"  # from the tax category
    assert {o["outlet_name"] for o in item["outlets"]} == {"Main outlet", "City Centre"}
    assert all(o["is_available"] for o in item["outlets"])
    assert _events(env_a, "menu.item_created")


def test_short_codes_are_unique_ignoring_case_but_names_may_repeat(env_a):
    """M7"""
    owner = env_a.login("OWNER")
    assert _create(owner, env_a).status_code == 201
    dup = _create(owner, env_a, short_code="pbm", name="Something else")
    assert dup.status_code == 400
    assert "short_code" in dup.json()["error"]["details"]["field_errors"]
    same_name = _create(owner, env_a, short_code="PBM2")
    assert same_name.status_code == 201


def test_zero_price_is_allowed_negative_is_not(env_a):
    """M6"""
    owner = env_a.login("OWNER")
    assert _create(owner, env_a, short_code="WTR", name="Water", base_price="0").status_code == 201
    assert _create(owner, env_a, short_code="NEG", base_price="-1").status_code == 400


def test_tax_category_is_required(env_a):
    """M11"""
    owner = env_a.login("OWNER")
    category, _ = _refs(env_a)
    response = owner.post(
        "/api/v1/menu/items/",
        {"category": str(category.public_id), "name": "X", "short_code": "X", "base_price": "10"},
        format="json",
    )
    assert response.status_code == 400
    assert "tax_category" in response.json()["error"]["details"]["field_errors"]


def test_price_change_is_audited_and_needs_the_current_version(env_a):
    owner = env_a.login("OWNER")
    item = _create(owner, env_a).json()
    url = f"/api/v1/menu/items/{item['public_id']}/"
    changed = owner.patch(url, {"version": item["version"], "base_price": "300"}, format="json")
    assert changed.status_code == 200
    [event] = _events(env_a, "menu.price_changed")
    assert event.data["before"] == {"price": "280.00"}
    assert event.data["after"] == {"price": "300.00"}
    assert event.data["short_code"] == "PBM"
    stale = owner.patch(url, {"version": item["version"], "base_price": "310"}, format="json")
    assert stale.status_code == 409  # someone saved in between


def test_cashier_can_read_but_not_edit_the_menu(env_a):
    owner = env_a.login("OWNER")
    item = _create(owner, env_a).json()
    cashier = env_a.login("CASHIER")
    assert cashier.get("/api/v1/menu/items/").json()["count"] == 1
    response = cashier.patch(
        f"/api/v1/menu/items/{item['public_id']}/",
        {"version": item["version"], "base_price": "1"},
        format="json",
    )
    assert response.status_code == 403


def test_item_search_and_filters(env_a):
    owner = env_a.login("OWNER")
    _create(owner, env_a)
    _create(owner, env_a, short_code="BN", name="Butter Naan", base_price="45")
    _create(owner, env_a, short_code="OLD", name="Old dish", is_active=False)
    assert owner.get("/api/v1/menu/items/?search=butter").json()["count"] == 2
    assert owner.get("/api/v1/menu/items/?search=bn").json()["count"] == 1
    assert owner.get("/api/v1/menu/items/").json()["count"] == 2  # active by default
    assert owner.get("/api/v1/menu/items/?status=inactive").json()["count"] == 1
    assert owner.get("/api/v1/menu/items/?status=all").json()["count"] == 3


def test_other_tenants_item_is_not_found(env_a, env_b):
    item = _create(env_a.login("OWNER"), env_a).json()
    response = env_b.login("OWNER").get(f"/api/v1/menu/items/{item['public_id']}/")
    assert response.status_code == 404


# --- 86 and per-outlet settings ----------------------------------------------------------


def test_86_is_per_outlet_and_audited(env_a):
    owner = env_a.login("OWNER")
    item = _create(owner, env_a).json()
    kitchen = env_a.login("KITCHEN")  # works in MAIN
    main, city = env_a.outlets["MAIN"].public_id, env_a.outlets["CITY"].public_id
    url = f"/api/v1/menu/items/{item['public_id']}/availability"
    response = kitchen.patch(url, {"outlet": str(main), "is_available": False}, format="json")
    assert response.status_code == 200
    by_outlet = {o["outlet"]: o["is_available"] for o in response.json()["outlets"]}
    assert by_outlet == {str(main): False}  # kitchen sees only its own outlet
    elsewhere = kitchen.patch(url, {"outlet": str(city), "is_available": False}, format="json")
    assert elsewhere.status_code == 403
    [event] = _events(env_a, "menu.availability_changed")
    assert event.data["after"] == {"is_available": False}
    assert event.outlet_id == env_a.outlets["MAIN"].pk


def test_outlet_price_override_and_station(env_a):
    owner = env_a.login("OWNER")
    item = _create(owner, env_a).json()
    main = env_a.outlets["MAIN"]
    station = owner.post(
        "/api/v1/stations/", {"outlet": str(main.public_id), "name": "Tandoor"}, format="json"
    ).json()
    response = owner.patch(
        f"/api/v1/menu/items/{item['public_id']}/outlets/{main.public_id}/",
        {"price_override": "260.00", "station": station["public_id"]},
        format="json",
    )
    assert response.status_code == 200, response.content
    row = next(o for o in response.json()["outlets"] if o["outlet"] == str(main.public_id))
    assert row["price_override"] == "260.00" and row["station"] == station["public_id"]
    [event] = _events(env_a, "menu.price_changed")
    assert event.data["price"] == "outlet override"

    def price():
        return pricing.unit_price(MenuItem.objects.get(short_code="PBM"), main.pk)

    assert in_tenant(env_a, price) == Decimal("260.00")


def test_station_must_belong_to_the_outlet(env_a):
    owner = env_a.login("OWNER")
    item = _create(owner, env_a).json()
    city_station = owner.post(
        "/api/v1/stations/",
        {"outlet": str(env_a.outlets["CITY"].public_id), "name": "Bar"},
        format="json",
    ).json()
    response = owner.patch(
        f"/api/v1/menu/items/{item['public_id']}/outlets/{env_a.outlets['MAIN'].public_id}/",
        {"station": city_station["public_id"]},
        format="json",
    )
    assert response.status_code == 400


# --- Variants, modifiers and the price rule ------------------------------------------------


def test_variants_are_synced_and_have_one_default(env_a):
    owner = env_a.login("OWNER")
    item = _create(
        owner,
        env_a,
        short_code="VB",
        name="Veg Biryani",
        variants=[{"name": "Half", "price": "150"}, {"name": "Full", "price": "220"}],
    ).json()
    assert [(v["name"], v["is_default"]) for v in item["variants"]] == [
        ("Half", True),
        ("Full", False),
    ]
    half = item["variants"][0]
    updated = owner.patch(
        f"/api/v1/menu/items/{item['public_id']}/",
        {
            "version": item["version"],
            "variants": [
                {"public_id": half["public_id"], "name": "Half", "price": "160", "is_default": True}
            ],
        },
        format="json",
    ).json()
    assert [v["name"] for v in updated["variants"]] == ["Half"]  # Full deactivated
    assert (
        in_tenant(env_a, lambda: MenuItemVariant.objects.filter(item__short_code="VB").count()) == 2
    )
    [event] = _events(env_a, "menu.price_changed")
    assert event.data["price"] == "variant Half"


def test_outlet_override_is_refused_for_items_with_variants(env_a):
    owner = env_a.login("OWNER")
    item = _create(
        owner, env_a, short_code="VB", variants=[{"name": "Half", "price": "150"}]
    ).json()
    response = owner.patch(
        f"/api/v1/menu/items/{item['public_id']}/outlets/{env_a.outlets['MAIN'].public_id}/",
        {"price_override": "100"},
        format="json",
    )
    assert response.status_code == 400


def test_adding_variants_clears_outlet_overrides_with_an_audit_event(env_a):
    owner = env_a.login("OWNER")
    item = _create(owner, env_a).json()
    main = env_a.outlets["MAIN"]
    owner.patch(
        f"/api/v1/menu/items/{item['public_id']}/outlets/{main.public_id}/",
        {"price_override": "260.00"},
        format="json",
    )
    version = owner.get(f"/api/v1/menu/items/{item['public_id']}/").json()["version"]
    response = owner.patch(
        f"/api/v1/menu/items/{item['public_id']}/",
        {"version": version, "variants": [{"name": "Half", "price": "150"}]},
        format="json",
    )
    assert response.status_code == 200, response.content
    row = next(o for o in response.json()["outlets"] if o["outlet"] == str(main.public_id))
    assert row["price_override"] is None
    cleared = [
        e for e in _events(env_a, "menu.price_changed") if e.data["price"] == "outlet override"
    ]
    assert [(e.data["before"], e.data["after"]) for e in cleared][-1] == (
        {"price": "260.00"},
        {"price": None},
    )
    assert cleared[-1].outlet_id == main.pk


def test_unit_price_rules(in_a):
    main = Outlet.objects.get(code="MAIN")
    tax = TaxCategory.objects.get(name="Restaurant service 5%")
    category = MenuCategory.objects.create(name="Mains")
    item = MenuItem.objects.create(
        category=category,
        name="Biryani",
        short_code="VB",
        base_price=Decimal("220"),
        tax_category=tax,
    )
    spice = ModifierGroup.objects.create(name="Spice", min_select=1, max_select=1)
    mild = ModifierOption.objects.create(group=spice, name="Mild")
    hot = ModifierOption.objects.create(group=spice, name="Hot")
    extras = ModifierGroup.objects.create(name="Extras", min_select=0, max_select=2)
    raita = ModifierOption.objects.create(group=extras, name="Raita", price_delta=Decimal("30"))
    stranger = ModifierOption.objects.create(
        group=ModifierGroup.objects.create(name="Other"), name="X"
    )
    MenuItemModifierGroup.objects.create(item=item, group=spice)
    MenuItemModifierGroup.objects.create(item=item, group=extras)

    assert pricing.unit_price(item, main.pk, options=[mild, raita]) == Decimal("250.00")
    with pytest.raises(ApiError, match="Some fields"):
        pricing.unit_price(item, main.pk, options=[])  # Spice needs one
    with pytest.raises(ApiError):
        pricing.unit_price(item, main.pk, options=[mild, hot])  # at most one
    with pytest.raises(ApiError):
        pricing.unit_price(item, main.pk, options=[mild, stranger])  # not linked

    half = MenuItemVariant.objects.create(
        item=item, name="Half", price=Decimal("150"), is_default=True
    )
    with pytest.raises(ApiError):
        pricing.unit_price(item, main.pk, options=[mild])  # must pick a variant now
    OutletMenuItem.objects.create(outlet=main, item=item, price_override=Decimal("999"))
    # the variant price wins over an outlet override
    assert pricing.unit_price(item, main.pk, variant=half, options=[mild]) == Decimal("150.00")


def test_fractional_quantity_only_where_allowed(in_a):
    """M12"""
    tax = TaxCategory.objects.get(name="Restaurant service 5%")
    category = MenuCategory.objects.create(name="Sweets")
    piece = MenuItem.objects.create(
        category=category, name="Jamun", short_code="GJ", tax_category=tax
    )
    by_kg = MenuItem.objects.create(
        category=category,
        name="Barfi",
        short_code="BRF",
        tax_category=tax,
        allow_fractional_qty=True,
    )
    assert pricing.check_quantity(by_kg, "0.5") == Decimal("0.5")
    assert pricing.check_quantity(piece, 2) == 2
    with pytest.raises(ApiError):
        pricing.check_quantity(piece, "1.5")
    with pytest.raises(ApiError):
        pricing.check_quantity(by_kg, "0")


def test_modifier_group_limits(env_a):
    owner = env_a.login("OWNER")
    bad = owner.post(
        "/api/v1/menu/modifier-groups/",
        {"name": "Spice", "min_select": 2, "max_select": 1, "options": [{"name": "Mild"}]},
        format="json",
    )
    assert bad.status_code == 400
    too_few_options = owner.post(
        "/api/v1/menu/modifier-groups/",
        {"name": "Spice", "min_select": 2, "max_select": 2, "options": [{"name": "Mild"}]},
        format="json",
    )
    assert too_few_options.status_code == 400
    ok = owner.post(
        "/api/v1/menu/modifier-groups/",
        {
            "name": "Extras",
            "max_select": 2,
            "options": [
                {"name": "Butter", "price_delta": "20"},
                {"name": "Cheese", "price_delta": "30"},
            ],
        },
        format="json",
    )
    assert ok.status_code == 201
    assert [o["price_delta"] for o in ok.json()["options"]] == ["20.00", "30.00"]


# --- Categories --------------------------------------------------------------------------


def test_deactivating_a_category_warns_and_hides_its_items(env_a):
    """M10"""
    owner = env_a.login("OWNER")
    _create(owner, env_a)
    category = owner.get("/api/v1/menu/categories/").json()["results"][0]
    assert category["item_count"] == 1
    response = owner.patch(
        f"/api/v1/menu/categories/{category['public_id']}/",
        {"version": category["version"], "is_active": False},
        format="json",
    )
    assert "1 active item(s)" in response.json()["warnings"][0]
    menu = owner.get(f"/api/v1/menu/pos-menu/?outlet={env_a.outlets['MAIN'].public_id}").json()
    assert menu["categories"] == []


# --- POS menu ---------------------------------------------------------------------------


def test_pos_menu_payload_etag_and_freshness(env_a):
    owner = env_a.login("OWNER")
    item = _create(owner, env_a).json()
    main = env_a.outlets["MAIN"].public_id
    url = f"/api/v1/menu/pos-menu/?outlet={main}"
    first = owner.get(url)
    assert first.status_code == 200
    body = first.json()
    [category] = body["categories"]
    [row] = category["items"]
    assert row["price"] == "280.00" and row["is_available"] is True
    default_station = next(s for s in body["stations"] if s["is_default"])
    assert row["station"] == default_station["id"]
    assert {t["name"] for t in body["tax_categories"]} >= {"Restaurant service 5%"}

    etag = first["ETag"]
    assert owner.get(url, HTTP_IF_NONE_MATCH=etag).status_code == 304

    owner.patch(
        f"/api/v1/menu/items/{item['public_id']}/availability",
        {"outlet": str(main), "is_available": False},
        format="json",
    )
    after = owner.get(url, HTTP_IF_NONE_MATCH=etag)
    assert after.status_code == 200  # the 86 changed the menu
    assert after.json()["categories"][0]["items"][0]["is_available"] is False


def test_pos_menu_needs_an_outlet_you_work_in(env_a):
    waiter = env_a.login("WAITER")
    assert waiter.get("/api/v1/menu/pos-menu/").status_code == 400
    city = waiter.get(f"/api/v1/menu/pos-menu/?outlet={env_a.outlets['CITY'].public_id}")
    assert city.status_code == 403


def test_pos_menu_for_500_items_is_small(env_a):
    """M13: under 300 KB gzipped."""

    def bulk():
        tax = TaxCategory.objects.get(name="Restaurant service 5%")
        categories = [MenuCategory.objects.create(name=f"Category {n}") for n in range(20)]
        MenuItem.objects.bulk_create(
            [
                MenuItem(
                    category=categories[n % 20],
                    name=f"Item number {n} with a fairly long descriptive name",
                    short_code=f"I{n}",
                    base_price=Decimal(100 + n),
                    tax_category=tax,
                )
                for n in range(500)
            ]
        )

    in_tenant(env_a, bulk)
    owner = env_a.login("OWNER")
    response = owner.get(f"/api/v1/menu/pos-menu/?outlet={env_a.outlets['MAIN'].public_id}")
    assert sum(len(c["items"]) for c in response.json()["categories"]) == 500
    assert len(gzip.compress(response.content)) < 300 * 1024


# --- CSV import ---------------------------------------------------------------------------

HEADER = "category,name,short_code,base_price,tax_category,food_type,variants\n"


def _upload(client, text, *, dry_run=False, bom=False, encoding="utf-8"):
    raw = ("﻿" if bom else "") + text
    file = SimpleUploadedFile("menu.csv", raw.encode(encoding), content_type="text/csv")
    return client.post(
        "/api/v1/menu/import", {"file": file, "dry_run": str(dry_run).lower()}, format="multipart"
    )


def test_csv_import_creates_items_and_categories_with_hindi_and_bom(env_a):
    """M9"""
    owner = env_a.login("OWNER")
    text = HEADER + (
        "Starters,पनीर टिक्का,PT,260,Restaurant service 5%,veg,\n"
        "Main Course,Veg Biryani,VB,220,restaurant service 5%,veg,Half:150; Full:220\n"
    )
    response = _upload(owner, text, bom=True)
    assert response.status_code == 200, response.content
    assert response.json() | {"warnings": []} == {
        "dry_run": False,
        "rows": 2,
        "created": 2,
        "updated": 0,
        "unchanged": 0,
        "categories_created": ["Starters", "Main Course"],
        "warnings": [],
    }

    def check():
        assert MenuItem.objects.get(short_code="PT").name == "पनीर टिक्का"
        assert MenuItemVariant.objects.filter(item__short_code="VB").count() == 2

    in_tenant(env_a, check)
    [event] = _events(env_a, "menu.imported")
    assert event.data["created"] == 2


def test_csv_import_is_all_or_nothing_with_line_numbers(env_a):
    """M8"""
    owner = env_a.login("OWNER")
    text = HEADER + (
        "Starters,Paneer Tikka,PT,260,Restaurant service 5%,veg,\n"
        "Starters,,HBK,abc,No such tax,fish,\n"
        "Starters,Kebab,PT,190,Restaurant service 5%,veg,\n"
    )
    response = _upload(owner, text)
    assert response.status_code == 400
    error = response.json()["error"]
    assert "Nothing was imported" in error["message"]
    problems = {(r["line"], r["column"]) for r in error["details"]["rows"]}
    assert problems == {
        (3, "name"),
        (3, "base_price"),
        (3, "tax_category"),
        (3, "food_type"),
        (4, "short_code"),  # same code as line 2
    }
    assert in_tenant(env_a, lambda: MenuItem.objects.count()) == 0


def test_csv_dry_run_saves_nothing(env_a):
    owner = env_a.login("OWNER")
    response = _upload(
        owner, HEADER + "Starters,Paneer Tikka,PT,260,Restaurant service 5%,,\n", dry_run=True
    )
    assert response.json()["created"] == 1 and response.json()["dry_run"] is True
    assert in_tenant(env_a, lambda: MenuItem.objects.count()) == 0


def test_csv_updates_existing_items_by_short_code(env_a):
    owner = env_a.login("OWNER")
    _create(owner, env_a)
    text = HEADER + (
        "Main Course,Paneer Butter Masala,pbm,300,Restaurant service 5%,,\n"
        "Main Course,Dal Makhani,DM,240,Restaurant service 5%,,\n"
    )
    result = _upload(owner, text).json()
    assert (result["created"], result["updated"]) == (1, 1)
    assert in_tenant(env_a, lambda: MenuItem.objects.get(short_code="PBM").base_price) == Decimal(
        "300"
    )
    [price] = _events(env_a, "menu.price_changed")
    assert price.data["source"] == "csv_import"
    again = _upload(owner, text).json()
    assert again["unchanged"] == 2


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b"name,price\nX,1\n", "Missing column(s)"),
        (
            "category,name,short_code,base_price,tax_category\nA,Café,C,1,T\n".encode("latin-1"),
            "UTF-8",
        ),
        (b"", "Some fields are invalid"),  # DRF refuses an empty upload itself
        (HEADER.encode(), "no items"),
    ],
)
def test_csv_file_level_problems(env_a, raw, message):
    owner = env_a.login("OWNER")
    file = SimpleUploadedFile("menu.csv", raw, content_type="text/csv")
    response = owner.post("/api/v1/menu/import", {"file": file}, format="multipart")
    assert response.status_code == 400
    assert message in response.json()["error"]["message"]


# --- Seed ---------------------------------------------------------------------------------


def _inventory_snapshot() -> dict:
    from apps.tenant.inventory import ledger
    from apps.tenant.inventory.models import (
        Ingredient,
        IngredientUnitConversion,
        ModifierRecipe,
        Recipe,
        StockBalance,
        StockMovement,
    )

    paneer = StockBalance.objects.get(outlet__code="MAIN", ingredient__name="Paneer")
    return {
        "ingredients": Ingredient.objects.count(),
        "recipes": sorted(
            Recipe.objects.filter(is_active=True).values_list("menu_item__short_code", flat=True)
        ),
        "modifier_recipes": ModifierRecipe.objects.count(),
        "opening": StockMovement.objects.filter(movement_type="OPENING").count(),
        "box": str(IngredientUnitConversion.objects.get(uom__code="box").factor),
        "paneer": (str(paneer.quantity), str(paneer.avg_cost)),
        "ledger_ok": ledger.mismatches() == [],
    }


def test_seed_desi_rasoi_sets_up_the_demo_and_is_idempotent(env_a):
    out = io.StringIO()
    call_command("seed_desi_rasoi", stdout=out)
    assert "Go-live is blocked" in out.getvalue()

    def snapshot():
        from apps.tenant.outlets.models import KitchenStation, RestaurantTable
        from apps.tenant.restaurant.models import InvoiceSeries
        from apps.tenant.restaurant.services import get_profile

        items = {i.short_code: i for i in MenuItem.objects.select_related("category")}
        profile = get_profile()
        return {
            "items": {
                code: (i.name, str(i.base_price), i.category.name) for code, i in items.items()
            },
            "tables": RestaurantTable.objects.filter(is_active=True).count(),
            "stations": sorted(
                KitchenStation.objects.filter(outlet__code="MAIN").values_list("name", flat=True)
            ),
            "prefixes": sorted(
                InvoiceSeries.objects.filter(outlet__code="MAIN").values_list("prefix", flat=True)
            ),
            "placeholders": sorted(profile.placeholder_fields),
            "tandoor": sorted(
                OutletMenuItem.objects.filter(station__name="Tandoor").values_list(
                    "item__short_code", flat=True
                )
            ),
            "outlet": Outlet.objects.get(code="MAIN").name,
            **_inventory_snapshot(),
        }

    first = in_tenant(env_a, snapshot)
    assert first["items"]["PBM"] == ("Paneer Butter Masala", "280.00", "Main Course")
    assert first["items"]["BN"] == ("Butter Naan", "45.00", "Breads")
    assert len(first["items"]) == 9
    assert first["tables"] == 12
    assert first["stations"] == ["Beverages", "Kitchen", "Tandoor"]
    assert first["prefixes"] == ["DRV", "DRVC"]
    assert first["placeholders"] == ["fssai_no", "gstin", "legal_name", "phone"]
    assert first["tandoor"] == ["BN", "HBK", "PT"]
    assert first["outlet"] == "Vijaynagar"
    assert first["ingredients"] == 21
    assert first["recipes"] == ["BN", "CC", "FLS", "GJ", "HBK", "MD", "PBM", "PT", "VB"]
    assert first["modifier_recipes"] == 2
    assert first["opening"] == 21  # one OPENING movement each, posted once
    assert first["box"] == "40.0000"  # gulab jamun come 40 to a box
    assert first["paneer"] == ("25000.000", "0.380000")  # 25 kg at 380/kg
    assert first["ledger_ok"]

    call_command("seed_desi_rasoi", stdout=io.StringIO())
    assert in_tenant(env_a, snapshot) == first
