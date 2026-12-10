"""Members, outlet scoping and revocation (build plan §3, §5 edge cases T2, T3, T8, T9)."""

import pytest
from django.core import mail
from django_tenants.utils import tenant_context

from apps.shared.identity.models import Role, TenantMembership, User
from apps.tenant.access.models import OutletAccess
from apps.tenant.audit.models import TenantAuditEvent

pytestmark = pytest.mark.django_db


def _mid(env, role):
    return TenantMembership.objects.get(user=env.users[role], tenant=env.tenant).public_id


def _audit_actions(env):
    with tenant_context(env.tenant):
        return list(TenantAuditEvent.objects.order_by("id").values_list("action", flat=True))


# --- Outlet scoping (PRD §8.4 layer 3) -------------------------------------------------------


def test_manager_sees_only_assigned_outlets(env_a):
    manager = env_a.login(Role.MANAGER)  # assigned to MAIN only
    outlets = manager.get("/api/v1/outlets/").json()["results"]
    assert [o["code"] for o in outlets] == ["MAIN"]
    city = env_a.outlets["CITY"].public_id
    response = manager.get(f"/api/v1/outlets/{city}/")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "outlet_forbidden"


def test_owner_sees_every_outlet(env_a):
    outlets = env_a.login(Role.OWNER).get("/api/v1/outlets/").json()["results"]
    assert {o["code"] for o in outlets} == {"MAIN", "CITY"}


def test_removing_an_outlet_takes_effect_on_next_request(env_a):
    """T8: no new login needed; the user just loses access."""
    manager = env_a.login(Role.MANAGER)
    owner = env_a.login(Role.OWNER)
    city = str(env_a.outlets["CITY"].public_id)
    owner.patch(
        f"/api/v1/members/{_mid(env_a, Role.MANAGER)}/", {"outlet_ids": [city]}, format="json"
    )
    assert [o["code"] for o in manager.get("/api/v1/outlets/").json()["results"]] == ["CITY"]
    assert "member.outlets_changed" in _audit_actions(env_a)


def test_approvers_list_respects_outlet_and_pin(env_a):
    owner = env_a.login(Role.OWNER)
    manager = env_a.login(Role.MANAGER)
    from tests.conftest import PASSWORD

    manager.put("/api/v1/auth/pin", {"current_password": PASSWORD, "pin": "2468"}, format="json")
    main, city = env_a.outlets["MAIN"].public_id, env_a.outlets["CITY"].public_id
    names = lambda outlet: [  # noqa: E731
        a["full_name"]
        for a in owner.get(
            f"/api/v1/approvals/approvers?permission=billing.void&outlet={outlet}"
        ).json()["results"]
    ]
    assert names(main) == ["Manager Person"]  # owner has no PIN yet; manager does
    assert names(city) == []  # manager isn't assigned to CITY
    bad = owner.get(f"/api/v1/approvals/approvers?permission=nope&outlet={main}")
    assert bad.status_code == 400


# --- Adding people -------------------------------------------------------------------------


def test_admin_adds_a_cashier_who_gets_a_set_password_email(env_a):
    admin = env_a.login(Role.ADMIN)
    response = admin.post(
        "/api/v1/members/",
        {
            "email": " New.Cashier@DesiRasoi.test ",
            "full_name": "New Cashier",
            "role": "CASHIER",
            "outlet_ids": [str(env_a.outlets["CITY"].public_id)],
        },
        format="json",
    )
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["user"]["email"] == "new.cashier@desirasoi.test"
    assert [o["code"] for o in body["outlets"]] == ["CITY"]
    assert len(mail.outbox) == 1 and "set your password" in mail.outbox[0].subject.lower()
    assert "member.added" in _audit_actions(env_a)


def test_existing_user_from_another_tenant_is_linked(env_a, env_b):
    """T1: no second account; no email (they already have a password)."""
    owner = env_a.login(Role.OWNER)
    response = owner.post(
        "/api/v1/members/",
        {"email": "cashier@testcafe.test", "full_name": "x", "role": "ADMIN"},
        format="json",
    )
    assert response.status_code == 201, response.content
    assert User.objects.filter(email="cashier@testcafe.test").count() == 1
    assert mail.outbox == []


def test_scoped_role_needs_an_outlet_and_duplicates_are_refused(env_a):
    owner = env_a.login(Role.OWNER)
    no_outlet = owner.post(
        "/api/v1/members/",
        {"email": "x@desirasoi.test", "full_name": "X", "role": "WAITER"},
        format="json",
    )
    assert "outlet_ids" in no_outlet.json()["error"]["details"]["field_errors"]
    dup = owner.post(
        "/api/v1/members/",
        {"email": "waiter@desirasoi.test", "full_name": "X", "role": "ADMIN"},
        format="json",
    )
    assert "email" in dup.json()["error"]["details"]["field_errors"]


# --- Revocation (T2, T3) ----------------------------------------------------------------------


def test_deactivation_logs_the_person_out_at_once(env_a):
    """T2: their next request gets 401; they can't log back in; reactivation restores."""
    cashier = env_a.login(Role.CASHIER)
    owner = env_a.login(Role.OWNER)
    response = owner.post(f"/api/v1/members/{_mid(env_a, Role.CASHIER)}/deactivate")
    assert response.json()["status"] == "SUSPENDED"
    assert cashier.get("/api/v1/auth/me").status_code == 401
    assert (
        env_a.client()
        .post(
            "/api/v1/auth/login",
            {"email": "cashier@desirasoi.test", "password": "x"},
            format="json",
        )
        .status_code
        == 400
    )
    owner.post(f"/api/v1/members/{_mid(env_a, Role.CASHIER)}/reactivate")
    env_a.login(Role.CASHIER)
    assert {"member.deactivated", "member.reactivated"} <= set(_audit_actions(env_a))


def test_role_change_ends_sessions_and_new_login_has_new_rights(env_a):
    """T3."""
    waiter = env_a.login(Role.WAITER)
    owner = env_a.login(Role.OWNER)
    owner.patch(f"/api/v1/members/{_mid(env_a, Role.WAITER)}/", {"role": "MANAGER"}, format="json")
    assert waiter.get("/api/v1/auth/me").status_code == 401
    me = env_a.login(Role.WAITER).get("/api/v1/auth/me").json()
    assert me["role"] == "MANAGER" and "billing.void" in me["permissions"]
    with tenant_context(env_a.tenant):
        event = TenantAuditEvent.objects.get(action="member.role_changed")
    assert event.data == {"before": {"role": "WAITER"}, "after": {"role": "MANAGER"}}


def test_a_session_without_membership_is_ended(env_a):
    """Belt and braces for T2: even if a membership is switched off without the service,
    the next request is refused and the session removed."""
    cashier = env_a.login(Role.CASHIER)
    TenantMembership.objects.filter(public_id=_mid(env_a, Role.CASHIER)).update(status="SUSPENDED")
    assert cashier.get("/api/v1/outlets/").status_code == 401
    assert cashier.get("/api/v1/auth/me").status_code == 401


# --- Owner rules (T9; Admin "not Owner") ----------------------------------------------------


def test_last_owner_cannot_be_removed_or_demoted(env_a):
    owner = env_a.login(Role.OWNER)
    me = _mid(env_a, Role.OWNER)
    for call in [
        lambda: owner.post(f"/api/v1/members/{me}/deactivate"),
        lambda: owner.patch(f"/api/v1/members/{me}/", {"role": "ADMIN"}, format="json"),
    ]:
        response = call()
        assert response.status_code == 400
        assert "last active Owner" in str(response.json()["error"]["details"])


def test_second_owner_makes_demotion_possible(env_a):
    owner = env_a.login(Role.OWNER)
    owner.patch(f"/api/v1/members/{_mid(env_a, Role.ADMIN)}/", {"role": "OWNER"}, format="json")
    response = owner.patch(
        f"/api/v1/members/{_mid(env_a, Role.OWNER)}/", {"role": "ADMIN"}, format="json"
    )
    assert response.status_code == 200, response.content


def test_admin_cannot_touch_owners(env_a):
    admin = env_a.login(Role.ADMIN)
    owner_id = _mid(env_a, Role.OWNER)
    assert admin.post(f"/api/v1/members/{owner_id}/deactivate").status_code == 403
    assert (
        admin.patch(f"/api/v1/members/{owner_id}/", {"role": "CASHIER"}, format="json").status_code
        == 403
    )
    grant = admin.patch(
        f"/api/v1/members/{_mid(env_a, Role.CASHIER)}/", {"role": "OWNER"}, format="json"
    )
    assert grant.status_code == 403
    add = admin.post(
        "/api/v1/members/",
        {"email": "o2@desirasoi.test", "full_name": "O", "role": "OWNER"},
        format="json",
    )
    assert add.status_code == 403


def test_promoting_to_admin_clears_outlet_assignments(env_a):
    owner = env_a.login(Role.OWNER)
    response = owner.patch(
        f"/api/v1/members/{_mid(env_a, Role.CASHIER)}/", {"role": "ADMIN"}, format="json"
    )
    assert response.json()["all_outlets"] is True
    with tenant_context(env_a.tenant):
        assert not OutletAccess.objects.filter(user_id=env_a.users[Role.CASHIER].pk).exists()
