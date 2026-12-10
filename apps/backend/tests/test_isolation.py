"""Tenant isolation: release blockers ISO-1, ISO-3, ISO-5, ISO-6, ISO-8 (PRD §20.1).

Each test has two real tenants, desirasoi (A) and testcafe (B), with data, and attacks
B from A's side. Orders don't exist yet (Sprint 3), so ISO-1 uses every kind of object
that does: outlets, members and audit events. Later sprints add their objects here.
"""

import uuid

import pytest
from django.db import connection
from django_tenants.utils import tenant_context
from rest_framework.test import APIClient

from apps.shared.identity.models import Role, TenantMembership
from apps.tenant.audit.models import TenantAuditEvent
from apps.tenant.outlets.models import Outlet
from tests.conftest import ADMIN_HOST, PASSWORD, PUBLIC_HOST

pytestmark = pytest.mark.django_db


def _b_ids(env_b):
    """public_ids of B's objects, as an attacker might have learned them."""
    with tenant_context(env_b.tenant):
        outlet = Outlet.objects.get(code="MAIN")
        event = TenantAuditEvent.objects.create(action="test.marker")
    connection.set_schema_to_public()  # type: ignore[attr-defined]  # django-tenants backend
    member = TenantMembership.objects.get(user=env_b.users[Role.MANAGER], tenant=env_b.tenant)
    return {
        "outlet": f"/api/v1/outlets/{outlet.public_id}/",
        "member": f"/api/v1/members/{member.public_id}/",
        "member_action": f"/api/v1/members/{member.public_id}/deactivate",
        "event": event.public_id,
    }


# --- ISO-1: B's objects by id, on A's host -> 404 -------------------------------------------


@pytest.mark.parametrize("kind", ["outlet", "member"])
def test_iso1_other_tenants_object_is_404(env_a, env_b, kind):
    ids = _b_ids(env_b)
    owner_a = env_a.login(Role.OWNER)  # Owner: holds every permission, so 404 isn't a 403
    response = owner_a.get(ids[kind])
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_iso1_other_tenants_member_cannot_be_changed(env_a, env_b):
    ids = _b_ids(env_b)
    owner_a = env_a.login(Role.OWNER)
    assert owner_a.post(ids["member_action"]).status_code == 404
    assert owner_a.patch(ids["member"], {"role": "CASHIER"}, format="json").status_code == 404
    membership = TenantMembership.objects.get(user=env_b.users[Role.MANAGER], tenant=env_b.tenant)
    assert (membership.status, membership.role) == ("ACTIVE", "MANAGER")


def test_iso1_lists_contain_only_own_tenant(env_a, env_b):
    ids = _b_ids(env_b)
    owner_a = env_a.login(Role.OWNER)
    outlets = owner_a.get("/api/v1/outlets/").json()["results"]
    assert {o["code"] for o in outlets} == {"MAIN", "CITY"}  # A's outlets only
    members = owner_a.get("/api/v1/members/?page_size=100").json()["results"]
    assert all(m["user"]["email"].endswith("@desirasoi.test") for m in members)
    events = owner_a.get("/api/v1/audit/events/?page_size=200").json()["results"]
    assert str(ids["event"]) not in {e["public_id"] for e in events}


def test_iso1_guessed_uuids_are_404(env_a):
    owner_a = env_a.login(Role.OWNER)
    for path in ["/api/v1/outlets/{}/", "/api/v1/members/{}/"]:
        assert owner_a.get(path.format(uuid.uuid4())).status_code == 404


# --- ISO-5: sessions and logins across tenants ----------------------------------------------


def test_iso5_session_cookie_replayed_on_other_tenant_is_401(env_a, env_b):
    """A's session cookie sent to B's host. (Browsers never do this: cookies are
    host-only. The test client shares one cookie jar, which models a stolen cookie.)"""
    client = env_a.login(Role.OWNER)
    response = client.get("/api/v1/auth/me", HTTP_HOST=env_b.host)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "session_tenant_mismatch"
    for path in ["/api/v1/outlets/", "/api/v1/members/", "/api/v1/audit/events/"]:
        assert client.get(path, HTTP_HOST=env_b.host).status_code == 401
    # ...and the session still works on its own tenant.
    assert client.get("/api/v1/auth/me").status_code == 200


def test_iso5_user_without_membership_cannot_log_in(env_a, env_b):
    response = APIClient(HTTP_HOST=env_b.host).post(
        "/api/v1/auth/login",
        {"email": "manager@desirasoi.test", "password": PASSWORD},
        format="json",
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_credentials"


def test_iso5_member_of_both_tenants_has_separate_sessions(env_a, env_b):
    """T1: the same person logs in separately on each subdomain."""
    TenantMembership.objects.create(
        user=env_a.users[Role.MANAGER], tenant=env_b.tenant, role=Role.ADMIN, status="ACTIVE"
    )
    on_a = env_a.login(Role.MANAGER)
    assert on_a.get("/api/v1/auth/me", HTTP_HOST=env_b.host).status_code == 401
    on_b = APIClient(HTTP_HOST=env_b.host)
    on_b.post(
        "/api/v1/auth/login",
        {"email": "manager@desirasoi.test", "password": PASSWORD},
        format="json",
    )
    assert on_b.get("/api/v1/auth/me").json()["role"] == "ADMIN"
    assert on_a.get("/api/v1/auth/me").json()["role"] == "MANAGER"


# --- ISO-6: restaurant users and the Superadmin API ------------------------------------------


@pytest.mark.parametrize("role", Role.values)
@pytest.mark.parametrize("host", ["desirasoi.localhost", PUBLIC_HOST, ADMIN_HOST, "www.localhost"])
def test_iso6_restaurant_users_never_reach_superadmin(env_a, role, host):
    client = env_a.login(role)
    for method, path in [
        ("get", "/api/v1/superadmin/tenants/"),
        ("get", "/api/v1/superadmin/tenants/desirasoi/"),
        ("post", "/api/v1/superadmin/tenants/desirasoi/suspend"),
    ]:
        response = getattr(client, method)(path, HTTP_HOST=host)
        assert response.status_code in (401, 403, 404), (host, path, response.status_code)
    assert env_a.tenant.__class__.objects.get(slug="desirasoi").status == "ACTIVE"


# --- ISO-3 / ISO-8: inventory (Sprint 5) -----------------------------------------------------


def _stocked(env, outlet_code, name="Iso rice"):
    """An ingredient with 1 kg at ``outlet_code`` (opening stock), plus a goods receipt,
    a wastage record and an open count there. Returns their public ids as strings."""
    from decimal import Decimal

    from apps.tenant.inventory import services
    from apps.tenant.inventory.models import Ingredient, UnitOfMeasure

    with tenant_context(env.tenant):
        g = UnitOfMeasure.objects.get(code="g")
        outlet = Outlet.objects.get(code=outlet_code)
        ingredient, _ = Ingredient.objects.get_or_create(name=name, defaults={"base_uom": g})
        line = services.StockLineInput(ingredient, Decimal("1000"), g, Decimal("0.1"))
        (movement,), _ = services.post_opening_stock(None, outlet, [line])
        receipt = services.create_receipt(None, outlet, {"supplier_name": "Iso mandi"}, [line])
        services.record_wastage(
            None,
            outlet,
            services.StockLineInput(ingredient, Decimal("5"), g),
            reason="SPOILED",
            note="",
            approved=services.Approved(ok=True),
        )
        count = services.start_count(None, outlet, ingredients=[ingredient])
        ids = {
            "outlet": str(outlet.public_id),
            "ingredient": str(ingredient.public_id),
            "movement": str(movement.public_id),
            "receipt": str(receipt.public_id),
            "count": str(count.public_id),
        }
    connection.set_schema_to_public()  # type: ignore[attr-defined]
    return ids


def _on_hand(env, outlet_code, ingredient_id):
    from apps.tenant.inventory.models import StockBalance

    with tenant_context(env.tenant):
        quantity = StockBalance.objects.get(
            outlet__code=outlet_code, ingredient__public_id=ingredient_id
        ).quantity
    connection.set_schema_to_public()  # type: ignore[attr-defined]
    return quantity


INV = "/api/v1/inventory"


def test_iso3_other_tenants_inventory_is_404(env_a, env_b):
    b = _stocked(env_b, "MAIN")
    before = _on_hand(env_b, "MAIN", b["ingredient"])
    owner_a = env_a.login(Role.OWNER)
    for path in [
        f"{INV}/ingredients/{b['ingredient']}/",
        f"{INV}/receipts/{b['receipt']}/",
        f"{INV}/counts/{b['count']}/",
    ]:
        response = owner_a.get(path)
        assert response.status_code == 404, path
        assert response.json()["error"]["code"] == "not_found"
    edits = [
        ("patch", f"{INV}/ingredients/{b['ingredient']}/", {"version": 1, "name": "Mine"}),
        (
            "put",
            f"{INV}/ingredients/{b['ingredient']}/levels",
            {"outlet": b["outlet"], "reorder_level": "1", "critical_level": "0"},
        ),
        ("post", f"{INV}/counts/{b['count']}/entries", {"entries": []}),
        ("post", f"{INV}/counts/{b['count']}/cancel", None),
    ]
    for method, path, body in edits:
        response = getattr(owner_a, method)(path, body, format="json")
        assert response.status_code in (400, 404), (path, response.status_code)
        if response.status_code == 400:  # the body was checked first; still nothing found
            assert response.json()["error"]["code"] == "validation_error"
    # B's ingredient id in A's own outlet: it doesn't exist here.
    a_main = str(env_a.outlets["MAIN"].public_id)
    for path, body in [
        (
            f"{INV}/adjustments/",
            {
                "outlet": a_main,
                "ingredient": b["ingredient"],
                "direction": "OUT",
                "quantity": "500",
                "reason": "Steal",
            },
        ),
        (
            f"{INV}/wastage/",
            {"outlet": a_main, "ingredient": b["ingredient"], "quantity": "5", "reason": "OTHER"},
        ),
    ]:
        response = owner_a.post(path, body, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
        assert response.status_code == 400, response.content
        assert "ingredient" in response.json()["error"]["details"]["field_errors"]
    # B's outlet as the filter is unknown here; A's lists never show B's rows.
    assert owner_a.get(f"{INV}/stock/?outlet={b['outlet']}").status_code == 404
    moves = owner_a.get(f"{INV}/movements/?limit=200").json()["results"]
    assert b["movement"] not in {m["public_id"] for m in moves}
    names = {r["name"] for r in owner_a.get(f"{INV}/ingredients/?page_size=100").json()["results"]}
    assert "Iso rice" not in names
    assert _on_hand(env_b, "MAIN", b["ingredient"]) == before  # B's balance unchanged


def test_iso3_guessed_inventory_uuids_are_404(env_a):
    owner_a = env_a.login(Role.OWNER)
    for path in ["ingredients/{}/", "recipes/{}/", "receipts/{}/", "counts/{}/"]:
        assert owner_a.get(f"{INV}/" + path.format(uuid.uuid4())).status_code == 404


def test_iso8_manager_of_one_outlet_cannot_reach_another_outlets_stock(env_a):
    main = _stocked(env_a, "MAIN", "Iso main rice")
    city = _stocked(env_a, "CITY", "Iso city rice")
    before = _on_hand(env_a, "CITY", city["ingredient"])
    manager = env_a.login(Role.MANAGER)  # works at MAIN only

    def forbidden(response):
        assert response.status_code == 403, response.content
        assert response.json()["error"]["code"] == "outlet_forbidden"

    # Reads naming CITY: refused.
    for path in [
        f"{INV}/stock/?outlet={city['outlet']}",
        f"{INV}/stock/summary?outlet={city['outlet']}",
        f"{INV}/movements/?outlet={city['outlet']}",
        f"{INV}/recipe-coverage?outlet={city['outlet']}",
        f"{INV}/receipts/{city['receipt']}/",
        f"{INV}/counts/{city['count']}/",
    ]:
        forbidden(manager.get(path))
    # Unfiltered lists: CITY's rows are filtered out, MAIN's are there.
    moves = {m["public_id"] for m in manager.get(f"{INV}/movements/?limit=200").json()["results"]}
    assert main["movement"] in moves and city["movement"] not in moves
    for kind in ["receipts", "wastage", "counts"]:
        rows = manager.get(f"{INV}/{kind}/?page_size=100").json()["results"]
        assert rows and {r["outlet"] for r in rows} == {main["outlet"]}, kind
    # Writes at CITY: refused, and CITY's stock is untouched.
    key = {"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4())}
    line = {"ingredient": city["ingredient"], "quantity": "5", "uom": "g"}
    forbidden(
        manager.post(
            f"{INV}/wastage/",
            {"outlet": city["outlet"], **line, "reason": "SPOILED"},
            format="json",
            **key,
        )
    )
    forbidden(
        manager.post(
            f"{INV}/receipts/",
            {"outlet": city["outlet"], "supplier_name": "X", "lines": [line]},
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
    )
    forbidden(
        manager.post(
            f"{INV}/adjustments/",
            {"outlet": city["outlet"], **line, "direction": "OUT", "reason": "Moved"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
    )
    forbidden(
        manager.post(
            f"{INV}/counts/{city['count']}/post",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
    )
    forbidden(manager.post(f"{INV}/counts/{city['count']}/cancel"))
    forbidden(manager.post(f"{INV}/counts/", {"outlet": city["outlet"]}, format="json"))
    assert _on_hand(env_a, "CITY", city["ingredient"]) == before
