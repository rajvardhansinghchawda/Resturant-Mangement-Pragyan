"""Global user (public schema). ADR 0002.

One User table for the platform; tenant access comes from TenantMembership (Sprint 1).
Tenant schemas refer to users by ``user_id`` value only, never by a cross-schema FK.

Permissions are our own codes stored as data (build plan §3), so the model does not use
Django's PermissionsMixin / groups.
"""

import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


def normalize_email(email: str) -> str:
    """Edge case T12: trimmed and lowercased, everywhere."""
    return (email or "").strip().lower()


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    def get_by_natural_key(self, username: str) -> "User":
        return self.get(email=normalize_email(username))

    def create_user(self, email: str, password: str | None = None, **extra) -> "User":
        if not email:
            raise ValueError("Email is required")
        user = self.model(email=normalize_email(email), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra) -> "User":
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
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("email"), name="identity_user_email_ci_unique"),
        ]

    def __str__(self) -> str:
        return self.email

    def save(self, *args, **kwargs) -> None:
        self.email = normalize_email(self.email)
        super().save(*args, **kwargs)

    # DRF's IsAdminUser (API docs in production) checks is_staff.
    @property
    def is_staff(self) -> bool:
        return self.is_platform_superadmin
