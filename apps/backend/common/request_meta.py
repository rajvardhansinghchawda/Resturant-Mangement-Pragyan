"""Facts about the incoming request that several apps need: client IP, user agent, host.

The backend is reachable only through the proxy (Caddy), which appends the real client
address to ``X-Forwarded-For``. So the client IP is the LAST entry of that header, the
same rule DRF uses with ``NUM_PROXIES = 1``. A client can prepend fake entries, never
replace the last one.
"""

from __future__ import annotations

from django.conf import settings
from django.http import HttpRequest


def client_ip(request: HttpRequest) -> str | None:
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        last = forwarded.split(",")[-1].strip()
        if last:
            return str(last)
    addr = request.META.get("REMOTE_ADDR")
    return str(addr) if addr else None


def user_agent(request: HttpRequest) -> str:
    return str(request.META.get("HTTP_USER_AGENT", ""))[:300]


def hostname(request: HttpRequest) -> str:
    """Host without the port, lowercased."""
    return request.get_host().split(":")[0].lower()


def admin_hostname() -> str:
    return f"{settings.ADMIN_SUBDOMAIN}.{settings.BASE_DOMAIN}".lower()


def is_admin_host(request: HttpRequest) -> bool:
    """The Superadmin host (admin.<BASE_DOMAIN>). The only public host with a login."""
    return hostname(request) == admin_hostname()


def app_url(domain: str, path: str) -> str:
    """Absolute URL on a tenant host, for links sent by email outside a request."""
    port = f":{settings.APP_PORT}" if settings.APP_PORT else ""
    return f"{settings.APP_SCHEME}://{domain}{port}{path}"
