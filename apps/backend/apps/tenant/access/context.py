"""What the current user may do in the current tenant, worked out once per request.

``get_access(request)`` returns an ``AccessContext`` or None (no active membership).
Three queries the first time per request: membership (public schema), role permissions
and outlet assignments (tenant schema). The result is cached on the request.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.db import connection
from django.http import HttpRequest
from django_tenants.utils import get_public_schema_name

from apps.shared.identity.models import ALL_OUTLET_ROLES, Role, TenantMembership
from apps.tenant.access.models import OutletAccess, RolePermission
from apps.tenant.outlets.models import Outlet

_CACHE_ATTR = "_ros_access"


@dataclass(frozen=True)
class AccessContext:
    user_id: int
    membership_id: int
    role: str
    permissions: frozenset[str]
    all_outlets: bool  # Owner / Admin
    outlet_ids: frozenset[int] = field(default_factory=frozenset)  # when not all_outlets

    def has(self, code: str) -> bool:
        return code in self.permissions

    def can_access_outlet(self, outlet_id: int | None) -> bool:
        if outlet_id is None:
            return True
        return self.all_outlets or outlet_id in self.outlet_ids

    @property
    def role_name(self) -> str:
        try:
            return str(Role(self.role).label)
        except ValueError:
            return self.role


def role_permissions(role_code: str) -> frozenset[str]:
    return frozenset(
        RolePermission.objects.filter(role__code=role_code).values_list("code", flat=True)
    )


def assigned_outlet_ids(user_id: int) -> frozenset[int]:
    return frozenset(
        OutletAccess.objects.filter(user_id=user_id, outlet__is_active=True).values_list(
            "outlet_id", flat=True
        )
    )


def build_access(user_id: int, tenant: Any) -> AccessContext | None:
    """Access for ``user_id`` in ``tenant`` (the connection must be on its schema)."""
    membership = (
        TenantMembership.objects.filter(
            user_id=user_id, tenant=tenant, status=TenantMembership.Status.ACTIVE
        )
        .values("id", "role")
        .first()
    )
    if membership is None:
        return None
    role = membership["role"]
    all_outlets = role in ALL_OUTLET_ROLES
    return AccessContext(
        user_id=user_id,
        membership_id=membership["id"],
        role=role,
        permissions=role_permissions(role),
        all_outlets=all_outlets,
        outlet_ids=frozenset() if all_outlets else assigned_outlet_ids(user_id),
    )


def get_access(request: HttpRequest) -> AccessContext | None:
    """Access for the logged-in user on this request's tenant, or None."""
    if hasattr(request, _CACHE_ATTR):
        cached: AccessContext | None = getattr(request, _CACHE_ATTR)
        return cached
    user = getattr(request, "user", None)
    tenant = getattr(request, "tenant", None)
    access = None
    if (
        user is not None
        and user.is_authenticated
        and tenant is not None
        and connection.schema_name != get_public_schema_name()  # type: ignore[attr-defined]
    ):
        access = build_access(user.pk, tenant)
    setattr(request, _CACHE_ATTR, access)
    # DRF wraps the Django request; cache on both so either object finds it.
    inner = getattr(request, "_request", None)
    if inner is not None:
        setattr(inner, _CACHE_ATTR, access)
    return access


def accessible_outlets(access: AccessContext) -> Any:
    """Active outlets this user may work in (a queryset)."""
    qs = Outlet.objects.filter(is_active=True)
    return qs if access.all_outlets else qs.filter(id__in=access.outlet_ids)
