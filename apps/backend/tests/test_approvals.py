"""Manager PIN and the approval helper (build plan §3 "Approval flow", "Manager PIN
rules"; edge case T11). Service-level: the endpoints that use approvals (void, refund,
discount override) arrive in Sprints 3-5 and will call ``authorize`` exactly like this."""

from datetime import timedelta

import pytest
from django.db import connection
from django.test import RequestFactory
from django.utils import timezone
from django_tenants.utils import tenant_context
from rest_framework.exceptions import Throttled

from apps.shared.identity.models import Role
from apps.tenant.access.approvals import authorize
from apps.tenant.access.models import ManagerPin
from apps.tenant.audit.models import TenantAuditEvent
from common.errors import ApiError
from tests.conftest import PASSWORD

pytestmark = pytest.mark.django_db


@pytest.fixture
def ctx(env_a):
    """Run inside tenant A; give a manager (MAIN outlet) a PIN."""
    env_a.login(Role.MANAGER).put(
        "/api/v1/auth/pin", {"current_password": PASSWORD, "pin": "1357"}, format="json"
    )
    with tenant_context(env_a.tenant):
        yield env_a
    connection.set_schema_to_public()  # type: ignore[attr-defined]  # django-tenants backend


def _request(env, role):
    request = RequestFactory().post("/api/v1/x", HTTP_HOST=env.host)
    request.user = env.users[role]
    request.tenant = env.tenant  # type: ignore[attr-defined]  # set by TenantMainMiddleware in real requests
    return request


def _approval(env, pin="1357", role=Role.MANAGER):
    return {"approver_id": str(env.users[role].public_id), "pin": pin}


def _main(env):
    return env.outlets["MAIN"].pk


def test_holder_of_the_permission_needs_no_approval(ctx):
    result = authorize(_request(ctx, Role.MANAGER), "billing.void", outlet_id=_main(ctx))
    assert result.approver_user_id is None


def test_requester_with_pin_gets_approved(ctx):
    result = authorize(
        _request(ctx, Role.CASHIER), "billing.void", outlet_id=_main(ctx), approval=_approval(ctx)
    )
    assert result.actor_user_id == ctx.users[Role.CASHIER].pk
    assert result.approver_user_id == ctx.users[Role.MANAGER].pk


def test_requester_without_pin_is_told_approval_is_required(ctx):
    with pytest.raises(ApiError) as exc:
        authorize(_request(ctx, Role.CASHIER), "billing.void", outlet_id=_main(ctx))
    assert exc.value.code == "approval_required"
    assert exc.value.details["permission"] == "billing.void"


def test_role_without_request_permission_is_denied(ctx):
    """Kitchen staff can't even ask for a void (plan table: '—')."""
    with pytest.raises(ApiError) as exc:
        authorize(
            _request(ctx, Role.KITCHEN),
            "billing.void",
            outlet_id=_main(ctx),
            approval=_approval(ctx),
        )
    assert exc.value.code == "permission_denied"


def test_approver_must_hold_the_permission_for_that_outlet(ctx):
    city = ctx.outlets["CITY"].pk
    # The cashier works in MAIN only, so CITY is refused before any PIN check.
    with pytest.raises(ApiError) as exc:
        authorize(
            _request(ctx, Role.CASHIER), "billing.void", outlet_id=city, approval=_approval(ctx)
        )
    assert exc.value.code == "outlet_forbidden"
    # A waiter can't approve a void, whatever their PIN.
    ManagerPin.objects.create(user_id=ctx.users[Role.WAITER].pk, pin_hash="x")
    with pytest.raises(ApiError) as exc:
        authorize(
            _request(ctx, Role.CASHIER),
            "billing.void",
            outlet_id=_main(ctx),
            approval=_approval(ctx, role=Role.WAITER),
        )
    assert exc.value.details["reason"] == "approver_not_allowed"


def test_wrong_pin_counts_down_then_locks_and_is_audited(ctx):
    """T11: 5 wrong PINs in 10 minutes lock PIN approval for 15 minutes."""
    request = _request(ctx, Role.CASHIER)
    for attempts_left in [4, 3, 2, 1]:
        with pytest.raises(ApiError) as exc:
            authorize(
                request, "billing.void", outlet_id=_main(ctx), approval=_approval(ctx, "0000")
            )
        assert exc.value.details == {
            "permission": "billing.void",
            "reason": "invalid_pin",
            "attempts_left": attempts_left,
        }
    with pytest.raises(Throttled):
        authorize(request, "billing.void", outlet_id=_main(ctx), approval=_approval(ctx, "0000"))
    # Locked: even the right PIN is refused now.
    with pytest.raises(Throttled) as locked:
        authorize(request, "billing.void", outlet_id=_main(ctx), approval=_approval(ctx))
    assert 14 * 60 < locked.value.wait <= 15 * 60  # type: ignore[attr-defined]  # set in Throttled.__init__
    [event] = TenantAuditEvent.objects.filter(action="pin.locked")
    assert event.target_id == str(ctx.users[Role.MANAGER].pk)

    # After 15 minutes the PIN works again.
    ManagerPin.objects.filter(user_id=ctx.users[Role.MANAGER].pk).update(
        locked_until=timezone.now() - timedelta(seconds=1)
    )
    assert authorize(
        request, "billing.void", outlet_id=_main(ctx), approval=_approval(ctx)
    ).approver_user_id


def test_failures_outside_the_window_start_a_new_count(ctx):
    request = _request(ctx, Role.CASHIER)
    for _ in range(4):
        with pytest.raises(ApiError):
            authorize(
                request, "billing.void", outlet_id=_main(ctx), approval=_approval(ctx, "0000")
            )
    ManagerPin.objects.filter(user_id=ctx.users[Role.MANAGER].pk).update(
        window_started_at=timezone.now() - timedelta(minutes=11)
    )
    with pytest.raises(ApiError) as exc:
        authorize(request, "billing.void", outlet_id=_main(ctx), approval=_approval(ctx, "0000"))
    assert exc.value.details["attempts_left"] == 4


def test_pin_is_hashed_and_validated(ctx):
    record = ManagerPin.objects.get(user_id=ctx.users[Role.MANAGER].pk)
    assert "1357" not in record.pin_hash
    client = ctx.login(Role.MANAGER)
    for pin in ["12", "1234567", "12a4"]:
        response = client.put(
            "/api/v1/auth/pin", {"current_password": PASSWORD, "pin": pin}, format="json"
        )
        assert response.status_code == 400, pin
    wrong_pw = client.put(
        "/api/v1/auth/pin", {"current_password": "nope", "pin": "9999"}, format="json"
    )
    assert "current_password" in wrong_pw.json()["error"]["details"]["field_errors"]
    assert client.get("/api/v1/auth/me").json()["has_pin"] is True
