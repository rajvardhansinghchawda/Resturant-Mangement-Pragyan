"""Day-end closes (tenant schema). Build plan §11, report R9.

Reports store nothing: they are summed from invoices, payments and the stock ledger each
time. The one thing kept is the day-end close, with the figures exactly as they were at
that moment, so a later change (a void the next morning, edge case RP2) can be shown as
"revised after close" instead of silently replacing what the owner signed off.
"""

from __future__ import annotations

import uuid

from django.db import models


class DayClose(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    business_date = models.DateField()
    closed_at = models.DateTimeField()
    closed_by_id = models.BigIntegerField(null=True, blank=True)
    note = models.CharField(max_length=500, blank=True)
    # [{"order": "<uuid>", "order_no": 12, "reason": "Pays tomorrow"}]
    carried_orders = models.JSONField(default=list, blank=True)
    summary = models.JSONField(default=dict)  # the figures at the moment of closing
    printed_count = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-business_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["outlet", "business_date"], name="reports_one_close_per_day"
            ),
        ]

    def __str__(self) -> str:
        return f"Day close {self.business_date} of outlet {self.outlet_id}"
