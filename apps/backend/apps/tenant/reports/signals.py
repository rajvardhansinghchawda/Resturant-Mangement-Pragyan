"""Drop the cached dashboard when money moves (build plan §13.3).

A bill, a payment or a credit note saved for an outlet gives that outlet a new cache
version once the transaction commits, so the next dashboard read is worked out again.
Order and stock counts are not watched: the 60-second lifetime covers them.
"""

from __future__ import annotations

from typing import Any

from django.db import transaction
from django.db.models.signals import post_save

from apps.tenant.reports.dashboard import invalidate


def _money_moved(sender: Any, instance: Any, **kwargs: Any) -> None:
    outlet_id = instance.outlet_id
    transaction.on_commit(lambda: invalidate(outlet_id))


def connect() -> None:
    from apps.tenant.billing.models import CreditNote, Invoice, Payment

    for model in (Invoice, Payment, CreditNote):
        post_save.connect(_money_moved, sender=model, dispatch_uid=f"dashboard-{model.__name__}")
