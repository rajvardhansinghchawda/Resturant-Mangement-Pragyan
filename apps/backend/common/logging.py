"""Request IDs and structured log context.

Every log line carries ``request_id`` and ``tenant`` (the active schema), per PRD §6.1.
The request ID comes from a valid incoming ``X-Request-ID`` (so the proxy and
frontend can correlate) or is generated, and is echoed on the response.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Callable
from contextvars import ContextVar

from django.db import connection
from django.http import HttpRequest, HttpResponse

REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

access_logger = logging.getLogger("ros.access")


def get_request_id() -> str | None:
    return _request_id.get()


def new_request_id() -> str:
    return uuid.uuid4().hex


def current_schema() -> str | None:
    return getattr(connection, "schema_name", None)


class ContextFilter(logging.Filter):
    """Adds request_id and tenant to every record (used by the JSON formatter)."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_request_id()
        try:
            record.tenant = current_schema()
        except Exception:  # never let logging break a request
            record.tenant = None
        return True


class RequestIdMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = incoming if _VALID_REQUEST_ID.match(incoming) else new_request_id()
        token = _request_id.set(request_id)
        request.request_id = request_id  # type: ignore[attr-defined]
        started = time.perf_counter()
        try:
            response = self.get_response(request)
            response[REQUEST_ID_HEADER] = request_id
            access_logger.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            return response
        finally:
            _request_id.reset(token)
