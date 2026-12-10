"""CSRF for anonymous endpoints (PRD AUTH-07).

DRF's SessionAuthentication checks CSRF only for requests that are already logged in.
Login and password-reset requests are anonymous, so those views call ``enforce_csrf``
themselves; otherwise another site could log a victim's browser into the attacker's
account ("login CSRF"). The frontend gets the token from ``GET /api/v1/auth/csrf``.
"""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse
from rest_framework.authentication import CSRFCheck
from rest_framework.request import Request

from common.errors import ApiError, ErrorCode


def enforce_csrf(request: Request) -> None:
    django_request: HttpRequest = request._request

    def _no_response(_: HttpRequest) -> HttpResponse:  # CSRFCheck never calls it here
        return HttpResponse()

    check = CSRFCheck(_no_response)
    check.process_request(django_request)
    reason = check.process_view(django_request, None, (), {})  # type: ignore[arg-type]
    if reason:
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            "Security check failed. Reload the page and try again.",
            details={"reason": "csrf"},
        )
