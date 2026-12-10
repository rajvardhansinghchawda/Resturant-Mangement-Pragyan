"""Roles, members, outlet access and PINs: every change goes through here.

Each function runs in ``transaction.atomic()``. Memberships live in the public schema
and outlet access in the tenant schema, but both are on the same connection (the
tenant's search_path includes public), so one transaction covers both.

Rules enforced here (build plan §3, §5):
- Only an Owner may grant the Owner role or change/deactivate an Owner (Admin is
  "everything except Owner").
- A tenant always keeps at least one active Owner (T9).
- Changing someone's role, or deactivating them, deletes their sessions on this tenant
  at once (T2, T3); they log in again and get the new rights.
- Removing someone from an outlet takes effect on their next request (T8); their open
  orders stay where they are.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from django.contrib.auth.hashers import make_password
from django.db import connection, transaction
from django.http import HttpRequest
from django.utils import timezone

from apps.shared.identity.models import (
    ALL_OUTLET_ROLES,
    TenantMembership,
    User,
    normalize_email,
)
from apps.shared.identity.models import Role as RoleCode
from apps.shared.identity.sessions import revoke_sessions
from apps.tenant.access.catalog import DEFAULT_ROLES
from apps.tenant.access.context import AccessContext
from apps.tenant.access.models import ManagerPin, OutletAccess, Role, RolePermission
from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from common.errors import ApiError, ErrorCode

PIN_PATTERN = re.compile(r"^\d{4,6}$")


def _schema() -> str:
    return str(connection.schema_name)  # type: ignore[attr-defined]


def _validation(field: str, message: str) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_ERROR,
        "Some fields are invalid.",
        details={"field_errors": {field: [message]}},
    )


# --- Roles ------------------------------------------------------------------------------


@transaction.atomic
def sync_default_roles() -> dict[str, int]:
    """Make this tenant's system roles match ``catalog.DEFAULT_ROLES`` exactly.
    Idempotent; run at provisioning and by ``manage.py sync_roles``. Returns the number
    of permissions per role."""
    counts: dict[str, int] = {}
    for code, perms in DEFAULT_ROLES.items():
        role, _ = Role.objects.update_or_create(
            code=code, defaults={"name": RoleCode(code).label, "is_system": True}
        )
        role.permissions.exclude(code__in=perms).delete()
        existing = set(role.permissions.values_list("code", flat=True))
        RolePermission.objects.bulk_create(
            [RolePermission(role=role, code=c) for c in sorted(perms - existing)]
        )
        counts[code] = len(perms)
    return counts


# --- Members ----------------------------------------------------------------------------


def _member_snapshot(membership: TenantMembership) -> dict[str, Any]:
    return {
        "role": membership.role,
        "status": membership.status,
        "outlets": sorted(
            OutletAccess.objects.filter(user_id=membership.user_id).values_list(
                "outlet_id", flat=True
            )
        ),
    }


def _active_owner_count(tenant: Any) -> int:
    return TenantMembership.objects.filter(
        tenant=tenant, role=RoleCode.OWNER, status=TenantMembership.Status.ACTIVE
    ).count()


def _check_owner_rules(
    actor: AccessContext, membership: TenantMembership | None, role: str
) -> None:
    touches_owner = role == RoleCode.OWNER or (
        membership is not None and membership.role == RoleCode.OWNER
    )
    if touches_owner and actor.role != RoleCode.OWNER:
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            "Only an Owner can grant, change or remove the Owner role.",
        )


def _check_keeps_an_owner(membership: TenantMembership, *, new_role: str, new_status: str) -> None:
    was_active_owner = (
        membership.role == RoleCode.OWNER and membership.status == TenantMembership.Status.ACTIVE
    )
    stays_active_owner = new_role == RoleCode.OWNER and new_status == TenantMembership.Status.ACTIVE
    if was_active_owner and not stays_active_owner and _active_owner_count(membership.tenant) <= 1:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "A restaurant must always have at least one active Owner. "
            "Make someone else an Owner first.",
            details={"field_errors": {"role": ["This is the last active Owner."]}},
        )


def _set_outlets(user_id: int, outlet_ids: Iterable[int], actor_user_id: int | None) -> None:
    wanted = set(outlet_ids)
    OutletAccess.objects.filter(user_id=user_id).exclude(outlet_id__in=wanted).delete()
    have = set(OutletAccess.objects.filter(user_id=user_id).values_list("outlet_id", flat=True))
    OutletAccess.objects.bulk_create(
        [
            OutletAccess(user_id=user_id, outlet_id=o, created_by_id=actor_user_id)
            for o in sorted(wanted - have)
        ]
    )


def _check_outlets_for_role(role: str, outlet_ids: list[int]) -> list[int]:
    if role in ALL_OUTLET_ROLES:
        return []  # Owner and Admin see every outlet; assignments are irrelevant
    if not outlet_ids:
        raise _validation("outlet_ids", "Choose at least one outlet for this role.")
    return outlet_ids


@transaction.atomic
def add_member(
    request: HttpRequest,
    actor: AccessContext,
    *,
    email: str,
    full_name: str,
    role: str,
    outlet_ids: list[int],
) -> tuple[TenantMembership, bool]:
    """Add someone to this tenant. Creates the global user if the email is new (they get
    a "set your password" email); links an existing user otherwise (edge case T1).
    Returns (membership, user_was_created)."""
    tenant = request.tenant  # type: ignore[attr-defined]
    _check_owner_rules(actor, None, role)
    outlet_ids = _check_outlets_for_role(role, outlet_ids)

    email = normalize_email(email)
    user = User.objects.filter(email=email).first()
    created = user is None
    if user is None:
        user = User.objects.create_user(email, password=None, full_name=full_name.strip())
    elif TenantMembership.objects.filter(user=user, tenant=tenant).exists():
        raise _validation("email", "This person is already a member. Edit them instead.")

    membership = TenantMembership.objects.create(
        user=user,
        tenant=tenant,
        role=role,
        status=TenantMembership.Status.ACTIVE,
        invited_by_id=actor.user_id,
        joined_at=timezone.now(),
    )
    _set_outlets(user.pk, outlet_ids, actor.user_id)
    record_event(
        actions.MEMBER_ADDED,
        request=request,
        target_type="member",
        target_id=membership.public_id,
        after={"email": email, **_member_snapshot(membership)},
    )
    if created:
        from apps.shared.identity.tasks import send_password_email

        base_url = request.build_absolute_uri("/").rstrip("/")
        transaction.on_commit(lambda: send_password_email.delay(user.pk, base_url, "invite"))
    return membership, created


@transaction.atomic
def update_member(
    request: HttpRequest,
    actor: AccessContext,
    membership: TenantMembership,
    *,
    role: str | None = None,
    outlet_ids: list[int] | None = None,
) -> TenantMembership:
    membership = TenantMembership.objects.select_for_update().get(pk=membership.pk)
    before = _member_snapshot(membership)
    new_role = role or membership.role
    _check_owner_rules(actor, membership, new_role)
    _check_keeps_an_owner(membership, new_role=new_role, new_status=membership.status)

    if role is not None and role != membership.role:
        membership.role = role
        membership.save(update_fields=["role", "updated_at"])
        if role in ALL_OUTLET_ROLES:
            _set_outlets(membership.user_id, [], actor.user_id)
        elif outlet_ids is None and not before["outlets"]:
            raise _validation("outlet_ids", "Choose at least one outlet for this role.")
        revoke_sessions(membership.user_id, tenant_schema=_schema())  # T3
        record_event(
            actions.MEMBER_ROLE_CHANGED,
            request=request,
            target_type="member",
            target_id=membership.public_id,
            before={"role": before["role"]},
            after={"role": role},
        )

    if outlet_ids is not None and membership.role not in ALL_OUTLET_ROLES:
        outlet_ids = _check_outlets_for_role(membership.role, outlet_ids)
        if sorted(set(outlet_ids)) != before["outlets"]:
            _set_outlets(membership.user_id, outlet_ids, actor.user_id)
            record_event(
                actions.MEMBER_OUTLETS_CHANGED,
                request=request,
                target_type="member",
                target_id=membership.public_id,
                before={"outlets": before["outlets"]},
                after={"outlets": sorted(set(outlet_ids))},
            )
    return membership


@transaction.atomic
def set_member_active(
    request: HttpRequest, actor: AccessContext, membership: TenantMembership, *, active: bool
) -> TenantMembership:
    membership = TenantMembership.objects.select_for_update().get(pk=membership.pk)
    new_status = TenantMembership.Status.ACTIVE if active else TenantMembership.Status.SUSPENDED
    if membership.status == new_status:
        return membership
    _check_owner_rules(actor, membership, membership.role)
    _check_keeps_an_owner(membership, new_role=membership.role, new_status=new_status)
    before_status = membership.status
    membership.status = new_status
    membership.save(update_fields=["status", "updated_at"])
    if not active:
        revoke_sessions(membership.user_id, tenant_schema=_schema())  # T2
    record_event(
        actions.MEMBER_REACTIVATED if active else actions.MEMBER_DEACTIVATED,
        request=request,
        target_type="member",
        target_id=membership.public_id,
        before={"status": before_status},
        after={"status": new_status},
    )
    return membership


# --- Manager PIN ----------------------------------------------------------------------


@transaction.atomic
def set_pin(request: HttpRequest | None, user_id: int, pin: str) -> None:
    """Set or replace the user's own manager PIN (4-6 digits, hashed)."""
    if not PIN_PATTERN.match(pin):
        raise _validation("pin", "The PIN must be 4 to 6 digits.")
    ManagerPin.objects.update_or_create(
        user_id=user_id,
        defaults={
            "pin_hash": make_password(pin),
            "failed_count": 0,
            "window_started_at": None,
            "locked_until": None,
        },
    )
    record_event(actions.PIN_SET, request=request, target_type="user", target_id=user_id)
