"""Platform audit log (public schema). PRD §8.5, §14.2.

Superadmin and platform actions: provisioning, suspensions, reactivations. Append-only
in Django and in the database (``common.append_only``). ``tenant_id`` is a value, not a
foreign key, so the record outlives a deleted tenant.
"""

from django.db import models

from common.append_only import AppendOnlyModel


class SaaSAuditEvent(AppendOnlyModel):
    action = models.CharField(max_length=64)
    actor_user_id = models.BigIntegerField(null=True, blank=True)
    tenant_id = models.BigIntegerField(null=True, blank=True)
    target_type = models.CharField(max_length=64, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    data = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    request_id = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["tenant_id", "created_at"])]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action}"
