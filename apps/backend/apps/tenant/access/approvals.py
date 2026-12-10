"""Approval flow (build plan §3 "Approval flow" and "Manager PIN rules"; ADR 0009).

An action that needs approval is done either by a user who holds the permission, or by
a user who holds ``<permission>.request`` together with a manager PIN typed on the same
device. Usage in a view, BEFORE the service opens its transaction::

    approval = authorize(request, "billing.void", outlet_id=invoice.outlet_id,
                         approval=serializer.validated_data.get("approval"))
    services.void_invoice(..., approver_user_id=approval.approver_user_id)

``approval`` is ``{"approver_id": "<user public_id>", "pin": "1234"}``.

Why before the transaction: a wrong PIN must be counted even though the action fails.
``_verify_pin`` commits the counter in its own short transaction and only then raises.
If it ran inside the action's ``transaction.atomic()``, the rollback would erase the
count and the 5-tries lockout would never trigger.

The PIN approves only the request it came with. Nothing is stored that a later request
could reuse, and the approver is not logged in.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import Throttled

from apps.shared.identity.models import User
from apps.tenant.access.context import AccessContext, build_access, get_access
from apps.tenant.access.models import ManagerPin
from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from common.errors import ApiError, ErrorCode

MAX_PIN_FAILURES = 5
PIN_FAILURE_WINDOW = timedelta(minutes=10)
PIN_LOCK_DURATION = timedelta(minutes=15)


@dataclass(frozen=True)
class Approval:
    """Who allowed the action. ``approver_user_id`` is None when the actor held the
    permission themselves. Save both on the record and in its audit event."""

    actor_user_id: int
    approver_user_id: int | None


def _approval_required(code: str, message: str, **details: Any) -> ApiError:
    return ApiError(ErrorCode.APPROVAL_REQUIRED, message, details={"permission": code, **details})


def authorize(
    request: HttpRequest,
    code: str,
    *,
    outlet_id: int | None,
    approval: dict[str, Any] | None = None,
) -> Approval:
    access = get_access(request)
    if access is None:
        raise ApiError(ErrorCode.NOT_AUTHENTICATED, "Please log in.")
    if not access.can_access_outlet(outlet_id):
        raise ApiError(ErrorCode.OUTLET_FORBIDDEN, "You don't have access to this outlet.")
    if access.has(code):
        return Approval(actor_user_id=access.user_id, approver_user_id=None)
    if not access.has(f"{code}.request"):
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            "You don't have permission to do this.",
            details={"permission": code},
        )
    if not approval or not approval.get("approver_id") or not approval.get("pin"):
        raise _approval_required(code, "A manager must approve this with their PIN.")

    approver = _approver_access(request, str(approval["approver_id"]), code, outlet_id)
    _verify_pin(request, approver, str(approval["pin"]), code)
    return Approval(actor_user_id=access.user_id, approver_user_id=approver.user_id)


def approve_with_pin(
    request: HttpRequest,
    code: str,
    *,
    outlet_id: int | None,
    approval: dict[str, Any] | None,
    message: str = "A manager must approve this with their PIN.",
    **details: Any,
) -> AccessContext:
    """An approver who holds ``code`` at the outlet confirms with their PIN.

    For actions that anyone with the base permission may start, but that need a
    manager above a limit: a discount above the cashier's own limit (build plan §10.5).
    Unlike ``authorize`` it doesn't ask the actor for ``<code>.request``. Returns the
    approver's access, so the caller can check the approver's own limit as well.
    Call it before the action's transaction, like ``authorize``."""
    if not approval or not approval.get("approver_id") or not approval.get("pin"):
        raise _approval_required(code, message, **details)
    approver = _approver_access(request, str(approval["approver_id"]), code, outlet_id)
    _verify_pin(request, approver, str(approval["pin"]), code)
    return approver


def _approver_access(
    request: HttpRequest, approver_public_id: str, code: str, outlet_id: int | None
) -> AccessContext:
    approver = None
    try:
        user = User.objects.filter(public_id=uuid.UUID(approver_public_id), is_active=True).first()
    except ValueError:
        user = None
    if user is not None:
        approver = build_access(user.pk, request.tenant)  # type: ignore[attr-defined]
    if approver is None or not approver.has(code) or not approver.can_access_outlet(outlet_id):
        raise _approval_required(
            code, "This person can't approve this action here.", reason="approver_not_allowed"
        )
    return approver


def _verify_pin(request: HttpRequest, approver: AccessContext, pin: str, code: str) -> None:
    """Check the PIN; count failures; lock after 5 in 10 minutes for 15 minutes.
    Commits its bookkeeping, then raises if the PIN was not accepted."""
    error: Exception | None = None
    with transaction.atomic():
        record = ManagerPin.objects.select_for_update().filter(user_id=approver.user_id).first()
        now = timezone.now()
        if record is None:
            error = _approval_required(code, "This approver hasn't set a PIN yet.", reason="no_pin")
        elif record.locked_until and record.locked_until > now:
            error = Throttled(wait=(record.locked_until - now).total_seconds())
        elif check_password(pin, record.pin_hash):
            if record.failed_count or record.locked_until:
                record.failed_count, record.window_started_at, record.locked_until = 0, None, None
                record.save(update_fields=["failed_count", "window_started_at", "locked_until"])
        else:
            if (
                record.window_started_at is None
                or now - record.window_started_at > PIN_FAILURE_WINDOW
            ):
                record.failed_count, record.window_started_at = 0, now
            record.failed_count += 1
            if record.failed_count >= MAX_PIN_FAILURES:
                record.locked_until = now + PIN_LOCK_DURATION
                record.failed_count, record.window_started_at = 0, None
                record_event(
                    actions.PIN_LOCKED,
                    request=request,
                    target_type="user",
                    target_id=approver.user_id,
                    data={"permission": code, "locked_minutes": 15},
                )
                error = Throttled(wait=PIN_LOCK_DURATION.total_seconds())
            else:
                error = _approval_required(
                    code,
                    "Wrong PIN.",
                    reason="invalid_pin",
                    attempts_left=MAX_PIN_FAILURES - record.failed_count,
                )
            record.save(update_fields=["failed_count", "window_started_at", "locked_until"])
    if error is not None:
        raise error
