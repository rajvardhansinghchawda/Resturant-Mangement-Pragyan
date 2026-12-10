"""Per-request tenant and session checks. Runs after Django's AuthenticationMiddleware.

For every ``/api/`` request:

1. **Tenant status** (build plan §5 T4, PRD §7.4). A SUSPENDED tenant answers
   ``423 tenant_suspended``. A tenant that is not ACTIVE for any other reason
   (still provisioning, cancelled, deleted) answers the same 404 as an unknown host.
2. **Session tenant binding** (AUTH-06). A logged-in session remembers the schema it was
   created on. Used on any other host it gets ``401 session_tenant_mismatch``. Cookies
   are host-only, so this only happens with a copied cookie; the session is not
   deleted, because the legitimate tab on the right host still owns it.
3. **Timeouts** (AUTH-10). Idle timeout = ``SESSION_COOKIE_AGE``: the session's expiry
   moves forward when ``_seen_at`` is refreshed, at most once per
   ``SESSION_ACTIVITY_REFRESH_SECONDS`` (not every request, to spare the database).
   Absolute timeout = ``SESSION_ABSOLUTE_TIMEOUT_SECONDS`` after login, however active.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.db import connection
from django.http import HttpRequest, HttpResponse
from django_tenants.utils import get_public_schema_name

from apps.shared.identity.session_store import AUTH_AT_KEY, SEEN_AT_KEY, TENANT_SESSION_KEY
from common.errors import ErrorCode, json_error


class TenantSessionMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.path.startswith("/api/"):
            blocked = self._check(request)
            if blocked is not None:
                return blocked
        return self.get_response(request)

    def _check(self, request: HttpRequest) -> HttpResponse | None:
        from apps.shared.tenancy.models import Client

        tenant = getattr(request, "tenant", None)
        if tenant is not None and tenant.schema_name != get_public_schema_name():
            if tenant.status == Client.Status.SUSPENDED:
                return json_error(
                    ErrorCode.TENANT_SUSPENDED,
                    "This restaurant's account is suspended. Please contact support.",
                )
            if tenant.status != Client.Status.ACTIVE:
                return json_error(ErrorCode.NOT_FOUND, "Not found.")

        session = request.session  # set by SessionMiddleware
        if not session.get(SESSION_KEY):
            return None  # anonymous: nothing to bind

        if session.get(TENANT_SESSION_KEY) != connection.schema_name:  # type: ignore[attr-defined]
            return json_error(
                ErrorCode.SESSION_TENANT_MISMATCH,
                "This session belongs to a different restaurant. Please log in here.",
            )

        now = int(time.time())
        if now - int(session.get(AUTH_AT_KEY, 0)) > settings.SESSION_ABSOLUTE_TIMEOUT_SECONDS:
            session.flush()
            return json_error(
                ErrorCode.NOT_AUTHENTICATED, "Your session has expired. Please log in again."
            )
        if now - int(session.get(SEEN_AT_KEY, 0)) > settings.SESSION_ACTIVITY_REFRESH_SECONDS:
            session[SEEN_AT_KEY] = now  # marks the session modified -> saved -> expiry extended
        return None
