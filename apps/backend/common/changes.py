"""Before/after snapshots for audit events (build plan §6.10).

    before = snapshot(item, FIELDS)
    ... apply changes ...
    after = snapshot(item, FIELDS)
    changed = diff(before, after)      # only the fields that changed, both sides
    if changed:
        record_event(..., before=changed["before"], after=changed["after"])

Values are made JSON-safe: Decimal -> "280.00"-style strings, dates/times -> ISO,
related objects -> their primary key.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, TypedDict
from uuid import UUID


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    return value


def snapshot(obj: Any, fields: Iterable[str]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name in fields:
        field = obj._meta.get_field(name)
        attname = getattr(field, "attname", name)  # FK -> "<name>_id"
        result[name] = _plain(getattr(obj, attname))
    return result


class Change(TypedDict):
    before: dict[str, Any]
    after: dict[str, Any]


def diff(before: dict[str, Any], after: dict[str, Any]) -> Change:
    keys = [k for k in after if before.get(k) != after.get(k)]
    return {"before": {k: before.get(k) for k in keys}, "after": {k: after[k] for k in keys}}
