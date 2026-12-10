"""Login lockout (PRD AUTH-09): 5 failures in 15 minutes per IP, or per account, blocks
further attempts from that IP / for that account until the window ends.

Counters live in Redis (the default cache). Cache keys already include the tenant
schema (``django_tenants.cache.make_key``), so the limits are per tenant host. That is
safe: a wrong password and "right password but no membership here" give the same
answer, so trying an account on another tenant's host reveals nothing.

Redis is disposable: if it restarts, counters reset. That only ever loosens the limit
briefly; it never locks anyone out wrongly.
"""

from __future__ import annotations

import hashlib
import time

from django.core.cache import cache

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60


def _keys(ip: str | None, email: str) -> list[str]:
    keys = [f"login-fail:acct:{hashlib.sha256(email.encode()).hexdigest()}"]
    if ip:
        keys.append(f"login-fail:ip:{ip}")
    return keys


def seconds_locked(ip: str | None, email: str) -> int:
    """0 when login may be attempted; otherwise how many seconds to wait."""
    now = time.time()
    waits = [
        int(until - now) + 1
        for key in _keys(ip, email)
        if (until := cache.get(f"{key}:until")) is not None and until > now
    ]
    return max(waits, default=0)


def record_failure(ip: str | None, email: str) -> bool:
    """Count a failed attempt. True if this attempt reached the limit (now locked)."""
    reached = False
    for key in _keys(ip, email):
        cache.add(key, 0, WINDOW_SECONDS)  # starts the window on the first failure
        try:
            count = cache.incr(key)
        except ValueError:  # expired between add() and incr()
            cache.set(key, 1, WINDOW_SECONDS)
            count = 1
        if count >= MAX_FAILURES:
            cache.set(f"{key}:until", time.time() + WINDOW_SECONDS, WINDOW_SECONDS)
            cache.delete(key)  # the lock now holds; counting starts afresh after it
            reached = True
    return reached


def clear_account(email: str) -> None:
    """A successful login resets the account counter (the IP counter keeps running)."""
    cache.delete(_keys(None, email)[0])
