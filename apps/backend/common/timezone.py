"""API timestamps are UTC (docs/API_CONTRACT.md: ``"2026-12-08T13:35:00Z"``).

DRF renders datetimes in Django's *current* time zone, which defaults to TIME_ZONE
(Asia/Kolkata, for display defaults and logs). For ``/api/`` requests we switch the
current zone to UTC; the frontend converts to the outlet's zone for display.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC

from django.http import HttpRequest, HttpResponse
from django.utils import timezone


class UtcApiMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if not request.path.startswith("/api/"):
            return self.get_response(request)
        timezone.activate(UTC)
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()
