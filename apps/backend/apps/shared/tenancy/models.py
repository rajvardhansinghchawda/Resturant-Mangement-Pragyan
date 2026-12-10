"""Tenant registry (public schema). PRD §7.4, §7.5, §14.2; build plan §5.

- ``Client``: one restaurant business. Its PostgreSQL schema is created by the
  provisioning service (``services.run_provisioning``), never on save, so a failed
  set-up can be resumed step by step (edge case T5).
- ``Domain``: the hostnames that resolve to a tenant. Exactly one is primary.
- ``ProvisioningEvent``: one row per provisioning step attempt, so anyone can see how
  far a provision got and why it stopped.
"""

from django.db import models
from django.db.models import Q
from django_tenants.models import DomainMixin, TenantMixin


class Client(TenantMixin):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PROVISIONING = "PROVISIONING", "Provisioning"
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspended"
        CANCELLED = "CANCELLED", "Cancelled"
        PENDING_DELETION = "PENDING_DELETION", "Pending deletion"
        DELETED = "DELETED", "Deleted"

    name = models.CharField(max_length=200)
    slug = models.CharField(max_length=30, unique=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Schemas are created by the provisioning service, not on save, so a failed
    # provision can be retried step by step (edge case T5).
    auto_create_schema = False
    auto_drop_schema = False

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.schema_name})"


class Domain(DomainMixin):
    class Meta:
        constraints = [
            # DomainMixin.save() demotes the old primary before saving a new one; this
            # guards writes that bypass save().
            models.UniqueConstraint(
                fields=["tenant"],
                condition=Q(is_primary=True),
                name="tenancy_domain_one_primary_per_tenant",
            ),
        ]

    def __str__(self) -> str:
        return str(self.domain)


class ProvisioningEvent(models.Model):
    class Step(models.TextChoices):
        REQUESTED = "REQUESTED", "Requested"
        SCHEMA = "SCHEMA", "Create schema and run migrations"
        SEED = "SEED", "Seed roles and default outlet"
        OWNER = "OWNER", "Create owner account and membership"
        ACTIVATE = "ACTIVATE", "Activate tenant"

    class Status(models.TextChoices):
        SUCCEEDED = "SUCCEEDED", "Succeeded"
        FAILED = "FAILED", "Failed"

    tenant = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="provisioning_events")
    step = models.CharField(max_length=20, choices=Step.choices)
    status = models.CharField(max_length=20, choices=Status.choices)
    message = models.TextField(blank=True)
    # Inputs the asynchronous task needs (owner email, outlet name). Never a password.
    data = models.JSONField(default=dict, blank=True)
    task_id = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["tenant", "created_at"])]

    def __str__(self) -> str:
        return f"{self.tenant_id} {self.step} {self.status}"
