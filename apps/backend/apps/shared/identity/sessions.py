"""Session revocation (PRD AUTH-08; build plan §5 edge cases T2, T3, T10).

Deleting the session rows is the whole mechanism: the next request with that cookie
finds no session and is anonymous, so it gets 401.
"""

from __future__ import annotations

from apps.shared.identity.models import UserSession


def revoke_sessions(
    user_id: int, *, tenant_schema: str | None = None, keep_session_key: str | None = None
) -> int:
    """Delete a user's sessions: on one tenant, or everywhere when ``tenant_schema`` is
    None. ``keep_session_key`` spares the caller's own session (password change).
    Returns how many were deleted."""
    qs = UserSession.objects.filter(user_id=user_id)
    if tenant_schema is not None:
        qs = qs.filter(tenant_schema=tenant_schema)
    if keep_session_key:
        qs = qs.exclude(session_key=keep_session_key)
    deleted, _ = qs.delete()
    return deleted


def revoke_tenant_sessions(tenant_schema: str) -> int:
    """Every session on a tenant, e.g. when the tenant is suspended."""
    deleted, _ = UserSession.objects.filter(tenant_schema=tenant_schema).delete()
    return deleted
