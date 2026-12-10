"""Writing audit events. Call ``record_event`` from services, after the change it
describes, inside the same transaction: if the change rolls back, so does its event."""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest

from apps.tenant.audit.models import TenantAuditEvent
from common.append_only import redact
from common.logging import get_request_id
from common.request_meta import client_ip, user_agent


def record_event(
    action: str,
    *,
    request: HttpRequest | None = None,
    actor_user_id: int | None = None,
    actor_role: str = "",
    approver_user_id: int | None = None,
    outlet_id: int | None = None,
    target_type: str = "",
    target_id: Any = "",
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
) -> TenantAuditEvent:
    """Append one event to the current tenant's audit log.

    With ``request``, the actor (if not given), IP, user agent and request ID are taken
    from it. ``before``/``after`` describe a change; ``data`` holds anything else.
    Keys like password, pin or token are redacted whatever the caller passes.
    """
    payload: dict[str, Any] = dict(data or {})
    if before is not None:
        payload["before"] = before
    if after is not None:
        payload["after"] = after

    ip, agent = None, ""
    if request is not None:
        ip, agent = client_ip(request), user_agent(request)
        if actor_user_id is None or not actor_role:
            from apps.tenant.access.context import get_access

            access = get_access(request)
            if access is not None and actor_user_id in (None, access.user_id):
                actor_user_id, actor_role = access.user_id, actor_role or access.role

    return TenantAuditEvent.objects.create(
        action=action,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        approver_user_id=approver_user_id,
        outlet_id=outlet_id,
        target_type=target_type,
        target_id=str(target_id) if target_id else "",
        data=redact(payload),
        ip=ip,
        user_agent=agent,
        request_id=get_request_id() or "",
    )
