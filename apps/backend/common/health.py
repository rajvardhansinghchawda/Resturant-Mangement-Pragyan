"""Liveness and readiness probes.

Answered in middleware, before tenant resolution, so container probes work on any
host and before the public tenant exists. They reveal nothing but up/down.

    GET /api/v1/health/live   -> 200 while the process can serve requests
    GET /api/v1/health/ready  -> 200 when PostgreSQL and Redis answer, else 503
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import redis
from django.conf import settings
from django.db import connection
from django.http import HttpRequest, HttpResponse, JsonResponse

logger = logging.getLogger(__name__)

LIVE_PATH = "/api/v1/health/live"
READY_PATH = "/api/v1/health/ready"


def _check_database() -> bool:
    try:
        connection.ensure_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return True
    except Exception:
        logger.warning("Readiness: database check failed", exc_info=True)
        return False


def _check_redis() -> bool:
    try:
        client = redis.Redis.from_url(
            settings.REDIS_URL, socket_connect_timeout=2, socket_timeout=2
        )
        return bool(client.ping())
    except Exception:
        logger.warning("Readiness: redis check failed", exc_info=True)
        return False


def readiness() -> tuple[bool, dict[str, str]]:
    checks = {
        "database": "ok" if _check_database() else "fail",
        "redis": "ok" if _check_redis() else "fail",
    }
    return all(v == "ok" for v in checks.values()), checks


class HealthCheckMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        path = request.path.rstrip("/")
        if path == LIVE_PATH and request.method in ("GET", "HEAD"):
            return JsonResponse({"status": "ok"})
        if path == READY_PATH and request.method in ("GET", "HEAD"):
            ok, checks = readiness()
            return JsonResponse(
                {"status": "ok" if ok else "fail", "checks": checks},
                status=200 if ok else 503,
            )
        return self.get_response(request)
