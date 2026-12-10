from __future__ import annotations

from typing import Any

from django.http import HttpRequest

from apps.shared.platform_audit.models import SaaSAuditEvent
from common.append_only import redact
from common.logging import get_request_id
from common.request_meta import client_ip

TENANT_PROVISION_REQUESTED = "tenant.provision_requested"
TENANT_PROVISION_RETRIED = "tenant.provision_retried"
TENANT_ACTIVATED = "tenant.activated"
TENANT_SUSPENDED = "tenant.suspended"
TENANT_REACTIVATED = "tenant.reactivated"


def record_platform_event(
    action: str,
    *,
    request: HttpRequest | None = None,
    actor_user_id: int | None = None,
    tenant_id: int | None = None,
    target_type: str = "",
    target_id: Any = "",
    data: dict[str, Any] | None = None,
) -> SaaSAuditEvent:
    if request is not None and actor_user_id is None:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            actor_user_id = user.pk
    return SaaSAuditEvent.objects.create(
        action=action,
        actor_user_id=actor_user_id,
        tenant_id=tenant_id,
        target_type=target_type,
        target_id=str(target_id) if target_id else "",
        data=redact(data or {}),
        ip=client_ip(request) if request is not None else None,
        request_id=get_request_id() or "",
    )
