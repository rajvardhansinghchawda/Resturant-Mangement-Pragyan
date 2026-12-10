"""Shared fixtures.

Two real tenants, ``desirasoi`` (A) and ``testcafe`` (B), are provisioned ONCE per test
session through the real provisioning service (schema, migrations, roles, outlet,
owner). Their schemas are committed, so they survive between tests; everything a test
writes is rolled back by pytest-django as usual.

``env_a`` / ``env_b`` add one user per role to a tenant (rolled back after each test):

    def test_x(env_a):
        client = env_a.login("CASHIER")          # logged-in APIClient on desirasoi.localhost
        client.get("/api/v1/outlets/")
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.utils import timezone
from django_tenants.utils import tenant_context
from rest_framework.test import APIClient

from apps.shared.identity.models import ALL_OUTLET_ROLES, Role, TenantMembership, User

PUBLIC_HOST = "localhost"
ADMIN_HOST = "admin.localhost"
PASSWORD = "correct-horse-battery-9"
TENANT_SLUGS = {"desirasoi": "Desi Rasoi", "testcafe": "Test Cafe"}


@pytest.fixture
def public_tenant(db):
    call_command("create_public_tenant", verbosity=0)
    from apps.shared.tenancy.models import Client

    return Client.objects.get(schema_name="public")


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture(autouse=True)
def _reset_schema():
    """Tenant middleware switches the connection schema; never let it leak between tests."""
    yield
    connection.set_schema_to_public()  # type: ignore[attr-defined]  # django-tenants backend


@pytest.fixture(autouse=True)
def _clear_cache():
    """Login lockout counters and throttles live in the cache (a test-only Redis db)."""
    cache.clear()
    yield


@pytest.fixture(autouse=True)
def _run_on_commit_at_once(monkeypatch):
    """Each test runs in a transaction that is rolled back, never committed, so
    ``transaction.on_commit`` callbacks (emails, queued provisioning) would never fire.
    Run them straight away instead; Celery is eager in tests, so the email lands in
    ``mail.outbox`` before the request returns."""
    from django.db import transaction

    monkeypatch.setattr(transaction, "on_commit", lambda func, using=None, robust=False: func())


@pytest.fixture(scope="session")
def tenants(django_db_setup, django_db_blocker):
    """desirasoi and testcafe, ACTIVE, each with an owner and a MAIN outlet. desirasoi
    also gets a second outlet, CITY, for outlet-scoping tests."""
    from apps.shared.tenancy import services
    from apps.shared.tenancy.models import Client
    from apps.tenant.outlets.models import Outlet

    with django_db_blocker.unblock():
        call_command("create_public_tenant", verbosity=0)
        result = {}
        for slug, name in TENANT_SLUGS.items():
            client = Client.objects.filter(slug=slug).first()
            if client is None:
                client = services.request_provisioning(
                    services.ProvisionRequest(
                        name=name,
                        slug=slug,
                        owner_email=f"owner@{slug}.test",
                        owner_name=f"{name} Owner",
                    ),
                    enqueue=False,
                )
                client = services.run_provisioning(client.schema_name, owner_password=PASSWORD)
            result[slug] = client
        with tenant_context(result["desirasoi"]):
            from apps.tenant.restaurant.services import ensure_outlet_setup

            city, _ = Outlet.objects.get_or_create(code="CITY", defaults={"name": "City Centre"})
            ensure_outlet_setup(city)  # settings, default station, invoice series
        connection.set_schema_to_public()  # type: ignore[attr-defined]
    return result


@dataclass
class TenantEnv:
    tenant: Any  # a tenancy Client
    host: str
    outlets: dict[str, Any] = field(default_factory=dict)  # code -> Outlet
    users: dict[str, User] = field(default_factory=dict)  # role -> User

    def client(self) -> APIClient:
        return APIClient(HTTP_HOST=self.host)

    def login(self, role: str, client: APIClient | None = None) -> APIClient:
        client = client or self.client()
        response = client.post(
            "/api/v1/auth/login",
            {"email": self.users[role].email, "password": PASSWORD},
            format="json",
        )
        assert response.status_code == 200, response.content
        return client

    def membership(self, role: str) -> TenantMembership:
        return TenantMembership.objects.get(user=self.users[role], tenant=self.tenant)


def make_member(tenant, role: str, email: str, outlets=()) -> User:
    """A user with an ACTIVE membership; non-Owner/Admin roles get the given outlets."""
    from apps.tenant.access.models import OutletAccess

    user = User.objects.create_user(email, PASSWORD, full_name=f"{role.title()} Person")
    TenantMembership.objects.create(
        user=user,
        tenant=tenant,
        role=role,
        status=TenantMembership.Status.ACTIVE,
        joined_at=timezone.now(),
    )
    if role not in ALL_OUTLET_ROLES:
        with tenant_context(tenant):
            for outlet in outlets:
                OutletAccess.objects.create(user_id=user.pk, outlet=outlet)
        connection.set_schema_to_public()  # type: ignore[attr-defined]
    return user


def _env(tenant) -> TenantEnv:
    from apps.tenant.outlets.models import Outlet

    with tenant_context(tenant):
        outlets = {o.code: o for o in Outlet.objects.all()}
    connection.set_schema_to_public()  # type: ignore[attr-defined]
    env = TenantEnv(tenant=tenant, host=f"{tenant.slug}.localhost", outlets=outlets)
    env.users[Role.OWNER] = User.objects.get(email=f"owner@{tenant.slug}.test")
    for role in Role.values:
        if role != Role.OWNER:
            env.users[role] = make_member(
                tenant, role, f"{role.lower()}@{tenant.slug}.test", outlets=[outlets["MAIN"]]
            )
    return env


@pytest.fixture
def env_a(db, tenants) -> TenantEnv:
    return _env(tenants["desirasoi"])


@pytest.fixture
def env_b(db, tenants) -> TenantEnv:
    return _env(tenants["testcafe"])


@pytest.fixture
def in_a(env_a):
    """env_a, with the connection on desirasoi's schema for ORM and service calls."""
    with tenant_context(env_a.tenant):
        yield env_a
    connection.set_schema_to_public()  # type: ignore[attr-defined]


def in_tenant(env: TenantEnv, fn):
    """Run ``fn()`` in env's schema and return to public (for ORM checks after API calls,
    which leave the connection on whatever schema the request used)."""
    with tenant_context(env.tenant):
        result = fn()
    connection.set_schema_to_public()  # type: ignore[attr-defined]
    return result


# Sprint 3: the orders test kit (menu, floor, stations) for test_orders, test_kitchen and
# test_idempotency. Imported last: it needs the helpers above.
from tests.orders_kit import kit  # noqa: E402, F401
