"""Audit logs (build plan Sprint 1.6; §5 "Audit is append-only"; §6.10; PRD §8.5)."""

import pytest
from django.db import DatabaseError, connection, transaction
from django_tenants.utils import tenant_context

from apps.shared.identity.models import Role
from apps.shared.platform_audit.models import SaaSAuditEvent
from apps.tenant.audit.models import TenantAuditEvent
from apps.tenant.audit.services import record_event
from common.append_only import REDACTED, AppendOnlyError, redact

pytestmark = pytest.mark.django_db


def test_redaction_of_sensitive_keys():
    assert redact(
        {"email": "a@b.c", "password": "x", "new_PIN": "1", "nested": [{"api_token": "t"}]}
    ) == {
        "email": "a@b.c",
        "password": REDACTED,
        "new_PIN": REDACTED,
        "nested": [{"api_token": REDACTED}],
    }


def test_record_event_redacts_and_stores(in_a):
    event = record_event(
        "test.thing",
        actor_user_id=7,
        before={"price": "10.00"},
        after={"price": "12.00", "pin": "1"},
    )
    assert event.data == {
        "before": {"price": "10.00"},
        "after": {"price": "12.00", "pin": REDACTED},
    }


@pytest.mark.parametrize("model", [TenantAuditEvent, SaaSAuditEvent])
def test_orm_refuses_to_change_or_delete(in_a, model):
    event = model.objects.create(action="test.thing")
    event.action = "edited"
    with pytest.raises(AppendOnlyError):
        event.save()
    with pytest.raises(AppendOnlyError):
        event.delete()
    with pytest.raises(AppendOnlyError):
        model.objects.filter(pk=event.pk).update(action="edited")
    with pytest.raises(AppendOnlyError):
        model.objects.filter(pk=event.pk).delete()


@pytest.mark.parametrize(
    ("table", "sql"),
    [
        ("audit_tenantauditevent", "UPDATE {t} SET action = 'edited'"),
        ("audit_tenantauditevent", "DELETE FROM {t}"),
        ("platform_audit_saasauditevent", "UPDATE {t} SET action = 'edited'"),
        ("platform_audit_saasauditevent", "DELETE FROM {t}"),
    ],
)
def test_database_trigger_refuses_raw_sql(in_a, table, sql):
    """Even code that bypasses Django can't rewrite history."""
    TenantAuditEvent.objects.create(action="test.thing")
    SaaSAuditEvent.objects.create(action="test.thing")
    with (
        pytest.raises(DatabaseError, match="append-only"),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute(sql.format(t=table))


def test_audit_endpoint_lists_newest_first_with_actor(env_a):
    owner = env_a.login(Role.OWNER)
    response = owner.get("/api/v1/audit/events/?action=auth.login")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"next", "previous", "results"}  # cursor pagination
    first = body["results"][0]
    assert first["actor"]["email"] == "owner@desirasoi.test"
    assert first["actor_role"] == "OWNER"
    assert first["created_at"].endswith("Z")  # API timestamps are UTC


def test_audit_endpoint_has_no_write_methods(env_a):
    owner = env_a.login(Role.OWNER)
    for method in ["post", "put", "patch", "delete"]:
        assert getattr(owner, method)("/api/v1/audit/events/").status_code == 405


def test_manager_sees_only_events_of_their_outlets(env_a, in_a):
    record_event("test.main", outlet_id=env_a.outlets["MAIN"].pk)
    record_event("test.city", outlet_id=env_a.outlets["CITY"].pk)
    record_event("test.none")
    manager = env_a.login(Role.MANAGER)
    owner = env_a.login(Role.OWNER)

    def seen(client):
        return {
            e["action"] for e in client.get("/api/v1/audit/events/?page_size=200").json()["results"]
        }

    assert {"test.main"} == {a for a in seen(manager) if a.startswith("test.")}
    assert {"test.main", "test.city", "test.none"} <= seen(owner)


def test_must_audit_actions_of_this_sprint_are_written(env_a):
    """Build plan §5 "Done when": login, role change (and later: price change, discount,
    void, refund, stock adjustment, settings change) each write an event."""
    owner = env_a.login(Role.OWNER)
    from apps.shared.identity.models import TenantMembership

    mid = TenantMembership.objects.get(user=env_a.users[Role.WAITER], tenant=env_a.tenant).public_id
    owner.patch(f"/api/v1/members/{mid}/", {"role": "CASHIER"}, format="json")
    owner.post("/api/v1/auth/logout")
    with tenant_context(env_a.tenant):
        actions = set(TenantAuditEvent.objects.values_list("action", flat=True))
    assert {"auth.login", "member.role_changed", "auth.logout"} <= actions
