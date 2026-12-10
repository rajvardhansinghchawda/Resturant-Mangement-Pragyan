"""Global user (public schema). ADR 0002.

One User table for the platform; tenant access comes from TenantMembership.
Tenant schemas refer to users by ``user_id`` value only, never by a cross-schema FK.

Permissions are our own codes stored as data (build plan §3), so the model does not use
Django's PermissionsMixin / groups.
"""

import uuid
from typing import Any

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.sessions.base_session import AbstractBaseSession
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


def normalize_email(email: str | None) -> str:
    """Edge case T12: trimmed and lowercased, everywhere."""
    return (email or "").strip().lower()


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    def get_by_natural_key(self, username: str | None) -> "User":
        return self.get(email=normalize_email(username))

    def create_user(self, email: str, password: str | None = None, **extra: Any) -> "User":
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=normalize_email(email), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra: Any) -> "User":
        extra["is_platform_superadmin"] = True
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    # Stored lowercased (save() normalizes); the Lower() constraint below also guards
    # rows written outside save(), e.g. bulk updates.
    email = models.EmailField(max_length=254, unique=True)
    full_name = models.CharField(max_length=150, blank=True)
    is_active = models.BooleanField(default=True)
    is_platform_superadmin = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = []  # unannotated on purpose: the base class declares it a ClassVar

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("email"), name="identity_user_email_ci_unique"),
        ]

    def __str__(self) -> str:
        return self.email

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.email = normalize_email(self.email)
        super().save(*args, **kwargs)

    # DRF's IsAdminUser (API docs in production) checks is_staff.
    @property
    def is_staff(self) -> bool:
        return self.is_platform_superadmin


class Role(models.TextChoices):
    """The seven tenant roles (build plan §3, PRD §8.2). Platform superadmin is NOT one:
    it is ``User.is_platform_superadmin`` and only works on the admin host."""

    OWNER = "OWNER", "Owner"
    ADMIN = "ADMIN", "Admin"
    MANAGER = "MANAGER", "Manager"
    CASHIER = "CASHIER", "Cashier"
    KITCHEN = "KITCHEN", "Kitchen"
    WAITER = "WAITER", "Waiter"
    INVENTORY = "INVENTORY", "Inventory"


# Roles that see every outlet. Everyone else sees only the outlets assigned to them.
ALL_OUTLET_ROLES = frozenset({Role.OWNER, Role.ADMIN})


class TenantMembership(models.Model):
    """A user's access to one tenant (PRD §7.3, §14.2). Public schema.

    Authenticating proves who someone is; an ACTIVE membership for the request's tenant
    is what lets them in (``IsTenantMember``). Outlet assignments live in the tenant
    schema (``access.OutletAccess``) because outlets do.
    """

    class Status(models.TextChoices):
        INVITED = "INVITED", "Invited"
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Deactivated"
        REMOVED = "REMOVED", "Removed"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="memberships")
    tenant = models.ForeignKey(
        "tenancy.Client", on_delete=models.PROTECT, related_name="memberships"
    )
    role = models.CharField(max_length=20, choices=Role.choices)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    invited_by_id = models.BigIntegerField(null=True, blank=True)
    joined_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "tenant"], name="identity_membership_unique"),
        ]
        indexes = [models.Index(fields=["tenant", "status"])]

    def __str__(self) -> str:
        return f"{self.user_id}@{self.tenant_id} {self.role} {self.status}"


class UserSession(AbstractBaseSession):
    """Server-side session, public schema (ADR 0003).

    Same as Django's database session plus two indexed columns filled on every save
    (``session_store.SessionStore``), so sessions can be revoked with one query:
    all of a user's sessions, or only those on one tenant.
    """

    # No created_at: Django's DB store rebuilds the row object on every save and writes
    # every column, so an auto_now_add field would be overwritten with NULL.
    user_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    tenant_schema = models.CharField(max_length=63, blank=True, db_index=True)

    @classmethod
    def get_session_store_class(cls) -> type:
        from apps.shared.identity.session_store import SessionStore

        return SessionStore
