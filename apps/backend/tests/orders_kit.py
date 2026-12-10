"""Shared Sprint 3 test kit: a small menu, floor and stations in tenant A, and helpers
that call the orders API the way the POS does. The ``kit`` fixture is made available to
every test module by conftest.py."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, cast

import pytest

from apps.shared.identity.models import Role
from apps.tenant.audit.models import TenantAuditEvent
from apps.tenant.menu.models import (
    MenuCategory,
    MenuItem,
    MenuItemModifierGroup,
    MenuItemVariant,
    ModifierGroup,
    ModifierOption,
    OutletMenuItem,
)
from apps.tenant.outlets.models import Area, KitchenStation, RestaurantTable
from apps.tenant.restaurant.models import TaxCategory
from tests.conftest import PASSWORD, TenantEnv, in_tenant


@dataclass
class Kit:
    """Public ids of a small menu and floor in tenant A's MAIN outlet."""

    env: TenantEnv
    outlet: str
    city: str
    paneer: str  # Kitchen station, 250
    naan: str  # Kitchen station, 40
    chai: str  # Bar station, 30
    lassi: str  # variants Small 60 / Large 90
    small: str
    large: str
    spicy_group: str
    extra_spicy: str  # +10
    t1: str
    t2: str
    city_table: str
    kitchen: str
    bar: str


@pytest.fixture
def kit(env_a) -> Kit:
    def build() -> Kit:
        main, city = env_a.outlets["MAIN"], env_a.outlets["CITY"]
        tax = TaxCategory.objects.get(name="Restaurant service 5%")
        category = MenuCategory.objects.create(name="Test Mains")
        kitchen = KitchenStation.objects.get(outlet=main, is_default=True)
        bar = KitchenStation.objects.create(outlet=main, name="Bar", sort_order=5)

        def item(name: str, code: str, price: str) -> MenuItem:
            return MenuItem.objects.create(
                category=category, tax_category=tax, name=name, short_code=code, base_price=price
            )

        paneer = item("Paneer Tikka", "TPT", "250")
        naan = item("Butter Naan", "TBN", "40")
        chai = item("Masala Chai", "TMC", "30")
        OutletMenuItem.objects.create(outlet=main, item=chai, station=bar)
        lassi = item("Lassi", "TLS", "0")
        small = MenuItemVariant.objects.create(
            item=lassi, name="Small", price="60", is_default=True
        )
        large = MenuItemVariant.objects.create(item=lassi, name="Large", price="90")
        spice = ModifierGroup.objects.create(name="Test spice", min_select=0, max_select=1)
        extra = ModifierOption.objects.create(group=spice, name="Extra spicy", price_delta="10")
        MenuItemModifierGroup.objects.create(item=paneer, group=spice)
        area = Area.objects.create(outlet=main, name="Hall")
        t1 = RestaurantTable.objects.create(outlet=main, area=area, code="T1")
        t2 = RestaurantTable.objects.create(outlet=main, area=area, code="T2")
        ct = RestaurantTable.objects.create(outlet=city, code="C1")
        return Kit(
            env=env_a,
            outlet=str(main.public_id),
            city=str(city.public_id),
            paneer=str(paneer.public_id),
            naan=str(naan.public_id),
            chai=str(chai.public_id),
            lassi=str(lassi.public_id),
            small=str(small.public_id),
            large=str(large.public_id),
            spicy_group=str(spice.public_id),
            extra_spicy=str(extra.public_id),
            t1=str(t1.public_id),
            t2=str(t2.public_id),
            city_table=str(ct.public_id),
            kitchen=str(kitchen.public_id),
            bar=str(bar.public_id),
        )

    return cast(Kit, in_tenant(env_a, build))


def key() -> str:
    return uuid.uuid4().hex


def new_order(client, kit: Kit, **fields: Any):
    body = {"outlet": kit.outlet, "order_type": "DINE_IN", "table": kit.t1, **fields}
    if body.get("table") is None:
        body.pop("table")
    return client.post("/api/v1/orders/", body, format="json")


def add(client, order: dict, *lines: dict, version: int | None = None, idem: str | None = None):
    body: dict[str, Any] = {"add": list(lines)}
    body["version"] = order["version"] if version is None else version
    extra = {"HTTP_IDEMPOTENCY_KEY": idem} if idem else {}
    return client.post(f"/api/v1/orders/{order['public_id']}/items/", body, format="json", **extra)


def act(client, order: dict, action: str, body: dict | None = None, idem: str | None = "auto"):
    extra = {"HTTP_IDEMPOTENCY_KEY": key() if idem == "auto" else idem} if idem else {}
    return client.post(
        f"/api/v1/orders/{order['public_id']}/{action}", body or {}, format="json", **extra
    )


def placed(client, kit: Kit, *lines: dict, **fields: Any) -> dict:
    """A placed order with these lines (default: 1 paneer + 1 chai)."""
    order = new_order(client, kit, **fields)
    assert order.status_code == 201, order.content
    lines = lines or ({"menu_item": kit.paneer}, {"menu_item": kit.chai})
    order = add(client, order.json(), *lines)
    assert order.status_code == 200, order.content
    done = act(client, order.json(), "place", {"version": order.json()["version"]})
    assert done.status_code == 200, done.content
    return cast(dict, done.json())


def get(client, order: dict) -> dict:
    response = client.get(f"/api/v1/orders/{order['public_id']}/")
    assert response.status_code == 200, response.content
    return cast(dict, response.json())


def tickets(client, order: dict, status: str = "all") -> list[dict]:
    response = client.get(
        "/api/v1/kitchen/tickets/", {"order": order["public_id"], "status": status}
    )
    assert response.status_code == 200, response.content
    return cast(list[dict], response.json()["results"])


def ticket_to(client, ticket: dict, to: str):
    return client.post(
        f"/api/v1/kitchen/tickets/{ticket['public_id']}/status", {"status": to}, format="json"
    )


def set_pin(env: TenantEnv, role: str = Role.MANAGER, pin: str = "1357") -> dict:
    response = env.login(role).put(
        "/api/v1/auth/pin", {"current_password": PASSWORD, "pin": pin}, format="json"
    )
    assert response.status_code == 204, response.content
    return {"approver_id": str(env.users[role].public_id), "pin": pin}


def err(response) -> dict:
    return cast(dict, response.json()["error"])


def events(env: TenantEnv, action: str) -> list[TenantAuditEvent]:
    return cast(
        list[TenantAuditEvent],
        in_tenant(env, lambda: list(TenantAuditEvent.objects.filter(action=action))),
    )
