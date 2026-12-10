"""One error shape for the whole API (PRD §15.5, build plan §6.6).

    {"error": {"code": "...", "message": "...", "details": {...}, "request_id": "..."}}

Business code raises ``ApiError(code, message, details=...)``. DRF and Django
exceptions are translated by ``api_exception_handler``. Non-DRF views (unknown host,
URL not found, crashes) use the JSON views at the bottom of this module.
"""

from __future__ import annotations

import logging
from typing import Any

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404, HttpRequest, JsonResponse
from rest_framework import exceptions as drf_exc
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import set_rollback

from common.logging import get_request_id

logger = logging.getLogger(__name__)


class ErrorCode:
    VALIDATION_ERROR = "validation_error"
    IDEMPOTENCY_KEY_REQUIRED = "idempotency_key_required"
    # Wrong email/password, or no active membership on this tenant: one code for all,
    # so the response never tells which (no account enumeration). 400, not 401, so the
    # frontend's "401 -> go to login" handler doesn't fire on the login form itself.
    INVALID_CREDENTIALS = "invalid_credentials"
    NOT_AUTHENTICATED = "not_authenticated"
    SESSION_TENANT_MISMATCH = "session_tenant_mismatch"
    PERMISSION_DENIED = "permission_denied"
    OUTLET_FORBIDDEN = "outlet_forbidden"
    APPROVAL_REQUIRED = "approval_required"
    NOT_FOUND = "not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    INVALID_TRANSITION = "invalid_transition"
    CONCURRENT_UPDATE = "concurrent_update"
    ITEM_UNAVAILABLE = "item_unavailable"
    PRICE_CHANGED = "price_changed"
    INSUFFICIENT_STOCK = "insufficient_stock"
    INVOICE_ALREADY_ISSUED = "invoice_already_issued"
    PAYMENT_EXCEEDS_DUE = "payment_exceeds_due"
    SESSION_NOT_OPEN = "session_not_open"
    IDEMPOTENCY_KEY_REUSED = "idempotency_key_reused"
    TENANT_SUSPENDED = "tenant_suspended"
    MAINTENANCE_MODE = "maintenance_mode"
    UNSUPPORTED_MEDIA_TYPE = "unsupported_media_type"
    THROTTLED = "throttled"
    SERVER_ERROR = "server_error"


# Default HTTP status per code. ApiError(status=...) can override when a rule says so.
DEFAULT_STATUS: dict[str, int] = {
    ErrorCode.VALIDATION_ERROR: 400,
    ErrorCode.IDEMPOTENCY_KEY_REQUIRED: 400,
    ErrorCode.INVALID_CREDENTIALS: 400,
    ErrorCode.NOT_AUTHENTICATED: 401,
    ErrorCode.SESSION_TENANT_MISMATCH: 401,
    ErrorCode.PERMISSION_DENIED: 403,
    ErrorCode.OUTLET_FORBIDDEN: 403,
    ErrorCode.APPROVAL_REQUIRED: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.METHOD_NOT_ALLOWED: 405,
    ErrorCode.INVALID_TRANSITION: 409,
    ErrorCode.CONCURRENT_UPDATE: 409,
    ErrorCode.ITEM_UNAVAILABLE: 409,
    ErrorCode.PRICE_CHANGED: 409,
    ErrorCode.INSUFFICIENT_STOCK: 409,
    ErrorCode.INVOICE_ALREADY_ISSUED: 409,
    ErrorCode.PAYMENT_EXCEEDS_DUE: 409,
    ErrorCode.SESSION_NOT_OPEN: 409,
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: 415,
    ErrorCode.IDEMPOTENCY_KEY_REUSED: 422,
    ErrorCode.TENANT_SUSPENDED: 423,
    ErrorCode.MAINTENANCE_MODE: 423,
    ErrorCode.THROTTLED: 429,
    ErrorCode.SERVER_ERROR: 500,
}


class ApiError(drf_exc.APIException):
    """Raise from services/views for any expected business failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        status_code: int | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.details = details or {}
        self.status_code = status_code or DEFAULT_STATUS.get(code, 400)
        super().__init__(detail=message, code=code)


def error_body(code: str, message: str, details: dict[str, Any] | None = None) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "request_id": get_request_id(),
        }
    }


def _field_errors(detail: Any) -> dict[str, Any]:
    """Flatten DRF ValidationError.detail into {field: [messages]}."""
    if isinstance(detail, dict):
        return {key: _messages(value) for key, value in detail.items()}
    return {"non_field_errors": _messages(detail)}


def _messages(value: Any) -> Any:
    if isinstance(value, list):
        if all(not isinstance(v, dict | list) for v in value):
            return [str(v) for v in value]
        return [_messages(v) for v in value]
    if isinstance(value, dict):
        return {k: _messages(v) for k, v in value.items()}
    return [str(value)]


def api_exception_handler(exc: Exception, context: dict) -> Response:
    """DRF EXCEPTION_HANDLER. Always returns the standard error shape."""
    headers: dict[str, str] = {}

    if isinstance(exc, Http404):
        exc = drf_exc.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = drf_exc.PermissionDenied()

    if isinstance(exc, ApiError):
        code, message, details, status_code = exc.code, exc.message, exc.details, exc.status_code
    elif isinstance(exc, drf_exc.ValidationError):
        code, status_code = ErrorCode.VALIDATION_ERROR, 400
        message = "Some fields are invalid."
        details = {"field_errors": _field_errors(exc.detail)}
    elif isinstance(exc, drf_exc.ParseError):
        code, status_code, message, details = ErrorCode.VALIDATION_ERROR, 400, str(exc.detail), {}
    elif isinstance(exc, drf_exc.NotAuthenticated | drf_exc.AuthenticationFailed):
        # DRF would send 403 for session auth; the contract says 401 (build plan §6.6).
        code, status_code, message, details = (
            ErrorCode.NOT_AUTHENTICATED,
            401,
            "Please log in.",
            {},
        )
    elif isinstance(exc, drf_exc.PermissionDenied):
        code, status_code, message, details = (
            ErrorCode.PERMISSION_DENIED,
            403,
            "You don't have permission to do this.",
            {},
        )
    elif isinstance(exc, drf_exc.NotFound):
        code, status_code, message, details = ErrorCode.NOT_FOUND, 404, "Not found.", {}
    elif isinstance(exc, drf_exc.MethodNotAllowed):
        code, status_code, message, details = (
            ErrorCode.METHOD_NOT_ALLOWED,
            405,
            str(exc.detail),
            {},
        )
    elif isinstance(exc, drf_exc.UnsupportedMediaType):
        code, status_code, message, details = (
            ErrorCode.UNSUPPORTED_MEDIA_TYPE,
            415,
            str(exc.detail),
            {},
        )
    elif isinstance(exc, drf_exc.Throttled):
        code, status_code = ErrorCode.THROTTLED, 429
        message, details = "Too many requests. Please wait and try again.", {}
        wait = getattr(exc, "wait", None)  # set by DRF; missing from the type stubs
        if wait is not None:  # DRF already rounds wait up to whole seconds
            headers["Retry-After"] = str(int(wait))
            details = {"retry_after_seconds": int(wait)}
    elif isinstance(exc, drf_exc.APIException):
        code = str(exc.default_code)
        status_code, message, details = exc.status_code, str(exc.detail), {}
    else:
        logger.exception("Unhandled API exception")
        code, status_code = ErrorCode.SERVER_ERROR, 500
        message, details = "Something went wrong. Please try again.", {}

    set_rollback()
    return Response(error_body(code, message, details), status=status_code, headers=headers)


# --- Non-DRF views (Django handler404/handler500, unknown tenant host) -------------------


def json_error(code: str, message: str, details: dict[str, Any] | None = None) -> JsonResponse:
    """The error envelope as a plain Django response, for middleware (outside DRF)."""
    return JsonResponse(error_body(code, message, details), status=DEFAULT_STATUS.get(code, 400))


def tenant_not_found_view(request: HttpRequest) -> JsonResponse:
    # Same body as any other 404 so an unknown host reveals nothing (edge case T7).
    return JsonResponse(error_body(ErrorCode.NOT_FOUND, "Not found."), status=404)


def json_404_view(request: HttpRequest, exception: Exception | None = None) -> JsonResponse:
    return JsonResponse(error_body(ErrorCode.NOT_FOUND, "Not found."), status=404)


def json_500_view(request: HttpRequest) -> JsonResponse:
    return JsonResponse(
        error_body(ErrorCode.SERVER_ERROR, "Something went wrong. Please try again."),
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
