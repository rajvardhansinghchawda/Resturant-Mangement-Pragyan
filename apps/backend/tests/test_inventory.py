"""Inventory core (Sprint 5, build plan §12): units, the posting service, weighted
average cost, recipes and sales consumption, reversals, wastage, adjustments, stock
counts, alerts and the ledger reconciliation. Edge cases I1-I20 are named in each test.

I1 (100 parallel consumptions) needs real concurrent transactions, which a pytest
transaction can't give: it is in tools/concurrency_check.py. The posting logic it relies
on (lock in ingredient order, compute, write) is covered here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.core import mail

from apps.shared.identity.models import Role
from apps.tenant.inventory import consumption, ledger, services
from apps.tenant.inventory.models import (
    Ingredient,
    IngredientUnitConversion,
    ModifierRecipe,
    MovementType,
    Recipe,
    RecipeIngredient,
    StockBalance,
    StockDigestLog,
    StockMovement,
    UnitOfMeasure,
)
from apps.tenant.inventory.posting import Negative, Posting, PostLine, post_movements
from apps.tenant.inventory.units import ConversionError, to_base
from apps.tenant.menu.models import MenuItem, MenuItemVariant, ModifierOption
from apps.tenant.orders.models import OrderItem
from apps.tenant.outlets.models import Outlet
from apps.tenant.restaurant.models import OutletSettings
from common.append_only import AppendOnlyError
from tests.conftest import in_tenant
from tests.orders_kit import (
    act,
    add,
    err,
    events,
    get,
    key,
    new_order,
    placed,
    set_pin,
    ticket_to,
    tickets,
)

pytestmark = pytest.mark.django_db
D = Decimal


@dataclass
class Stock:
    """Ingredients and recipes on top of the orders kit (tenant A, MAIN outlet)."""

    kit: Any
    paneer: str  # g, 1000 g opening at ₹0.40/g
    flour: str  # g, 5000 g at ₹0.05/g
    chili: str  # g, 200 g at ₹0.20/g
    milk: str  # ml, 2000 ml at ₹0.06/ml
    tea: str  # g, 500 g at ₹1.00/g
    curd: str  # g, no stock


def _units() -> dict[str, UnitOfMeasure]:
    return {u.code: u for u in UnitOfMeasure.objects.all()}


@pytest.fixture
def stock(kit) -> Stock:
    def build() -> Stock:
        u = _units()
        main = Outlet.objects.get(code="MAIN")

        def ing(name: str, base: str) -> Ingredient:
            return Ingredient.objects.create(name=name, base_uom=u[base], category="Test")

        paneer, flour, chili = ing("T Paneer", "g"), ing("T Flour", "g"), ing("T Chili", "g")
        milk, tea, curd = ing("T Milk", "ml"), ing("T Tea", "g"), ing("T Curd", "g")
        item = MenuItem.objects.get(public_id=kit.paneer)
        naan = MenuItem.objects.get(public_id=kit.naan)
        chai = MenuItem.objects.get(public_id=kit.chai)
        # Paneer Tikka: 150 g paneer (+10% wastage) and 5 g chili per plate
        r = Recipe.objects.create(menu_item=item)
        RecipeIngredient.objects.create(
            recipe=r, ingredient=paneer, quantity=150, uom=u["g"], wastage_pct=10
        )
        RecipeIngredient.objects.create(recipe=r, ingredient=chili, quantity=5, uom=u["g"])
        # Naan: a batch of 0.5 kg flour makes 10
        r = Recipe.objects.create(menu_item=naan, yield_qty=10)
        RecipeIngredient.objects.create(recipe=r, ingredient=flour, quantity="0.5", uom=u["kg"])
        # Chai: 100 ml milk, 5 g tea
        r = Recipe.objects.create(menu_item=chai)
        RecipeIngredient.objects.create(recipe=r, ingredient=milk, quantity=100, uom=u["ml"])
        RecipeIngredient.objects.create(recipe=r, ingredient=tea, quantity=5, uom=u["g"])
        # Extra spicy = +3 g chili
        ModifierRecipe.objects.create(
            modifier_option=ModifierOption.objects.get(public_id=kit.extra_spicy),
            ingredient=chili,
            quantity=3,
            uom=u["g"],
        )
        services.post_opening_stock(
            None,
            main,
            [
                services.StockLineInput(paneer, D("1"), u["kg"], rate=D("400")),
                services.StockLineInput(flour, D("5"), u["kg"], rate=D("50")),
                services.StockLineInput(chili, D("200"), u["g"], rate=D("0.20")),
                services.StockLineInput(milk, D("2"), u["l"], rate=D("60")),
                services.StockLineInput(tea, D("500"), u["g"], rate=D("1")),
            ],
        )
        return Stock(
            kit=kit,
            paneer=str(paneer.public_id),
            flour=str(flour.public_id),
            chili=str(chili.public_id),
            milk=str(milk.public_id),
            tea=str(tea.public_id),
            curd=str(curd.public_id),
        )

    built: Stock = in_tenant(kit.env, build)
    return built


def bal(stock: Stock, ingredient: str, outlet: str = "MAIN") -> Decimal:
    def read() -> Decimal:
        row = StockBalance.objects.filter(
            outlet__code=outlet, ingredient__public_id=ingredient
        ).first()
        return D(row.quantity) if row else D("0")

    value: Decimal = in_tenant(stock.kit.env, read)
    return value


def avg(stock: Stock, ingredient: str) -> Decimal:
    value: Decimal = in_tenant(
        stock.kit.env,
        lambda: D(
            StockBalance.objects.get(outlet__code="MAIN", ingredient__public_id=ingredient).avg_cost
        ),
    )
    return value


def moves(stock: Stock, **filters: Any) -> list[StockMovement]:
    found: list[StockMovement] = in_tenant(
        stock.kit.env,
        lambda: list(
            StockMovement.objects.filter(**filters).select_related("ingredient").order_by("id")
        ),
    )
    return found


def reconciled(stock: Stock) -> bool:
    found: list[Any] = in_tenant(stock.kit.env, ledger.mismatches)
    return found == []


def set_setting(stock: Stock, **values: Any) -> None:
    in_tenant(
        stock.kit.env, lambda: OutletSettings.objects.filter(outlet__code="MAIN").update(**values)
    )


def post(client, path: str, body: dict, idem: bool = True):
    extra = {"HTTP_IDEMPOTENCY_KEY": key()} if idem else {}
    return client.post(f"/api/v1/inventory/{path}", body, format="json", **extra)


# --- Units (§12.2) ------------------------------------------------------------------------


def test_unit_conversion_matrix(stock):
    def check() -> None:
        u = _units()
        flour = Ingredient.objects.get(public_id=stock.flour)
        milk = Ingredient.objects.get(public_id=stock.milk)
        egg = Ingredient.objects.create(name="T Egg", base_uom=u["pc"])
        tomato = Ingredient.objects.create(name="T Tomato", base_uom=u["g"])
        assert to_base(flour, D("1.25"), u["kg"]) == D("1250.000")
        assert to_base(flour, D("12.3333"), u["g"]) == D("12.333")  # I13: 3 decimals
        assert to_base(milk, D("1.5"), u["l"]) == D("1500.000")
        assert to_base(egg, D("2"), u["dozen"]) == D("24.000")
        for wrong in ((flour, u["ml"]), (milk, u["g"]), (egg, u["kg"]), (tomato, u["crate"])):
            with pytest.raises(ConversionError):
                to_base(wrong[0], D("1"), wrong[1])
        IngredientUnitConversion.objects.create(ingredient=tomato, uom=u["crate"], factor=20000)
        IngredientUnitConversion.objects.create(ingredient=egg, uom=u["tray"], factor=30)
        IngredientUnitConversion.objects.create(ingredient=egg, uom=u["kg"], factor=16)
        assert to_base(tomato, D("2"), u["crate"]) == D("40000.000")
        assert to_base(egg, D("1"), u["tray"]) == D("30.000")
        assert to_base(egg, D("0.5"), u["kg"]) == D("8.000")  # its own conversion wins

    in_tenant(stock.kit.env, check)


def test_units_api_and_custom_unit(stock):
    owner = stock.kit.env.login(Role.OWNER)
    listed = owner.get("/api/v1/inventory/units/").json()["results"]
    assert {"g", "kg", "ml", "l", "pc", "crate"} <= {u["code"] for u in listed}
    made = owner.post(
        "/api/v1/inventory/units/",
        {"code": "sack", "name": "Sack", "dimension": "PACK"},
        format="json",
    )
    assert made.status_code == 201, made.content
    assert made.json()["factor"] is None
    clash = owner.post(
        "/api/v1/inventory/units/", {"code": "KG", "dimension": "MASS", "factor": 1}, format="json"
    )
    assert clash.status_code == 400
    no_factor = owner.post(
        "/api/v1/inventory/units/", {"code": "quintal", "dimension": "MASS"}, format="json"
    )
    assert "factor" in err(no_factor)["details"]["field_errors"]


# --- Ingredients ----------------------------------------------------------------------------


def test_ingredient_api_conversions_levels_and_archive_guard(stock):
    inv = stock.kit.env.login(Role.INVENTORY)
    made = inv.post(
        "/api/v1/inventory/ingredients/",
        {
            "name": "T Onion",
            "category": "Veg",
            "base_uom": "g",
            "purchase_uom": "bag",
            "conversions": [{"uom": "bag", "factor": "25000"}],
        },
        format="json",
    )
    assert made.status_code == 201, made.content
    onion = made.json()
    assert onion["conversions"] == [{"uom": "bag", "factor": "25000.0000"}]
    bad_base = inv.post(
        "/api/v1/inventory/ingredients/", {"name": "T Oil", "base_uom": "l"}, format="json"
    )
    assert "base_uom" in err(bad_base)["details"]["field_errors"]
    no_conv = inv.post(
        "/api/v1/inventory/ingredients/",
        {"name": "T Rice", "base_uom": "g", "purchase_uom": "sack"},
        format="json",
    )
    assert no_conv.status_code == 400  # "sack" doesn't exist; bag would need a conversion
    stale = inv.patch(
        f"/api/v1/inventory/ingredients/{onion['public_id']}/",
        {"version": 99, "category": "x"},
        format="json",
    )
    assert stale.status_code == 409
    levels = inv.put(
        f"/api/v1/inventory/ingredients/{onion['public_id']}/levels",
        {"outlet": stock.kit.outlet, "reorder_level": "5000", "critical_level": "1000"},
        format="json",
    )
    assert levels.status_code == 200, levels.content
    assert levels.json()["levels"][0]["reorder_level"] == "5000.000"
    upside_down = inv.put(
        f"/api/v1/inventory/ingredients/{onion['public_id']}/levels",
        {"outlet": stock.kit.outlet, "reorder_level": "10", "critical_level": "20"},
        format="json",
    )
    assert upside_down.status_code == 400
    # I7: an ingredient in an active recipe can't be archived; the recipes are named.
    paneer = inv.get(f"/api/v1/inventory/ingredients/{stock.paneer}/").json()
    blocked = inv.patch(
        f"/api/v1/inventory/ingredients/{stock.paneer}/",
        {"version": paneer["version"], "is_active": False},
        format="json",
    )
    assert blocked.status_code == 400
    assert err(blocked)["details"]["recipes"] == ["Paneer Tikka"]
    # Its base unit is fixed once stock exists.
    fixed = inv.patch(
        f"/api/v1/inventory/ingredients/{stock.paneer}/",
        {"version": paneer["version"], "base_uom": "pc"},
        format="json",
    )
    assert "base_uom" in err(fixed)["details"]["field_errors"]
    assert events(stock.kit.env, "inventory.ingredient_created")


# --- Posting, cost and the ledger (§12.4, §12.6) --------------------------------------------


def test_weighted_average_including_negative_stock(stock):
    """§12.6 and I10."""

    def run() -> None:
        main = Outlet.objects.get(code="MAIN")
        curd = Ingredient.objects.get(public_id=stock.curd)

        def receive(qty: str, cost: str) -> None:
            post_movements(
                Posting(main, MovementType.PURCHASE_RECEIPT, "test"),
                [PostLine(curd.pk, D(qty), unit_cost=D(cost))],
            )

        def use(qty: str) -> None:
            post_movements(
                Posting(main, MovementType.SALE_CONSUMPTION, "test", negative=Negative.ALLOW),
                [PostLine(curd.pk, D(qty))],
            )

        receive("1000", "0.10")
        receive("1000", "0.14")
        b = StockBalance.objects.get(outlet=main, ingredient=curd)
        assert (b.quantity, b.avg_cost) == (D("2000"), D("0.120000"))
        use("500")  # valued at the average
        out = StockMovement.objects.filter(ingredient=curd).order_by("-id")[0]
        assert (out.quantity, out.unit_cost, out.value) == (D("-500"), D("0.12"), D("-60.00"))
        use("2000")  # I16-style: allowed, goes negative
        b.refresh_from_db()
        assert b.quantity == D("-500")
        receive("1000", "0.20")  # I10: from negative, avg = the receipt cost
        b.refresh_from_db()
        assert (b.quantity, b.avg_cost) == (D("500"), D("0.200000"))

    in_tenant(stock.kit.env, run)
    assert reconciled(stock)


def test_ledger_is_append_only(stock):
    def run() -> None:
        movement = StockMovement.objects.first()
        assert movement is not None
        with pytest.raises(AppendOnlyError):
            movement.save()
        with pytest.raises(AppendOnlyError):
            StockMovement.objects.all().delete()

    in_tenant(stock.kit.env, run)


def test_opening_stock_once_and_warning_after_sales(stock):
    owner = stock.kit.env.login(Role.OWNER)
    again = post(
        owner,
        "opening-stock",
        {"outlet": stock.kit.outlet, "lines": [{"ingredient": stock.paneer, "quantity": "1"}]},
    )
    assert again.status_code == 400
    assert "adjustment" in str(err(again)["details"])
    # I11: sales first, then opening stock: allowed, with a warning.
    placed(owner, stock.kit, {"menu_item": stock.kit.paneer})  # no curd involved
    in_tenant(
        stock.kit.env,
        lambda: post_movements(
            Posting(
                Outlet.objects.get(code="MAIN"),
                MovementType.SALE_CONSUMPTION,
                "test",
                negative=Negative.ALLOW,
            ),
            [PostLine(Ingredient.objects.get(public_id=stock.curd).pk, D("100"))],
        ),
    )
    late = post(
        owner,
        "opening-stock",
        {
            "outlet": stock.kit.outlet,
            "lines": [{"ingredient": stock.curd, "quantity": "2", "uom": "kg", "rate": "80"}],
        },
    )
    assert late.status_code == 201, late.content
    assert any("already" in w for w in late.json()["warnings"])
    assert bal(stock, stock.curd) == D("1900")
    assert avg(stock, stock.curd) == D("0.080000")  # from negative: the opening cost


def test_goods_receipt_in_a_purchase_unit(stock):
    """I9 and I18: a crate converts with the ingredient's conversion; a retry posts once."""
    in_tenant(
        stock.kit.env,
        lambda: IngredientUnitConversion.objects.create(
            ingredient=Ingredient.objects.get(public_id=stock.paneer),
            uom=UnitOfMeasure.objects.get(code="packet"),
            factor=200,
        ),
    )
    manager = stock.kit.env.login(Role.MANAGER)
    body = {
        "outlet": stock.kit.outlet,
        "supplier_name": "Amul Dairy",
        "supplier_invoice_no": "AD-77",
        "lines": [
            {
                "ingredient": stock.paneer,
                "quantity": "5",
                "uom": "packet",
                "rate": "90",
                "gst_pct": "5",
            },
            {"ingredient": stock.milk, "quantity": "3", "uom": "l", "rate": "56"},
        ],
    }
    same_key = key()
    first = manager.post(
        "/api/v1/inventory/receipts/", body, format="json", HTTP_IDEMPOTENCY_KEY=same_key
    )
    again = manager.post(
        "/api/v1/inventory/receipts/", body, format="json", HTTP_IDEMPOTENCY_KEY=same_key
    )
    assert first.status_code == 201, first.content
    assert again.status_code == 201 and again["Idempotent-Replayed"] == "true"
    receipt = first.json()
    assert (receipt["taxable_total"], receipt["tax_total"], receipt["total"]) == (
        "618.00",
        "22.50",
        "640.50",
    )
    paneer_line = receipt["lines"][0]
    assert paneer_line["base_quantity"] == "1000.000"
    assert paneer_line["unit_cost"] == "0.450000"  # ₹90 a 200 g packet, excluding GST
    assert bal(stock, stock.paneer) == D("2000")
    assert avg(stock, stock.paneer) == D("0.425000")  # (1000 x 0.40 + 1000 x 0.45) / 2000
    assert len(moves(stock, movement_type=MovementType.PURCHASE_RECEIPT)) == 2
    wrong_unit = post(
        manager,
        "receipts/",
        {**body, "lines": [{"ingredient": stock.milk, "quantity": "1", "uom": "kg", "rate": "1"}]},
    )
    assert "lines[0].uom" in err(wrong_unit)["details"]["field_errors"]
    assert manager.get(f"/api/v1/inventory/receipts/{receipt['public_id']}/").status_code == 200
    assert reconciled(stock)


# --- Recipes (§12.5) ------------------------------------------------------------------------


def test_recipe_api_validation_and_variant_recipe(stock):
    owner = stock.kit.env.login(Role.OWNER)
    bad = owner.post(
        "/api/v1/inventory/recipes/",
        {
            "menu_item": stock.kit.lassi,
            "variant": stock.kit.large,
            "lines": [{"ingredient": stock.curd, "quantity": "1", "uom": "ml"}],
        },
        format="json",
    )
    assert bad.status_code == 400  # I8: ml can't convert to g
    assert "lines[0].uom" in err(bad)["details"]["field_errors"]
    large = owner.post(
        "/api/v1/inventory/recipes/",
        {
            "menu_item": stock.kit.lassi,
            "variant": stock.kit.large,
            "lines": [{"ingredient": stock.curd, "quantity": "300", "uom": "g"}],
        },
        format="json",
    )
    assert large.status_code == 201, large.content
    item_level = owner.post(
        "/api/v1/inventory/recipes/",
        {
            "menu_item": stock.kit.lassi,
            "lines": [{"ingredient": stock.curd, "quantity": "150", "uom": "g"}],
        },
        format="json",
    )
    assert item_level.status_code == 201
    twice = owner.post(
        "/api/v1/inventory/recipes/",
        {
            "menu_item": stock.kit.lassi,
            "lines": [{"ingredient": stock.curd, "quantity": "1", "uom": "g"}],
        },
        format="json",
    )
    assert twice.status_code == 400
    # Variant recipe wins; the other variant falls back to the item recipe.
    order = placed(
        owner,
        stock.kit,
        {"menu_item": stock.kit.lassi, "variant": stock.kit.large},
        {"menu_item": stock.kit.lassi, "variant": stock.kit.small},
    )
    assert bal(stock, stock.curd) == D("-450")
    assert all(line["status"] == "ACTIVE" for line in order["items"])
    edited = owner.patch(
        f"/api/v1/inventory/recipes/{large.json()['public_id']}/",
        {"version": large.json()["version"], "yield_qty": "2"},
        format="json",
    )
    assert edited.status_code == 200
    assert edited.json()["lines"][0]["base_quantity"] == "150.000"
    listed = owner.get("/api/v1/inventory/recipes/", {"search": "lassi"}).json()
    assert listed["count"] == 2


def test_modifier_recipe_api(stock):
    owner = stock.kit.env.login(Role.OWNER)
    listed = owner.get("/api/v1/inventory/modifier-recipes/").json()["results"]
    spicy = next(o for o in listed if o["option"] == stock.kit.extra_spicy)
    assert spicy["lines"][0]["quantity"] == "3.000"
    put = owner.put(
        f"/api/v1/inventory/modifier-recipes/{stock.kit.extra_spicy}/",
        {"lines": [{"ingredient": stock.chili, "quantity": "4", "uom": "g"}]},
        format="json",
    )
    assert put.status_code == 200
    assert put.json()["lines"][0]["quantity"] == "4.000"
    cleared = owner.put(
        f"/api/v1/inventory/modifier-recipes/{stock.kit.extra_spicy}/",
        {"lines": []},
        format="json",
    )
    assert cleared.json()["lines"] == []


# --- Consumption and reversal (§12.5, I2-I6, I13-I16) ---------------------------------------


def test_placing_an_order_uses_stock(stock):
    """Paneer Tikka x2 with Extra spicy, Naan x3, Chai x1 (I15: chili from the recipe
    and the modifier add up)."""
    cashier = stock.kit.env.login(Role.CASHIER)
    order = placed(
        cashier,
        stock.kit,
        {"menu_item": stock.kit.paneer, "modifiers": [stock.kit.extra_spicy], "quantity": "2"},
        {"menu_item": stock.kit.naan, "quantity": "3"},
        {"menu_item": stock.kit.chai},
    )
    assert bal(stock, stock.paneer) == D("670")  # 1000 - 2 x 165
    assert bal(stock, stock.chili) == D("184")  # 200 - 2 x (5 + 3)
    assert bal(stock, stock.flour) == D("4850")  # 5000 - 3 x 50
    assert bal(stock, stock.milk) == D("1900")
    assert bal(stock, stock.tea) == D("495")
    sale = moves(stock, movement_type=MovementType.SALE_CONSUMPTION)
    assert {m.reference_id for m in sale} == {order["public_id"]}
    paneer_move = next(m for m in sale if m.ingredient.name == "T Paneer")
    assert (paneer_move.unit_cost, paneer_move.value) == (D("0.400000"), D("-132.00"))
    lines = in_tenant(
        stock.kit.env, lambda: list(OrderItem.objects.filter(order__public_id=order["public_id"]))
    )
    assert all(line.stock_posted_at and line.stock_has_recipe for line in lines)
    # An add-on KOT is posted too; nothing is posted twice.
    more = add(cashier, get(cashier, order), {"menu_item": stock.kit.naan}, idem=key())
    assert more.status_code == 200, more.content
    assert act(cashier, more.json(), "send-kot").status_code == 200
    assert bal(stock, stock.flour) == D("4800")
    assert reconciled(stock)


def test_item_without_recipe_is_sold_and_flagged(stock):
    """I14: the modifier's chili is used although the item has no recipe."""

    def drop() -> None:
        Recipe.objects.filter(menu_item__public_id=stock.kit.paneer).update(is_active=False)

    in_tenant(stock.kit.env, drop)
    owner = stock.kit.env.login(Role.OWNER)
    placed(owner, stock.kit, {"menu_item": stock.kit.paneer, "modifiers": [stock.kit.extra_spicy]})
    assert bal(stock, stock.paneer) == D("1000")
    assert bal(stock, stock.chili) == D("197")
    flagged = in_tenant(
        stock.kit.env,
        lambda: OrderItem.objects.get(menu_item__public_id=stock.kit.paneer).stock_has_recipe,
    )
    assert flagged is False
    coverage = owner.get("/api/v1/inventory/recipe-coverage", {"outlet": stock.kit.outlet}).json()
    assert D(coverage["sales_coverage_pct"]) == D("0.00")
    assert coverage["sold_without_recipe"][0]["name"] == "Paneer Tikka"
    assert "Paneer Tikka" in {i["name"] for i in coverage["items_without_recipe"]}


def test_cancel_reverses_exactly_at_the_original_cost(stock):
    """I2 and I6: the recipe is changed after placing; the reversal uses what was taken."""
    owner = stock.kit.env.login(Role.OWNER)
    order = placed(owner, stock.kit, {"menu_item": stock.kit.paneer, "quantity": "2"})
    assert bal(stock, stock.paneer) == D("670")

    def change_recipe_and_cost() -> None:
        RecipeIngredient.objects.filter(
            recipe__menu_item__public_id=stock.kit.paneer, ingredient__name="T Paneer"
        ).update(quantity=999)
        post_movements(  # the average moves to 0.55 in the meantime
            Posting(Outlet.objects.get(code="MAIN"), MovementType.PURCHASE_RECEIPT, "test"),
            [
                PostLine(
                    Ingredient.objects.get(public_id=stock.paneer).pk, D("670"), unit_cost=D("0.70")
                )
            ],
        )

    in_tenant(stock.kit.env, change_recipe_and_cost)
    done = act(owner, order, "cancel", {"reason": "Guest left"})
    assert done.status_code == 200, done.content
    back = moves(stock, movement_type=MovementType.CONSUMPTION_REVERSAL)
    paneer_back = next(m for m in back if m.ingredient.name == "T Paneer")
    assert (paneer_back.quantity, paneer_back.unit_cost) == (D("330"), D("0.400000"))
    assert bal(stock, stock.paneer) == D("1670")
    assert bal(stock, stock.chili) == D("200")
    assert reconciled(stock)


def test_void_with_food_made_retags_as_wastage(stock):
    """I3: no stock comes back; an equal reversal + wastage pair shows it as waste."""
    owner = stock.kit.env.login(Role.OWNER)
    order = placed(owner, stock.kit, {"menu_item": stock.kit.chai, "quantity": "2"})
    ticket = tickets(owner, order)[0]
    ticket_to(owner, ticket, "PREPARING")
    value_before = in_tenant(
        stock.kit.env,
        lambda: D(
            StockBalance.objects.get(outlet__code="MAIN", ingredient__public_id=stock.milk).avg_cost
        ),
    )
    done = act(owner, order, "void", {"reason": "Spilt", "food_made": True})
    assert done.status_code == 200, done.content
    assert bal(stock, stock.milk) == D("1800")  # still used
    reversal = moves(stock, movement_type=MovementType.CONSUMPTION_REVERSAL)
    waste = moves(stock, movement_type=MovementType.WASTAGE)
    assert sorted(m.quantity for m in reversal) == [D("10"), D("200")]
    assert sorted(m.quantity for m in waste) == [D("-200"), D("-10")]
    assert {m.reason for m in waste} == {"void - food made"}
    assert sum(m.value for m in reversal + waste) == 0
    assert avg(stock, stock.milk) == value_before  # the pair leaves the average alone
    assert reconciled(stock)


def test_partial_item_cancel_reverses_its_share(stock):
    """O18: 3 naan, 1 cancelled (not made) gives back a third; then the rest."""
    owner = stock.kit.env.login(Role.OWNER)
    order = placed(owner, stock.kit, {"menu_item": stock.kit.naan, "quantity": "3"})
    line = order["items"][0]

    def cancel(qty: str | None, food_made: bool):
        body: dict[str, Any] = {"reason": "Too many", "food_made": food_made}
        if qty:
            body["quantity"] = qty
        return owner.post(
            f"/api/v1/orders/{order['public_id']}/items/{line['public_id']}/cancel",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key(),
        )

    assert cancel("1", False).status_code == 200
    assert bal(stock, stock.flour) == D("4900")
    assert cancel("1", True).status_code == 200  # made: stays used, re-tagged
    assert bal(stock, stock.flour) == D("4900")
    assert cancel(None, False).status_code == 200  # the last naan
    assert bal(stock, stock.flour) == D("4950")
    assert reconciled(stock)


def test_ready_trigger_posts_when_the_kitchen_is_ready(stock):
    """I4 and I5: nothing is posted at place; a cancel before ready reverses nothing;
    changing the setting later doesn't change open orders."""
    set_setting(stock, consumption_trigger="READY")
    owner = stock.kit.env.login(Role.OWNER)
    first = placed(owner, stock.kit, {"menu_item": stock.kit.chai})
    second = placed(owner, stock.kit, {"menu_item": stock.kit.chai}, table=stock.kit.t2)
    assert bal(stock, stock.milk) == D("2000")
    assert act(owner, first, "cancel", {"reason": "x"}).status_code == 200
    assert not moves(stock, movement_type=MovementType.CONSUMPTION_REVERSAL)
    set_setting(stock, consumption_trigger="PLACED")
    assert ticket_to(owner, tickets(owner, second)[0], "READY").status_code == 200
    assert bal(stock, stock.milk) == D("1900")
    assert ticket_to(owner, tickets(owner, second)[0], "DONE").status_code == 200
    assert bal(stock, stock.milk) == D("1900")  # posted once
    third = placed(
        owner, stock.kit, {"menu_item": stock.kit.chai}, table=None, order_type="TAKEAWAY"
    )
    assert bal(stock, stock.milk) == D("1800")  # new orders use the new setting
    assert get(owner, third)["status"] == "PLACED"
    assert reconciled(stock)


def test_ready_trigger_without_kitchen_display(stock):
    set_setting(stock, consumption_trigger="READY", kitchen_display_enabled=False)
    owner = stock.kit.env.login(Role.OWNER)
    order = placed(owner, stock.kit, {"menu_item": stock.kit.chai})
    assert bal(stock, stock.milk) == D("2000")
    done = owner.post(
        f"/api/v1/orders/{order['public_id']}/transition", {"to": "READY"}, format="json"
    )
    assert done.status_code == 200, done.content
    assert bal(stock, stock.milk) == D("1900")


def test_sale_at_an_outlet_without_stock_goes_negative(stock):
    """I16: no balance row at CITY yet; it is created at 0 and goes negative (alert)."""
    owner = stock.kit.env.login(Role.OWNER)
    order = new_order(owner, stock.kit, outlet=stock.kit.city, table=stock.kit.city_table)
    order = add(owner, order.json(), {"menu_item": stock.kit.chai})
    placed_city = act(owner, order.json(), "place", {"version": order.json()["version"]})
    assert placed_city.status_code == 200
    assert bal(stock, stock.milk, "CITY") == D("-100")
    summary = owner.get("/api/v1/inventory/stock/summary", {"outlet": stock.kit.city}).json()
    assert summary["negative"] == 2
    assert {a["name"] for a in summary["alerts"]} == {"T Milk", "T Tea"}


def test_block_policy_refuses_then_manager_overrides(stock):
    """§12.7: BLOCK returns 409 insufficient_stock listing the ingredients; a manager's
    PIN lets the sale through, and the override is audited."""
    set_setting(stock, negative_stock_policy="BLOCK")
    cashier = stock.kit.env.login(Role.CASHIER)
    order = new_order(cashier, stock.kit)
    order = add(cashier, order.json(), {"menu_item": stock.kit.chai, "quantity": "25"}).json()
    refused = act(cashier, order, "place", {"version": order["version"]})
    assert refused.status_code == 409
    assert err(refused)["code"] == "insufficient_stock"
    shortages = {s["name"]: s for s in err(refused)["details"]["shortages"]}
    assert shortages["T Milk"]["needed"] == "2500.000"
    assert shortages["T Milk"]["available"] == "2000.000"
    assert get(cashier, order)["status"] == "DRAFT"  # nothing happened
    asked = act(
        cashier, order, "place", {"version": order["version"], "allow_negative_stock": True}
    )
    assert err(asked)["code"] == "approval_required"
    pin = set_pin(stock.kit.env)
    done = act(
        cashier,
        order,
        "place",
        {"version": order["version"], "allow_negative_stock": True, "approval": pin},
    )
    assert done.status_code == 200, done.content
    assert bal(stock, stock.milk) == D("-500")
    [event] = events(stock.kit.env, "inventory.negative_stock_override")
    assert event.approver_user_id == stock.kit.env.users[Role.MANAGER].pk
    assert event.data["ingredients"] == ["T Milk"]


# --- Wastage, adjustments, counts (§12.8) ---------------------------------------------------


def test_wastage_below_zero_is_refused_and_approval_above_threshold(stock):
    kitchen = stock.kit.env.login(Role.KITCHEN)
    body = {
        "outlet": stock.kit.outlet,
        "ingredient": stock.chili,
        "quantity": "300",
        "uom": "g",
        "reason": "SPOILED",
    }
    too_much = post(kitchen, "wastage/", body)  # ₹60, under the limit, but only 200 g
    assert too_much.status_code == 409
    assert err(too_much)["code"] == "insufficient_stock"
    # I17: 0.9 kg paneer typed (meant 0.9 g?): ₹360 is under ₹500; preview shows it.
    preview = kitchen.post(
        "/api/v1/inventory/preview",
        {"outlet": stock.kit.outlet, "ingredient": stock.paneer, "quantity": "0.9", "uom": "kg"},
        format="json",
    ).json()
    assert (preview["base_quantity"], preview["value"]) == ("900.000", "360.00")
    assert preview["needs_approval"] is False
    set_setting(stock, wastage_approval_value=D("300.00"))
    big = {**body, "ingredient": stock.paneer, "quantity": "0.9", "uom": "kg"}
    asked = post(kitchen, "wastage/", big)
    assert asked.status_code == 403
    assert err(asked)["code"] == "approval_required"
    assert err(asked)["details"]["permission"] == "inventory.wastage.approve"
    assert bal(stock, stock.paneer) == D("1000")
    done = post(kitchen, "wastage/", {**big, "approval": set_pin(stock.kit.env)})
    assert done.status_code == 201, done.content
    assert done.json()["value"] == "360.00"
    assert bal(stock, stock.paneer) == D("100")
    [event] = events(stock.kit.env, "inventory.wastage_recorded")
    assert event.approver_user_id == stock.kit.env.users[Role.MANAGER].pk
    # A manager (approve only) records it directly.
    manager = stock.kit.env.login(Role.MANAGER)
    small = post(manager, "wastage/", {**body, "quantity": "10"})
    assert small.status_code == 201
    listed = manager.get("/api/v1/inventory/wastage/", {"outlet": stock.kit.outlet}).json()
    assert listed["count"] == 2
    assert reconciled(stock)


def test_adjustments_in_and_out(stock):
    inv = stock.kit.env.login(Role.INVENTORY)
    body = {"outlet": stock.kit.outlet, "ingredient": stock.flour, "uom": "kg"}
    out = post(inv, "adjustments/", {**body, "direction": "OUT", "quantity": "1", "reason": "Rats"})
    assert out.status_code == 201, out.content
    assert (out.json()["base_quantity"], out.json()["value"]) == ("1000.000", "50.00")
    found = post(
        inv, "adjustments/", {**body, "direction": "IN", "quantity": "0.5", "reason": "Found a bag"}
    )
    assert found.status_code == 201
    assert bal(stock, stock.flour) == D("4500")
    assert avg(stock, stock.flour) == D("0.050000")  # an adjustment in keeps the average
    no_reason = post(
        inv, "adjustments/", {**body, "direction": "IN", "quantity": "1", "reason": " "}
    )
    assert no_reason.status_code == 400
    below = post(inv, "adjustments/", {**body, "direction": "OUT", "quantity": "10", "reason": "x"})
    assert err(below)["code"] == "insufficient_stock"
    assert events(stock.kit.env, "inventory.stock_adjusted")


def test_stock_count_variance_against_stock_at_posting(stock):
    """I12: a sale while counting is respected."""
    inv = stock.kit.env.login(Role.INVENTORY)
    started = inv.post(
        "/api/v1/inventory/counts/",
        {"outlet": stock.kit.outlet, "ingredients": [stock.milk, stock.tea, stock.flour]},
        format="json",
    )
    assert started.status_code == 201, started.content
    count = started.json()
    assert count["lines_total"] == 3
    second = inv.post("/api/v1/inventory/counts/", {"outlet": stock.kit.outlet}, format="json")
    assert second.status_code == 409
    entries = inv.post(
        f"/api/v1/inventory/counts/{count['public_id']}/entries",
        {
            "entries": [
                {"ingredient": stock.milk, "quantity": "1.85", "uom": "l"},
                {"ingredient": stock.tea, "quantity": "495"},
            ]
        },
        format="json",
    )
    assert entries.status_code == 200, entries.content
    placed(stock.kit.env.login(Role.CASHIER), stock.kit, {"menu_item": stock.kit.chai})
    # system now: milk 1900, tea 495 -> milk -50, tea 0, flour not counted (untouched)
    done = inv.post(
        f"/api/v1/inventory/counts/{count['public_id']}/post",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert done.status_code == 200, done.content
    result = done.json()
    assert result["status"] == "POSTED"
    lines = {line["ingredient_name"]: line for line in result["lines"]}
    assert lines["T Milk"]["system_qty_at_start"] == "2000.000"
    assert lines["T Milk"]["system_qty_at_post"] == "1900.000"
    assert lines["T Milk"]["variance_qty"] == "-50.000"
    assert lines["T Milk"]["variance_value"] == "-3.00"
    assert lines["T Tea"]["variance_qty"] == "0.000"
    assert lines["T Flour"]["variance_qty"] is None
    assert result["variance_value"] == "-3.00"
    assert bal(stock, stock.milk) == D("1850")
    assert bal(stock, stock.flour) == D("5000")
    again = inv.post(
        f"/api/v1/inventory/counts/{count['public_id']}/post",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert again.status_code == 409
    assert reconciled(stock)


def test_large_count_variance_needs_approval(stock):
    set_setting(stock, adjustment_approval_value=D("10.00"))
    inv = stock.kit.env.login(Role.INVENTORY)
    count = inv.post(
        "/api/v1/inventory/counts/", {"outlet": stock.kit.outlet}, format="json"
    ).json()
    inv.post(
        f"/api/v1/inventory/counts/{count['public_id']}/entries",
        {"entries": [{"ingredient": stock.paneer, "quantity": "0.5", "uom": "kg"}]},
        format="json",
    )
    path = f"/api/v1/inventory/counts/{count['public_id']}/post"
    asked = inv.post(path, {}, format="json", HTTP_IDEMPOTENCY_KEY=key())
    assert err(asked)["code"] == "approval_required"
    done = inv.post(
        path, {"approval": set_pin(stock.kit.env)}, format="json", HTTP_IDEMPOTENCY_KEY=key()
    )
    assert done.status_code == 200, done.content
    assert bal(stock, stock.paneer) == D("500")
    cancel = inv.post(f"/api/v1/inventory/counts/{count['public_id']}/cancel")
    assert cancel.status_code == 409


# --- Reads, alerts, digest ------------------------------------------------------------------


def test_stock_list_movements_and_alert_levels(stock):
    owner = stock.kit.env.login(Role.OWNER)
    owner.put(
        f"/api/v1/inventory/ingredients/{stock.tea}/levels",
        {"outlet": stock.kit.outlet, "reorder_level": "600", "critical_level": "100"},
        format="json",
    )
    owner.put(
        f"/api/v1/inventory/ingredients/{stock.chili}/levels",
        {"outlet": stock.kit.outlet, "reorder_level": "500", "critical_level": "250"},
        format="json",
    )
    rows = owner.get(
        "/api/v1/inventory/stock/", {"outlet": stock.kit.outlet, "status": "low"}
    ).json()["results"]
    assert {r["name"]: r["stock_status"] for r in rows} == {"T Chili": "CRITICAL", "T Tea": "LOW"}
    paneer = owner.get(
        "/api/v1/inventory/stock/", {"outlet": stock.kit.outlet, "search": "paneer"}
    ).json()["results"][0]
    assert (paneer["on_hand"], paneer["value"]) == ("1000.000", "400.00")
    summary = owner.get("/api/v1/inventory/stock/summary", {"outlet": stock.kit.outlet}).json()
    assert summary["stock_value"] == "1310.00"  # 400 + 250 + 40 + 120 + 500 (curd: 0)
    assert (summary["low"], summary["critical"], summary["negative"]) == (1, 1, 0)
    ledger_page = owner.get(
        "/api/v1/inventory/movements/", {"outlet": stock.kit.outlet, "type": "OPENING"}
    ).json()
    assert len(ledger_page["results"]) == 5
    assert "next" in ledger_page and "count" not in ledger_page  # cursor pagination
    missing = owner.get("/api/v1/inventory/stock/")
    assert missing.status_code == 400


def test_low_stock_digest_once_a_day(stock, settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    from apps.tenant.inventory.tasks import send_outlet_digest

    stock.kit.env.login(Role.OWNER).put(
        f"/api/v1/inventory/ingredients/{stock.tea}/levels",
        {"outlet": stock.kit.outlet, "reorder_level": "600", "critical_level": "0"},
        format="json",
    )
    tz = ZoneInfo("Asia/Kolkata")
    early = datetime.combine(datetime.now(tz).date(), time(21, 0), tz)
    late = datetime.combine(datetime.now(tz).date(), time(22, 45), tz)

    def run() -> list[bool]:
        main = Outlet.objects.get(code="MAIN")
        return [
            send_outlet_digest(stock.kit.env.tenant, main, early),
            send_outlet_digest(stock.kit.env.tenant, main, late),
            send_outlet_digest(stock.kit.env.tenant, main, late),
        ]

    assert in_tenant(stock.kit.env, run) == [False, True, False]
    [message] = mail.outbox
    assert "T Tea" in message.body
    to = set(message.to)
    env = stock.kit.env
    assert {
        env.users[Role.OWNER].email,
        env.users[Role.MANAGER].email,
        env.users[Role.INVENTORY].email,
    } <= to
    assert env.users[Role.CASHIER].email not in to
    assert in_tenant(env, lambda: StockDigestLog.objects.get().flagged) == 1


def test_check_stock_ledger_command(stock, capsys):
    from django.core.management import call_command

    call_command("check_stock_ledger", "--slug", "desirasoi")
    assert "desirasoi: ok" in capsys.readouterr().out


# --- The scripted day (§12 "Done when") -----------------------------------------------------


def test_scripted_day_balances_equal_the_ledger_and_hand_value(stock):
    """Orders, cancels, a void with food made, wastage and a receipt: every balance
    equals the sum of its movements, and the stock value matches a hand calculation."""
    owner = stock.kit.env.login(Role.OWNER)
    made = []
    for n in range(40):
        lines = [{"menu_item": stock.kit.chai, "quantity": "2"}]
        if n % 3 == 0:
            lines.append({"menu_item": stock.kit.naan, "quantity": "3"})
        made.append(placed(owner, stock.kit, *lines, table=None, order_type="TAKEAWAY"))
    for order in made[:5]:  # 5 cancelled, food not made
        assert act(owner, order, "cancel", {"reason": "x"}).status_code == 200
    ticket_to(owner, tickets(owner, made[5])[0], "PREPARING")
    assert act(owner, made[5], "void", {"reason": "y", "food_made": True}).status_code == 200
    waste = {
        "outlet": stock.kit.outlet,
        "ingredient": stock.milk,
        "quantity": "100",
        "reason": "SPOILED",
    }
    # Milk is at -5000 ml now: you can't waste what you don't have.
    assert err(post(owner, "wastage/", waste))["code"] == "insufficient_stock"
    assert (
        post(
            owner,
            "receipts/",
            {
                "outlet": stock.kit.outlet,
                "supplier_name": "Dairy",
                "lines": [{"ingredient": stock.milk, "quantity": "10", "uom": "l", "rate": "70"}],
            },
        ).status_code
        == 201
    )
    assert post(owner, "wastage/", waste).status_code == 201
    # milk: 2000 - 35 orders x 200 - 100 wasted + 10000 = 4900 (5 cancels returned)
    assert bal(stock, stock.milk) == D("4900")
    # flour: orders 0,3,...,39 (14) x 150 g, minus cancelled 0 and 3 -> 12 x 150
    assert bal(stock, stock.flour) == D("3200")
    assert reconciled(stock)
    # Hand value of milk: before the receipt -2600 ml at 0.06; receipt from negative:
    # avg = 0.07, so 4900 x 0.07 = 343.00
    assert avg(stock, stock.milk) == D("0.070000")
    summary = owner.get("/api/v1/inventory/stock/summary", {"outlet": stock.kit.outlet}).json()
    tea = D("500") - 35 * 2 * 5
    expected = (
        D("4900") * D("0.07")
        + D("3200") * D("0.05")
        + D("1000") * D("0.40")
        + D("200") * D("0.20")
        + tea * D("1")
    )
    assert D(summary["stock_value"]) == expected.quantize(D("0.01"))


def test_consumption_helpers_ignore_unsent_lines(stock):
    """Cancelling a line that never reached the kitchen posts nothing."""
    owner = stock.kit.env.login(Role.OWNER)
    order = new_order(owner, stock.kit).json()
    order = add(owner, order, {"menu_item": stock.kit.chai}).json()
    assert act(owner, order, "cancel", {}).status_code == 200
    assert not moves(stock, movement_type=MovementType.SALE_CONSUMPTION)
    assert not moves(stock, movement_type=MovementType.CONSUMPTION_REVERSAL)
    assert consumption.READY == "READY"


def test_lassi_variant_kit_ids_exist(stock):
    assert in_tenant(
        stock.kit.env, lambda: MenuItemVariant.objects.filter(public_id=stock.kit.large).exists()
    )
