"""Tenant audit log (tenant schema). Build plan §5, §6.10; PRD §8.5.

Append-only: no API, model method or queryset can change or delete a row, and a
database trigger enforces the same (``common.append_only``). Write events with
``apps.tenant.audit.services.record_event``; action codes are in ``actions.py``.
"""

import uuid

from django.db import models

from apps.tenant.outlets.models import Outlet
from common.append_only import AppendOnlyModel


class TenantAuditEvent(AppendOnlyModel):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    action = models.CharField(max_length=64, db_index=True)
    # Who did it. user ids are values, not FKs (ADR 0002). Null for system actions
    # (provisioning) and for failed logins of unknown emails.
    actor_user_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    actor_role = models.CharField(max_length=40, blank=True)
    # Who approved it with a manager PIN, when the actor lacked the permission.
    approver_user_id = models.BigIntegerField(null=True, blank=True)
    outlet = models.ForeignKey(
        Outlet, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    target_type = models.CharField(max_length=64, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    # {"before": {...}, "after": {...}, ...}; sensitive keys are redacted on write.
    data = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    request_id = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["created_at", "id"]),
            models.Index(fields=["outlet", "created_at"]),
            models.Index(fields=["target_type", "target_id"]),
        ]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action}"
