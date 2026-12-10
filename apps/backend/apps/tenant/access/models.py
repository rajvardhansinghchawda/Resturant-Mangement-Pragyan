"""Roles, outlet access and manager PINs (tenant schema). Build plan §3, §5; ADR 0008.

Users are referred to by ``user_id`` VALUE (the public ``identity.User`` id), never by a
foreign key: tenant tables must not point into the public schema (ADR 0002).
"""

from django.db import models

from apps.tenant.outlets.models import Outlet


class Role(models.Model):
    """A role in this tenant. ``TenantMembership.role`` holds the code.

    Phase 1 has only the seven system roles, kept equal to ``catalog.DEFAULT_ROLES`` by
    ``services.sync_default_roles``. Custom roles (LATER) will be rows with
    ``is_system=False``; nothing else needs to change.
    """

    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=80)
    is_system = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return self.code


class RolePermission(models.Model):
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="permissions")
    code = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["role", "code"], name="access_role_permission_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.role_id}:{self.code}"


class OutletAccess(models.Model):
    """Which outlets a non-Owner/Admin member may work in (PRD §8.4 layer 3)."""

    user_id = models.BigIntegerField(db_index=True)
    outlet = models.ForeignKey(Outlet, on_delete=models.CASCADE, related_name="access")
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user_id", "outlet"], name="access_outlet_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id}->{self.outlet_id}"


class ManagerPin(models.Model):
    """A 4-6 digit PIN for approving one action on someone else's device (build plan §3).

    Stored hashed like a password. ``failed_count`` counts wrong PINs since
    ``window_started_at``; 5 within 10 minutes sets ``locked_until`` 15 minutes ahead.
    """

    user_id = models.BigIntegerField(unique=True)
    pin_hash = models.CharField(max_length=128)
    failed_count = models.PositiveSmallIntegerField(default=0)
    window_started_at = models.DateTimeField(null=True, blank=True)
    locked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"PIN for user {self.user_id}"
