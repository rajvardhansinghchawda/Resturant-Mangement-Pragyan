"""Business date (build plan §6.4).

A restaurant's "day" doesn't end at midnight: a bill at 01:30 belongs to the evening
before. Each outlet has a cut-off time (default 04:00) in its own time zone:

    business_date = (local time - cutoff).date()

So with a 04:00 cut-off, 03:59 on 10 Dec is business date 9 Dec, and 04:00 is 10 Dec.
Every sales record stores the business date it was given when it was created; changing
the cut-off later only affects new records (edge case S10).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.utils import timezone

DEFAULT_CUTOFF = time(4, 0)
DEFAULT_TIMEZONE = "Asia/Kolkata"


def business_date(at: datetime, tz_name: str, cutoff: time = DEFAULT_CUTOFF) -> date:
    """The business date of the aware datetime ``at`` for a place in ``tz_name``."""
    if timezone.is_naive(at):
        raise ValueError("business_date needs an aware datetime")
    local = at.astimezone(ZoneInfo(tz_name))
    shift = timedelta(hours=cutoff.hour, minutes=cutoff.minute, seconds=cutoff.second)
    return (local - shift).date()


def outlet_business_date(outlet: Any, at: datetime | None = None) -> date:
    """Business date for an Outlet (its time zone and cut-off) at ``at`` (default: now)."""
    return business_date(
        at or timezone.now(),
        outlet.timezone or DEFAULT_TIMEZONE,
        outlet.business_day_cutoff or DEFAULT_CUTOFF,
    )
