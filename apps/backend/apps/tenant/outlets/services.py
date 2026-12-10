"""Outlets, areas, tables and kitchen stations: every change goes through here.

Each function runs in one transaction, locks the row it changes, checks its ``version``
(409 if someone else saved first, common/versioning.py) and writes an audit event.

Rules (build plan §7):
- A new outlet gets its settings (with the §16 defaults), a default "Kitchen" station
  and invoice series for the current financial year.
- An outlet with open orders can't be deactivated (S5), nor the last active outlet.
- A table is never deleted, only deactivated, and not while it is occupied (S6).
- Each active outlet has exactly one default station. The default can't be deactivated;
  deactivating another station sends its items back to the default (S7).
- Changing the business-day cut-off only affects records created afterwards (S10): the
  response carries a warning saying so.
"""

from __future__ import annotations

from datetime import time
from functools import cache
from typing import Any
from zoneinfo import available_timezones

from django.db import transaction
from django.db.models import Model
from django.http import HttpRequest

from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from apps.tenant.outlets import guards
from apps.tenant.outlets.models import Area, KitchenStation, Outlet, RestaurantTable
from common.changes import diff, snapshot
from common.errors import ApiError, ErrorCode
from common.india import PINCODE_PATTERN, STATE_CODES, gstin_errors, normalize_gstin
from common.validation import field_error, field_errors
from common.versioning import bump_and_save, lock_versioned

OUTLET_FIELDS = [
    "code",
    "name",
    "address",
    "city",
    "state_code",
    "pincode",
    "gstin",
    "phone",
    "timezone",
    "business_day_cutoff",
    "opening_hours",
    "is_active",
]
AREA_FIELDS = ["name", "sort_order", "is_active"]
TABLE_FIELDS = ["code", "area", "seats", "sort_order", "is_active"]
STATION_FIELDS = ["name", "is_default", "sort_order", "is_active"]
CUTOFF_WARNING = (
    "The new business-day cut-off applies to orders and bills from now on. Earlier "
    "records keep the business date they were given."
)


@cache
def _timezones() -> frozenset[str]:
    return frozenset(available_timezones())


def _clean_outlet(data: dict[str, Any], current: Outlet | None) -> dict[str, Any]:
    clean = dict(data)
    errors: dict[str, list[str]] = {}
    if "code" in clean:
        clean["code"] = str(clean["code"]).strip().upper()
        if not clean["code"].replace("-", "").isalnum():
            errors["code"] = ["Use letters, digits and hyphens only."]
    if "gstin" in clean:
        clean["gstin"] = normalize_gstin(clean["gstin"])
    state = clean.get("state_code", current.state_code if current else "")
    if state and state not in STATE_CODES:
        errors["state_code"] = ["Unknown GST state code."]
    gstin = clean.get("gstin", current.gstin if current else "")
    changed_gst = "gstin" in clean or "state_code" in clean
    if gstin and changed_gst and (problems := gstin_errors(gstin, state)):
        errors["gstin"] = problems
    if clean.get("pincode") and not PINCODE_PATTERN.match(clean["pincode"]):
        errors["pincode"] = ["Enter a 6-digit PIN code."]
    if "timezone" in clean and clean["timezone"] not in _timezones():
        errors["timezone"] = ["Unknown time zone, e.g. Asia/Kolkata."]
    if errors:
        raise field_errors(errors)
    return clean


# --- Outlets ---------------------------------------------------------------------------


@transaction.atomic
def create_outlet(
    request: HttpRequest | None, data: dict[str, Any], *, actor_user_id: int | None = None
) -> Outlet:
    from apps.tenant.restaurant.services import ensure_outlet_setup

    clean = _clean_outlet(data, None)
    clean.pop("is_active", None)
    if Outlet.objects.filter(code=clean["code"]).exists():
        raise field_error("code", "Another outlet already uses this code.")
    outlet = Outlet.objects.create(**clean, created_by_id=actor_user_id)
    ensure_outlet_setup(outlet)
    record_event(
        actions.OUTLET_CREATED,
        request=request,
        actor_user_id=actor_user_id,
        outlet_id=outlet.pk,
        target_type="outlet",
        target_id=outlet.public_id,
        after=snapshot(outlet, OUTLET_FIELDS),
    )
    return outlet


@transaction.atomic
def update_outlet(
    request: HttpRequest | None, public_id: Any, version: int | None, data: dict[str, Any]
) -> tuple[Outlet, list[str]]:
    """Returns the outlet and warnings to show the user."""
    outlet = lock_versioned(Outlet.objects.all(), public_id, version)
    clean = _clean_outlet(data, outlet)
    warnings: list[str] = []
    if (
        "code" in clean
        and clean["code"] != outlet.code
        and Outlet.objects.filter(code=clean["code"]).exclude(pk=outlet.pk).exists()
    ):
        raise field_error("code", "Another outlet already uses this code.")
    if clean.get("is_active") is False and outlet.is_active:
        _check_can_deactivate_outlet(outlet)
    cutoff = clean.get("business_day_cutoff")
    if isinstance(cutoff, time) and cutoff != outlet.business_day_cutoff:
        warnings.append(CUTOFF_WARNING)

    before = snapshot(outlet, OUTLET_FIELDS)
    for key, value in clean.items():
        setattr(outlet, key, value)
    bump_and_save(outlet)
    changed = diff(before, snapshot(outlet, OUTLET_FIELDS))
    if changed["after"]:
        action = actions.OUTLET_UPDATED
        if "is_active" in changed["after"]:
            action = actions.OUTLET_REACTIVATED if outlet.is_active else actions.OUTLET_DEACTIVATED
        record_event(
            action,
            request=request,
            outlet_id=outlet.pk,
            target_type="outlet",
            target_id=outlet.public_id,
            **changed,
        )
    return outlet, warnings


def _check_can_deactivate_outlet(outlet: Outlet) -> None:
    if not Outlet.objects.filter(is_active=True).exclude(pk=outlet.pk).exists():
        raise ApiError(
            ErrorCode.INVALID_TRANSITION, "The business needs at least one active outlet."
        )
    if reasons := guards.reasons_blocking("outlet", outlet):
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "This outlet can't be deactivated yet: " + "; ".join(reasons),
            details={"reasons": reasons},
        )


# --- Areas -----------------------------------------------------------------------------


def _active_outlet(outlet: Outlet) -> None:
    if not outlet.is_active:
        raise ApiError(ErrorCode.INVALID_TRANSITION, "This outlet is deactivated.")


@transaction.atomic
def create_area(request: HttpRequest | None, outlet: Outlet, data: dict[str, Any]) -> Area:
    _active_outlet(outlet)
    if Area.objects.filter(outlet=outlet, name__iexact=data["name"], is_active=True).exists():
        raise field_error("name", "This outlet already has an area with this name.")
    area = Area.objects.create(outlet=outlet, created_by_id=_actor(request), **data)
    record_event(
        actions.AREA_CREATED,
        request=request,
        outlet_id=outlet.pk,
        target_type="area",
        target_id=area.public_id,
        after=snapshot(area, AREA_FIELDS),
    )
    return area


@transaction.atomic
def update_area(request: HttpRequest | None, area: Area, version: int | None, data: dict) -> Area:
    area = lock_versioned(Area.objects.all(), area.public_id, version)
    name = data.get("name", area.name)
    if data.get("is_active", area.is_active) and (
        Area.objects.filter(outlet_id=area.outlet_id, name__iexact=name, is_active=True)
        .exclude(pk=area.pk)
        .exists()
    ):
        raise field_error("name", "This outlet already has an area with this name.")
    if data.get("is_active") is False and area.tables.filter(is_active=True).exists():
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "Move or deactivate the tables in this area first.",
        )
    return _save_with_audit(request, area, data, AREA_FIELDS, actions.AREA_UPDATED, "area")


# --- Tables ----------------------------------------------------------------------------


def _check_area(outlet_id: int, area: Area | None) -> None:
    if area is not None and (area.outlet_id != outlet_id or not area.is_active):
        raise field_error("area", "Choose an active area of the same outlet.")


def _table_code_taken(outlet_id: int, code: str, exclude_pk: int | None = None) -> bool:
    qs = RestaurantTable.objects.filter(outlet_id=outlet_id, code__iexact=code, is_active=True)
    return qs.exclude(pk=exclude_pk).exists() if exclude_pk else qs.exists()


@transaction.atomic
def create_table(
    request: HttpRequest | None, outlet: Outlet, data: dict[str, Any]
) -> RestaurantTable:
    _active_outlet(outlet)
    _check_area(outlet.pk, data.get("area"))
    data = {**data, "code": data["code"].strip()}
    if _table_code_taken(outlet.pk, data["code"]):
        raise field_error("code", "This outlet already has a table with this code.")
    table = RestaurantTable.objects.create(outlet=outlet, created_by_id=_actor(request), **data)
    record_event(
        actions.TABLE_CREATED,
        request=request,
        outlet_id=outlet.pk,
        target_type="table",
        target_id=table.public_id,
        after=snapshot(table, TABLE_FIELDS),
    )
    return table


@transaction.atomic
def update_table(
    request: HttpRequest | None, table: RestaurantTable, version: int | None, data: dict
) -> RestaurantTable:
    table = lock_versioned(RestaurantTable.objects.all(), table.public_id, version)
    if "area" in data:
        _check_area(table.outlet_id, data["area"])
    if "code" in data:
        data = {**data, "code": data["code"].strip()}
    becomes_active = data.get("is_active", table.is_active)
    if becomes_active and _table_code_taken(
        table.outlet_id, data.get("code", table.code), exclude_pk=table.pk
    ):
        raise field_error("code", "This outlet already has a table with this code.")
    removing = data.get("is_active") is False and table.is_active
    if removing and (reasons := guards.reasons_blocking("table", table)):
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "This table can't be removed yet: " + "; ".join(reasons),
            details={"reasons": reasons},
        )
    return _save_with_audit(request, table, data, TABLE_FIELDS, actions.TABLE_UPDATED, "table")


# --- Kitchen stations ------------------------------------------------------------------


@transaction.atomic
def create_station(
    request: HttpRequest | None, outlet: Outlet, data: dict[str, Any]
) -> KitchenStation:
    _active_outlet(outlet)
    data = dict(data)
    make_default = data.pop("is_default", False)
    if KitchenStation.objects.filter(
        outlet=outlet, name__iexact=data["name"], is_active=True
    ).exists():
        raise field_error("name", "This outlet already has a station with this name.")
    station = KitchenStation.objects.create(outlet=outlet, created_by_id=_actor(request), **data)
    if make_default:
        _make_default(station)
    record_event(
        actions.STATION_CREATED,
        request=request,
        outlet_id=outlet.pk,
        target_type="station",
        target_id=station.public_id,
        after=snapshot(station, STATION_FIELDS),
    )
    return station


def _make_default(station: KitchenStation) -> None:
    KitchenStation.objects.filter(outlet_id=station.outlet_id, is_default=True).exclude(
        pk=station.pk
    ).update(is_default=False)
    station.is_default = True
    station.save(update_fields=["is_default", "updated_at"])


@transaction.atomic
def update_station(
    request: HttpRequest | None, station: KitchenStation, version: int | None, data: dict
) -> KitchenStation:
    from apps.tenant.menu.models import OutletMenuItem
    from apps.tenant.menu.services import bump_menu_revision

    station = lock_versioned(KitchenStation.objects.all(), station.public_id, version)
    data = dict(data)
    if data.get("is_default") is False and station.is_default:
        raise field_error(
            "is_default", "Make another station the default instead; one must stay default."
        )
    if data.get("is_active") is False and station.is_default:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "The default station can't be removed. Make another station the default first.",
        )
    name = data.get("name", station.name)
    if data.get("is_active", station.is_active) and (
        KitchenStation.objects.filter(
            outlet_id=station.outlet_id, name__iexact=name, is_active=True
        )
        .exclude(pk=station.pk)
        .exists()
    ):
        raise field_error("name", "This outlet already has a station with this name.")
    if data.pop("is_default", False) and not station.is_default:
        if not data.get("is_active", station.is_active):
            raise field_error("is_default", "Only an active station can be the default.")
        _make_default(station)
    moved = 0
    if data.get("is_active") is False and station.is_active:
        # S7: its items fall back to the outlet's default station.
        moved = OutletMenuItem.objects.filter(station=station).update(station=None)
        bump_menu_revision()
    result = _save_with_audit(
        request,
        station,
        data,
        STATION_FIELDS,
        actions.STATION_UPDATED,
        "station",
        extra={"items_moved_to_default": moved} if moved else None,
    )
    bump_menu_revision()  # station names travel in the POS menu payload
    return result


def default_station(outlet_id: int) -> KitchenStation | None:
    return KitchenStation.objects.filter(outlet_id=outlet_id, is_default=True).first()


# --- Shared ----------------------------------------------------------------------------


def _actor(request: HttpRequest | None) -> int | None:
    from apps.tenant.access.context import get_access

    access = get_access(request) if request is not None else None
    return access.user_id if access else None


def _save_with_audit[T: Model](
    request: HttpRequest | None,
    obj: T,
    data: dict[str, Any],
    fields: list[str],
    action: str,
    target_type: str,
    extra: dict[str, Any] | None = None,
) -> T:
    before = snapshot(obj, fields)
    for key, value in data.items():
        setattr(obj, key, value)
    bump_and_save(obj)
    changed = diff(before, snapshot(obj, fields))
    if changed["after"] or extra:
        record_event(
            action,
            request=request,
            outlet_id=getattr(obj, "outlet_id", None),
            target_type=target_type,
            target_id=getattr(obj, "public_id", ""),
            data=extra,
            **changed,
        )
    return obj
