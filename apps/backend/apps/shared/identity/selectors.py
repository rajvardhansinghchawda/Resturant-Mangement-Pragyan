"""Reads of public-schema identity data for tenant code (ADR 0002: tenant tables hold
user ids as plain values, and look users up through here, never with a join)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from apps.shared.identity.models import User


def users_by_id(ids: Iterable[int | None]) -> dict[int, dict[str, Any]]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    return {
        row["id"]: dict(row)
        for row in User.objects.filter(id__in=wanted).values(
            "id", "public_id", "email", "full_name"
        )
    }
