"""Optimistic concurrency for master data (build plan §6.3).

Editable master records (menu items, settings, outlets...) carry an integer ``version``.
A client sends back the version it loaded; if someone else saved in between, the
versions differ and the save is refused with 409 ``concurrent_update`` instead of
silently overwriting their change. The client reloads and tries again.

    item = lock_versioned(MenuItem.objects.all(), public_id, data["version"])
    ... change fields ...
    bump_and_save(item)
"""

from __future__ import annotations

from typing import Any

from django.db.models import Model, QuerySet

from common.errors import ApiError, ErrorCode


def lock_versioned[M: Model](qs: QuerySet[M], public_id: Any, version: int | None) -> M:
    """The row, locked until the transaction ends. 404 if missing; 409 if ``version``
    is not the stored one. Call inside ``transaction.atomic``."""
    obj = qs.select_for_update().filter(public_id=public_id).first()
    if obj is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    check_version(obj, version)
    return obj


def check_version(obj: Any, version: int | None) -> None:
    if version is None:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "Some fields are invalid.",
            details={"field_errors": {"version": ["Send the version you loaded."]}},
        )
    if int(obj.version) != int(version):
        raise ApiError(
            ErrorCode.CONCURRENT_UPDATE,
            "Someone else changed this while you were editing. Reload and try again.",
            details={"current_version": obj.version},
        )


def bump_and_save(obj: Any, update_fields: list[str] | None = None) -> None:
    obj.version += 1
    if update_fields is not None:
        obj.save(update_fields=[*update_fields, "version", "updated_at"])
    else:
        obj.save()
