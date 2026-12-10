"""Checks other modules plug in before an outlet or table is deactivated.

Build plan edge cases S5 (outlet with open orders) and S6 (occupied table). Orders
arrive in Sprint 3, so the orders app will register a check here, for example::

    guards.register("outlet", lambda outlet: "3 orders are still open" if ... else None)

A check returns None when all is well, or a sentence saying why it can't be done. With
nothing registered (Sprint 2), deactivation is always allowed.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Check = Callable[[Any], str | None]
_checks: dict[str, list[Check]] = {"outlet": [], "table": []}


def register(kind: str, check: Check) -> None:
    _checks[kind].append(check)


def unregister(kind: str, check: Check) -> None:
    _checks[kind].remove(check)


def reasons_blocking(kind: str, obj: Any) -> list[str]:
    return [reason for check in _checks[kind] if (reason := check(obj))]
