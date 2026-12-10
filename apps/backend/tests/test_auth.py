"""Sign-in, sessions and passwords (build plan Sprint 1.3; PRD AUTH-01...10; T10, T12)."""

import re
import time
from datetime import timedelta

import pytest
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from rest_framework.test import APIClient

from apps.shared.identity.models import TenantMembership, User, UserSession
from apps.shared.identity.session_store import AUTH_AT_KEY, TENANT_SESSION_KEY
from apps.tenant.audit.models import TenantAuditEvent
from tests.conftest import PASSWORD, PUBLIC_HOST

pytestmark = pytest.mark.django_db


def _login(client, email, password=PASSWORD):
    return client.post("/api/v1/auth/login", {"email": email, "password": password}, format="json")


def _audit(env, action):
    from django_tenants.utils import tenant_context

    with tenant_context(env.tenant):
        return list(TenantAuditEvent.objects.filter(action=action).order_by("id"))


def test_login_returns_me_and_binds_session_to_tenant(env_a):
    client = env_a.client()
    response = _login(client, "  CASHIER@DesiRasoi.test ")  # T12: trimmed, case-insensitive
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["role"] == "CASHIER"
    assert "billing.settle" in body["permissions"]
    assert "billing.void" not in body["permissions"]
    assert [o["code"] for o in body["outlets"]] == ["MAIN"]

    session = UserSession.objects.get(user_id=env_a.users["CASHIER"].pk)
    assert session.tenant_schema == "desirasoi"
    assert session.get_decoded()[TENANT_SESSION_KEY] == "desirasoi"
    assert client.get("/api/v1/auth/me").json()["user"]["email"] == "cashier@desirasoi.test"
    [event] = _audit(env_a, "auth.login")
    assert (event.actor_user_id, event.actor_role) == (env_a.users["CASHIER"].pk, "CASHIER")


@pytest.mark.parametrize(
    ("email", "password"),
    [
        ("cashier@desirasoi.test", "wrong-password-123"),  # wrong password
        ("nobody@desirasoi.test", PASSWORD),  # unknown email
        ("cashier@testcafe.test", PASSWORD),  # right password, member of another tenant
    ],
)
def test_failed_logins_all_look_the_same(env_a, env_b, email, password):
    """AUTH-04 and no account enumeration: one answer for every failure."""
    response = _login(env_a.client(), email, password)
    assert response.status_code == 400
    error = response.json()["error"]
    assert (error["code"], error["message"]) == (
        "invalid_credentials",
        "Email or password is wrong.",
    )
    assert len(_audit(env_a, "auth.login_failed")) == 1


def test_deactivated_member_cannot_log_in(env_a):
    m = env_a.membership("WAITER")
    m.status = TenantMembership.Status.SUSPENDED
    m.save()
    assert _login(env_a.client(), "waiter@desirasoi.test").status_code == 400


def test_lockout_after_five_failures(env_a):
    """AUTH-09: 5 failures in 15 minutes -> locked, even with the right password."""
    client = env_a.client()
    for _ in range(5):
        assert _login(client, "manager@desirasoi.test", "nope-nope-nope").status_code == 400
    response = _login(client, "manager@desirasoi.test")
    assert response.status_code == 429
    assert int(response["Retry-After"]) > 0
    assert response.json()["error"]["code"] == "throttled"
    assert len(_audit(env_a, "auth.login_locked")) == 1


def test_login_requires_csrf(env_a):
    """AUTH-07: login is anonymous, so the view checks CSRF itself."""
    client = APIClient(HTTP_HOST=env_a.host, enforce_csrf_checks=True)
    refused = _login(client, "cashier@desirasoi.test")
    assert refused.status_code == 403
    assert refused.json()["error"]["details"] == {"reason": "csrf"}

    token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/login",
        {"email": "cashier@desirasoi.test", "password": PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 200, response.content


def test_logout_deletes_the_session(env_a):
    client = env_a.login("CASHIER")
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert not UserSession.objects.filter(user_id=env_a.users["CASHIER"].pk).exists()
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.post("/api/v1/auth/logout").status_code == 204  # idempotent
    assert len(_audit(env_a, "auth.logout")) == 1


def test_me_without_login_is_401(env_a):
    response = env_a.client().get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


def test_absolute_timeout(env_a, settings):
    """AUTH-10: however active, a session ends SESSION_ABSOLUTE_TIMEOUT_SECONDS after login."""
    client = env_a.login("CASHIER")
    session = UserSession.objects.get(user_id=env_a.users["CASHIER"].pk)
    store = session.get_session_store_class()(session.session_key)
    store[AUTH_AT_KEY] = int(time.time()) - settings.SESSION_ABSOLUTE_TIMEOUT_SECONDS - 1
    store.save()
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert "expired" in response.json()["error"]["message"]


def test_idle_expiry_is_extended_by_activity(env_a, settings):
    """AUTH-10 idle timeout: activity moves the expiry forward (at most every 5 min)."""
    client = env_a.login("CASHIER")
    session = UserSession.objects.get(user_id=env_a.users["CASHIER"].pk)
    store = session.get_session_store_class()(session.session_key)
    store["_seen_at"] = int(time.time()) - settings.SESSION_ACTIVITY_REFRESH_SECONDS - 1
    store.save()
    UserSession.objects.filter(pk=session.pk).update(
        expire_date=session.expire_date - timedelta(hours=1)
    )
    client.get("/api/v1/auth/me")
    refreshed = UserSession.objects.get(pk=session.pk)
    assert refreshed.expire_date > session.expire_date - timedelta(minutes=1)


# --- Password reset (AUTH-03, T10) ----------------------------------------------------------


def _reset_link():
    [message] = mail.outbox
    match = re.search(r"uid=([0-9a-f-]+)&token=([\w-]+)", str(message.body))
    assert match, message.body
    return match.group(1), match.group(2)


def test_password_reset_flow_ends_all_sessions(env_a, env_b):
    owner_a = env_a.login("CASHIER")
    client = env_a.client()
    response = client.post(
        "/api/v1/auth/password/reset", {"email": "cashier@desirasoi.test"}, format="json"
    )
    assert response.status_code == 202
    uid, token = _reset_link()
    assert "desirasoi.localhost/reset-password" in mail.outbox[0].body

    confirm = client.post(
        "/api/v1/auth/password/reset/confirm",
        {"uid": uid, "token": token, "new_password": "brand-new-password-42"},
        format="json",
    )
    assert confirm.status_code == 204, confirm.content
    assert owner_a.get("/api/v1/auth/me").status_code == 401  # all sessions ended
    assert _login(client, "cashier@desirasoi.test", "brand-new-password-42").status_code == 200

    again = client.post(
        "/api/v1/auth/password/reset/confirm",
        {"uid": uid, "token": token, "new_password": "another-password-42"},
        format="json",
    )
    assert again.status_code == 400  # T10: single use
    assert again.json()["error"]["details"]["field_errors"]["token"]


def test_reset_link_expires_after_30_minutes(env_a, monkeypatch):
    env_a.client().post(
        "/api/v1/auth/password/reset", {"email": "cashier@desirasoi.test"}, format="json"
    )
    uid, token = _reset_link()
    later = default_token_generator._now() + timedelta(minutes=31)
    monkeypatch.setattr(default_token_generator, "_now", lambda: later)
    response = env_a.client().post(
        "/api/v1/auth/password/reset/confirm",
        {"uid": uid, "token": token, "new_password": "brand-new-password-42"},
        format="json",
    )
    assert response.status_code == 400


def test_reset_for_unknown_or_foreign_email_sends_nothing(env_a, env_b):
    for email in ["nobody@desirasoi.test", "cashier@testcafe.test"]:
        response = env_a.client().post(
            "/api/v1/auth/password/reset", {"email": email}, format="json"
        )
        assert response.status_code == 202  # same answer as for a real member
    assert mail.outbox == []


def test_weak_new_password_is_rejected(env_a):
    env_a.client().post(
        "/api/v1/auth/password/reset", {"email": "cashier@desirasoi.test"}, format="json"
    )
    uid, token = _reset_link()
    response = env_a.client().post(
        "/api/v1/auth/password/reset/confirm",
        {"uid": uid, "token": token, "new_password": "12345"},
        format="json",
    )
    assert response.status_code == 400
    assert "new_password" in response.json()["error"]["details"]["field_errors"]


def test_password_change_keeps_this_session_only(env_a):
    here = env_a.login("CASHIER")
    elsewhere = env_a.login("CASHIER")
    response = here.post(
        "/api/v1/auth/password/change",
        {"current_password": PASSWORD, "new_password": "brand-new-password-42"},
        format="json",
    )
    assert response.status_code == 204, response.content
    assert here.get("/api/v1/auth/me").status_code == 200
    assert elsewhere.get("/api/v1/auth/me").status_code == 401
    wrong = here.post(
        "/api/v1/auth/password/change",
        {"current_password": "not-it-at-all", "new_password": "x-another-password-1"},
        format="json",
    )
    assert "current_password" in wrong.json()["error"]["details"]["field_errors"]


def test_passwords_are_hashed_with_argon2_by_default(settings):
    """AUTH-02. (Tests swap in a fast hasher; this checks the real setting.)"""
    from config.settings import base

    assert base.PASSWORD_HASHERS[0].endswith("Argon2PasswordHasher")


# --- Public hosts ---------------------------------------------------------------------------


def test_no_login_on_the_apex_host(env_a):
    response = _login(APIClient(HTTP_HOST=PUBLIC_HOST), "owner@desirasoi.test")
    assert response.status_code == 404


def test_superadmin_cannot_log_in_on_a_tenant_host(env_a):
    """AUTH-01: superadmin logs in on admin.<domain> only; no tenant membership here."""
    User.objects.create_superuser("root@platform.test", PASSWORD)
    assert _login(env_a.client(), "root@platform.test").status_code == 400
