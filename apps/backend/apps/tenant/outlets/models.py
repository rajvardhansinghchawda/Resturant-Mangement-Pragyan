"""Outlets: the physical branches of one restaurant business (tenant schema).

Build plan §7, PRD §14.1, SET-02/SET-03.

- ``Outlet``: a branch. Its code is short and upper case ("MAIN"); its own GSTIN, if
  set, overrides the business GSTIN on its invoices. Its time zone and business-day
  cut-off decide which "day" a late-night bill belongs to (common/business_date.py).
- ``Area``: a part of the floor ("Ground floor", "Terrace"), only for grouping tables.
- ``RestaurantTable``: a table guests sit at. Whether it is free or occupied is worked
  out from open orders (Sprint 3), never typed in, so there is no status column.
- ``KitchenStation``: where a kitchen ticket (KOT) is sent ("Kitchen", "Tandoor",
  "Bar"). Each active outlet has exactly one default station; items that aren't mapped
  to a station go there.

Nothing here is ever hard-deleted: rows are deactivated (``is_active=False``) so old
orders and invoices can still point at them.
"""

import secrets
import uuid
from datetime import time

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

DEFAULT_TIMEZONE = "Asia/Kolkata"
DEFAULT_CUTOFF = time(4, 0)


def new_qr_token() -> str:
    return secrets.token_urlsafe(16)


class Outlet(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    code = models.CharField(max_length=20, unique=True)  # short, upper case, e.g. "MAIN"
    name = models.CharField(max_length=120)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=80, blank=True)
    state_code = models.CharField(max_length=2, blank=True)  # GST state code, e.g. "23"
    pincode = models.CharField(max_length=6, blank=True)
    gstin = models.CharField(max_length=15, blank=True)  # blank = use the business GSTIN
    phone = models.CharField(max_length=20, blank=True)
    timezone = models.CharField(max_length=64, default=DEFAULT_TIMEZONE)
    business_day_cutoff = models.TimeField(default=DEFAULT_CUTOFF)
    # {"mon": [["11:00", "23:00"]], ...}; shown to staff, not enforced in Phase 1.
    opening_hours = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)  # soft delete: outlets are never deleted
    version = models.PositiveIntegerField(default=1)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class Area(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey(Outlet, on_delete=models.PROTECT, related_name="areas")
    name = models.CharField(max_length=60)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["outlet_id", "sort_order", "name", "id"]
        constraints = [
            models.UniqueConstraint(
                "outlet",
                Lower("name"),
                condition=Q(is_active=True),
                name="outlets_area_unique_active_name",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class RestaurantTable(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey(Outlet, on_delete=models.PROTECT, related_name="tables")
    area = models.ForeignKey(
        Area, on_delete=models.PROTECT, null=True, blank=True, related_name="tables"
    )
    code = models.CharField(max_length=20)  # what staff call it: "T1", "Terrace 2"
    seats = models.PositiveSmallIntegerField(default=4)
    sort_order = models.PositiveIntegerField(default=0)
    # For QR ordering later (PRD): a random token, not guessable from the table code.
    qr_token = models.CharField(max_length=32, unique=True, default=new_qr_token, editable=False)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["outlet_id", "sort_order", "code", "id"]
        constraints = [
            # A removed table keeps its code (old orders show it); a new one may reuse it.
            models.UniqueConstraint(
                "outlet",
                Lower("code"),
                condition=Q(is_active=True),
                name="outlets_table_unique_active_code",
            ),
            models.CheckConstraint(condition=Q(seats__gte=1), name="outlets_table_seats_gte_1"),
        ]

    def __str__(self) -> str:
        return self.code


class KitchenStation(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey(Outlet, on_delete=models.PROTECT, related_name="stations")
    name = models.CharField(max_length=60)
    is_default = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["outlet_id", "sort_order", "name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["outlet"],
                condition=Q(is_default=True, is_active=True),
                name="outlets_station_one_default_per_outlet",
            ),
            models.UniqueConstraint(
                "outlet",
                Lower("name"),
                condition=Q(is_active=True),
                name="outlets_station_unique_active_name",
            ),
            # The default station can't be deactivated (edge case S7).
            models.CheckConstraint(
                condition=~Q(is_default=True, is_active=False),
                name="outlets_station_default_is_active",
            ),
        ]

    def __str__(self) -> str:
        return self.name
