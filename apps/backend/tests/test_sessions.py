"""Session store and tenant-aware background work (ADR 0003; PRD §16.3)."""

from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.shared.identity.models import Role, UserSession
from apps.shared.identity.sessions import revoke_sessions, revoke_tenant_sessions
from apps.shared.identity.tasks import clear_expired_sessions
from apps.shared.tenancy.models import Client
from common.tenant_tasks import tenant_scope

pytestmark = pytest.mark.django_db


def test_revoke_by_user_and_tenant(env_a, env_b):
    from apps.shared.identity.models import TenantMembership

    user = env_a.users[Role.MANAGER]
    TenantMembership.objects.create(
        user=user, tenant=env_b.tenant, role=Role.ADMIN, status="ACTIVE"
    )
    env_a.login(Role.MANAGER)
    from rest_framework.test import APIClient

    APIClient(HTTP_HOST=env_b.host).post(
        "/api/v1/auth/login",
        {"email": user.email, "password": "correct-horse-battery-9"},
        format="json",
    )
    assert UserSession.objects.filter(user_id=user.pk).count() == 2
    assert revoke_sessions(user.pk, tenant_schema="desirasoi") == 1
    assert list(
        UserSession.objects.filter(user_id=user.pk).values_list("tenant_schema", flat=True)
    ) == ["testcafe"]
    assert revoke_tenant_sessions("testcafe") == 1


def test_clear_expired_sessions_task(env_a):
    env_a.login(Role.CASHIER)
    env_a.login(Role.WAITER)
    UserSession.objects.filter(user_id=env_a.users[Role.CASHIER].pk).update(
        expire_date=timezone.now() - timedelta(seconds=1)
    )
    assert clear_expired_sessions.delay().get() == 1
    assert UserSession.objects.filter(user_id=env_a.users[Role.WAITER].pk).exists()


def test_tenant_scope_switches_and_always_restores(tenants):
    from apps.tenant.outlets.models import Outlet

    with tenant_scope("testcafe"):
        assert connection.schema_name == "testcafe"  # type: ignore[attr-defined]
        assert list(Outlet.objects.values_list("code", flat=True)) == ["MAIN"]
    assert connection.schema_name == "public"  # type: ignore[attr-defined]
    with pytest.raises(RuntimeError), tenant_scope("desirasoi"):
        raise RuntimeError("task crashed")
    assert connection.schema_name == "public"  # type: ignore[attr-defined]  # ISO-7


def test_tenant_scope_refuses_unknown_or_inactive_tenants(tenants):
    with pytest.raises(Client.DoesNotExist), tenant_scope("nope"):
        pass
    Client.objects.filter(slug="testcafe").update(status="SUSPENDED")
    with pytest.raises(Client.DoesNotExist), tenant_scope("testcafe"):
        pass
