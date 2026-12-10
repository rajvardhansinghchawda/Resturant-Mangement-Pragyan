"""Restaurant set-up: profile, GST, invoice numbering, outlet settings, go-live checks.

Every change runs in one transaction and writes an audit event (build plan §6.10).

Rules (build plan §7):
- GSTIN: official pattern, first two digits = the state code (S8).
- Tax configurations and tax rates are effective-dated; two periods for the same scope
  may not overlap, and the error names the period it clashes with (S2). A new rate
  applies from its ``effective_from`` date on (S1); ``close_previous`` ends the current
  open-ended period the day before, the usual way to say "new rate from 1 October".
- Any change to tax set-up clears the "Tax setup verified" tick: someone has to look at
  it again before go-live.
- An invoice prefix can be changed only before the first number of that financial year
  is used (S3). The financial year comes from the moment of issue (S4).
- Composition dealers issue a "Bill of Supply" without tax lines, and unregistered
  businesses show no GSTIN and no tax; both may still charge service charge (S9). The
  tax engine (Sprint 4) reads ``tax_configuration_for``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.http import HttpRequest
from django.utils import timezone

from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from apps.tenant.outlets.models import KitchenStation, Outlet
from apps.tenant.restaurant.models import (
    PAYMENT_METHODS,
    InvoiceSeries,
    OutletSettings,
    RegistrationType,
    RestaurantProfile,
    TaxCategory,
    TaxConfiguration,
    TaxRate,
)
from common.changes import diff, snapshot
from common.errors import ApiError, ErrorCode
from common.india import (
    FSSAI_PATTERN,
    HSN_SAC_PATTERN,
    PINCODE_PATTERN,
    STATE_CODES,
    gstin_errors,
    normalize_gstin,
)
from common.numbering import (
    MAX_NUMBER,
    financial_year,
    format_number,
    prefix_errors,
)
from common.numbering import default_prefixes as _default_prefixes
from common.validation import field_error, field_errors
from common.versioning import bump_and_save, check_version, lock_versioned

COLOR_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")

PROFILE_FIELDS = [
    "legal_name",
    "brand_name",
    "logo_url",
    "brand_color",
    "gstin",
    "state_code",
    "address",
    "city",
    "pincode",
    "fssai_no",
    "phone",
    "email",
    "timezone",
]
TAX_CONFIG_FIELDS = [
    "outlet",
    "registration_type",
    "prices_include_tax",
    "effective_from",
    "effective_to",
]
TAX_CATEGORY_FIELDS = ["name", "hsn_sac", "description", "is_active", "is_template"]
TAX_RATE_FIELDS = ["cgst", "sgst", "igst", "cess", "effective_from", "effective_to"]
SETTINGS_FIELDS = [
    "rounding",
    "service_charge_enabled",
    "service_charge_pct",
    "service_charge_removable",
    "service_charge_tax_category",
    "invoice_footer_text",
    "cashier_discount_limit_pct",
    "manager_discount_limit_pct",
    "cashier_cancel_window_min",
    "wastage_approval_value",
    "adjustment_approval_value",
    "cash_variance_approval",
    "consumption_trigger",
    "negative_stock_policy",
    "low_stock_digest_time",
    "kot_age_amber_min",
    "kot_age_red_min",
    "kitchen_display_enabled",
    "auto_print_kot",
    "auto_print_bill",
    "payment_methods",
]


# --- Profile ---------------------------------------------------------------------------


def get_profile() -> RestaurantProfile:
    profile, _ = RestaurantProfile.objects.get_or_create(singleton=True)
    return profile


def _clean_profile(data: dict[str, Any], current: RestaurantProfile) -> dict[str, Any]:
    clean = dict(data)
    errors: dict[str, list[str]] = {}
    if "gstin" in clean:
        clean["gstin"] = normalize_gstin(clean["gstin"])
    state = clean.get("state_code", current.state_code)
    if state and state not in STATE_CODES:
        errors["state_code"] = ["Unknown GST state code."]
    gstin = clean.get("gstin", current.gstin)
    if gstin and ("gstin" in clean or "state_code" in clean):
        if not state:
            errors["state_code"] = ["Choose the state the GSTIN is registered in."]
        elif problems := gstin_errors(gstin, state):
            errors["gstin"] = problems
    if clean.get("fssai_no") and not FSSAI_PATTERN.match(clean["fssai_no"]):
        errors["fssai_no"] = ["An FSSAI licence number has 14 digits."]
    if clean.get("pincode") and not PINCODE_PATTERN.match(clean["pincode"]):
        errors["pincode"] = ["Enter a 6-digit PIN code."]
    if clean.get("brand_color") and not COLOR_PATTERN.match(clean["brand_color"]):
        errors["brand_color"] = ["Use a hex colour like #B5452C."]
    if errors:
        raise field_errors(errors)
    return clean


@transaction.atomic
def update_profile(
    request: HttpRequest | None, version: int | None, data: dict[str, Any]
) -> RestaurantProfile:
    get_profile()  # make sure the row exists before locking it
    profile = RestaurantProfile.objects.select_for_update().get(singleton=True)
    check_version(profile, version)
    clean = _clean_profile(data, profile)
    before = snapshot(profile, PROFILE_FIELDS)
    for key, value in clean.items():
        setattr(profile, key, value)
    changed = diff(before, snapshot(profile, PROFILE_FIELDS))
    # A placeholder someone has now replaced is no longer a placeholder.
    profile.placeholder_fields = [
        f for f in profile.placeholder_fields if f not in changed["after"]
    ]
    bump_and_save(profile)
    if changed["after"]:
        record_event(actions.PROFILE_UPDATED, request=request, target_type="profile", **changed)
    return profile


@transaction.atomic
def set_tax_verified(request: HttpRequest | None, verified: bool) -> RestaurantProfile:
    from apps.tenant.access.context import get_access

    get_profile()
    profile = RestaurantProfile.objects.select_for_update().get(singleton=True)
    access = get_access(request) if request is not None else None
    if verified:
        profile.tax_verified_at = timezone.now()
        profile.tax_verified_by_id = access.user_id if access else None
        action = actions.TAX_VERIFIED
    else:
        profile.tax_verified_at = None
        profile.tax_verified_by_id = None
        action = actions.TAX_VERIFICATION_CLEARED
    bump_and_save(profile)
    record_event(action, request=request, target_type="profile", data={"source": "manual"})
    return profile


def _clear_tax_verification(request: HttpRequest | None, reason: str) -> None:
    profile = RestaurantProfile.objects.select_for_update().filter(singleton=True).first()
    if profile is None or profile.tax_verified_at is None:
        return
    profile.tax_verified_at = None
    profile.tax_verified_by_id = None
    bump_and_save(profile)
    record_event(
        actions.TAX_VERIFICATION_CLEARED,
        request=request,
        target_type="profile",
        data={"source": "tax_change", "reason": reason},
    )


# --- Effective dating ------------------------------------------------------------------


def _fmt(day: date | None) -> str:
    return f"{day.day} {day:%b %Y}" if day else "open-ended"


def _overlapping(qs: QuerySet, start: date, end: date | None) -> QuerySet:
    """Rows whose [effective_from, effective_to] overlaps [start, end]. NULL = no end."""
    clash = qs.filter(Q(effective_to__isnull=True) | Q(effective_to__gte=start))
    return clash.filter(effective_from__lte=end) if end else clash


def _period(row: Any) -> str:
    if row.effective_to is None:
        return f"from {_fmt(row.effective_from)} (open-ended)"
    return f"{_fmt(row.effective_from)} to {_fmt(row.effective_to)}"


def _check_dates(start: date, end: date | None) -> None:
    if end is not None and end < start:
        raise field_error("effective_to", "The end date can't be before the start date.")


def _resolve_overlap(
    qs: QuerySet, start: date, end: date | None, *, close_previous: bool, what: str
) -> list[Any]:
    """Raise S2 if [start, end] overlaps a row in ``qs``. With ``close_previous``, the one
    open-ended period that started earlier is ended the day before ``start`` instead.
    Returns the rows that were closed."""
    clashes = list(_overlapping(qs, start, end).order_by("effective_from"))
    closed: list[Any] = []
    if close_previous and clashes:
        first = clashes[0]
        if first.effective_to is None and first.effective_from < start and len(clashes) == 1:
            first.effective_to = start - timedelta(days=1)
            first.save(update_fields=["effective_to", "updated_at"])
            closed.append(first)
            clashes = []
    if clashes:
        raise field_error(
            "effective_from",
            f"These dates overlap the {what} in force {_period(clashes[0])}. "
            "End that one first, or choose other dates.",
        )
    return closed


# --- Tax configuration -----------------------------------------------------------------


def tax_configuration_for(outlet: Outlet | None, on: date) -> TaxConfiguration | None:
    """The configuration in force on ``on``: the outlet's own if it has one for that
    date, else the business default."""
    qs = TaxConfiguration.objects.filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=on), effective_from__lte=on
    )
    if outlet is not None:
        own = qs.filter(outlet=outlet).first()
        if own is not None:
            return own
    return qs.filter(outlet__isnull=True).first()


def _lock_tax_setup() -> None:
    """Serialise tax-setup writes: they lock the profile row first."""
    get_profile()
    RestaurantProfile.objects.select_for_update().get(singleton=True)


@transaction.atomic
def create_tax_configuration(
    request: HttpRequest | None, data: dict[str, Any], *, close_previous: bool = False
) -> TaxConfiguration:
    _lock_tax_setup()
    _check_dates(data["effective_from"], data.get("effective_to"))
    scope = TaxConfiguration.objects.filter(outlet=data.get("outlet"))
    closed = _resolve_overlap(
        scope,
        data["effective_from"],
        data.get("effective_to"),
        close_previous=close_previous,
        what="tax configuration",
    )
    config = TaxConfiguration.objects.create(created_by_id=_actor(request), **data)
    record_event(
        actions.TAX_CONFIG_CREATED,
        request=request,
        outlet_id=config.outlet_id,
        target_type="tax_configuration",
        target_id=config.public_id,
        after=snapshot(config, TAX_CONFIG_FIELDS),
        data={"closed_previous": [str(c.public_id) for c in closed]} if closed else None,
    )
    _clear_tax_verification(request, "tax configuration added")
    return config


@transaction.atomic
def update_tax_configuration(
    request: HttpRequest | None, public_id: Any, data: dict[str, Any]
) -> TaxConfiguration:
    _lock_tax_setup()
    config = TaxConfiguration.objects.select_for_update().filter(public_id=public_id).first()
    if config is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    start = data.get("effective_from", config.effective_from)
    end = data.get("effective_to", config.effective_to)
    _check_dates(start, end)
    scope = TaxConfiguration.objects.filter(outlet=config.outlet).exclude(pk=config.pk)
    _resolve_overlap(scope, start, end, close_previous=False, what="tax configuration")
    before = snapshot(config, TAX_CONFIG_FIELDS)
    for key, value in data.items():
        setattr(config, key, value)
    config.save()
    changed = diff(before, snapshot(config, TAX_CONFIG_FIELDS))
    if changed["after"]:
        record_event(
            actions.TAX_CONFIG_UPDATED,
            request=request,
            outlet_id=config.outlet_id,
            target_type="tax_configuration",
            target_id=config.public_id,
            **changed,
        )
        _clear_tax_verification(request, "tax configuration changed")
    return config


# --- Tax categories and rates ----------------------------------------------------------


def rate_for(category: TaxCategory, on: date) -> TaxRate | None:
    return (
        category.rates.filter(
            Q(effective_to__isnull=True) | Q(effective_to__gte=on), effective_from__lte=on
        )
        .order_by("-effective_from")
        .first()
    )


def _clean_category(data: dict[str, Any]) -> dict[str, Any]:
    clean = dict(data)
    if "name" in clean:
        clean["name"] = clean["name"].strip()
    if clean.get("hsn_sac") and not HSN_SAC_PATTERN.match(clean["hsn_sac"]):
        raise field_error("hsn_sac", "An HSN/SAC code has 4 to 8 digits.")
    return clean


@transaction.atomic
def create_tax_category(
    request: HttpRequest | None, data: dict[str, Any], rate: dict[str, Any] | None = None
) -> TaxCategory:
    _lock_tax_setup()
    clean = _clean_category(data)
    if TaxCategory.objects.filter(name__iexact=clean["name"]).exists():
        raise field_error("name", "A tax category with this name already exists.")
    category = TaxCategory.objects.create(created_by_id=_actor(request), **clean)
    record_event(
        actions.TAX_CATEGORY_CREATED,
        request=request,
        target_type="tax_category",
        target_id=category.public_id,
        after=snapshot(category, TAX_CATEGORY_FIELDS),
    )
    if rate is not None:
        _create_rate(request, category, rate, close_previous=False)
    _clear_tax_verification(request, "tax category added")
    return category


@transaction.atomic
def update_tax_category(
    request: HttpRequest | None, public_id: Any, version: int | None, data: dict[str, Any]
) -> TaxCategory:
    _lock_tax_setup()
    category = lock_versioned(TaxCategory.objects.all(), public_id, version)
    clean = _clean_category(data)
    if (
        "name" in clean
        and TaxCategory.objects.filter(name__iexact=clean["name"]).exclude(pk=category.pk).exists()
    ):
        raise field_error("name", "A tax category with this name already exists.")
    if clean.get("is_active") is False and category.menu_items.filter(is_active=True).exists():
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            "Active menu items use this tax category. Move them to another one first.",
        )
    before = snapshot(category, TAX_CATEGORY_FIELDS)
    for key, value in clean.items():
        setattr(category, key, value)
    category.is_template = False  # a person has looked at it and changed it
    bump_and_save(category)
    changed = diff(before, snapshot(category, TAX_CATEGORY_FIELDS))
    if changed["after"]:
        record_event(
            actions.TAX_CATEGORY_UPDATED,
            request=request,
            target_type="tax_category",
            target_id=category.public_id,
            **changed,
        )
        _clear_tax_verification(request, "tax category changed")
    return category


def _create_rate(
    request: HttpRequest | None,
    category: TaxCategory,
    data: dict[str, Any],
    *,
    close_previous: bool,
) -> TaxRate:
    _check_dates(data["effective_from"], data.get("effective_to"))
    closed = _resolve_overlap(
        category.rates.all(),
        data["effective_from"],
        data.get("effective_to"),
        close_previous=close_previous,
        what="rate",
    )
    rate = TaxRate.objects.create(category=category, created_by_id=_actor(request), **data)
    record_event(
        actions.TAX_RATE_CREATED,
        request=request,
        target_type="tax_rate",
        target_id=rate.public_id,
        after={**snapshot(rate, TAX_RATE_FIELDS), "category": category.name},
        data={"closed_previous": [str(c.public_id) for c in closed]} if closed else None,
    )
    return rate


@transaction.atomic
def create_tax_rate(
    request: HttpRequest | None,
    category_public_id: Any,
    data: dict[str, Any],
    *,
    close_previous: bool,
) -> TaxRate:
    _lock_tax_setup()
    category = TaxCategory.objects.select_for_update().filter(public_id=category_public_id).first()
    if category is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    rate = _create_rate(request, category, data, close_previous=close_previous)
    if category.is_template:
        category.is_template = False
        bump_and_save(category)
    _clear_tax_verification(request, "tax rate added")
    return rate


@transaction.atomic
def update_tax_rate(request: HttpRequest | None, public_id: Any, data: dict[str, Any]) -> TaxRate:
    _lock_tax_setup()
    rate = TaxRate.objects.select_for_update().filter(public_id=public_id).first()
    if rate is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    start = data.get("effective_from", rate.effective_from)
    end = data.get("effective_to", rate.effective_to)
    _check_dates(start, end)
    scope = TaxRate.objects.filter(category_id=rate.category_id).exclude(pk=rate.pk)
    _resolve_overlap(scope, start, end, close_previous=False, what="rate")
    before = snapshot(rate, TAX_RATE_FIELDS)
    for key, value in data.items():
        setattr(rate, key, value)
    rate.save()
    changed = diff(before, snapshot(rate, TAX_RATE_FIELDS))
    if changed["after"]:
        record_event(
            actions.TAX_RATE_UPDATED,
            request=request,
            target_type="tax_rate",
            target_id=rate.public_id,
            data={"category": rate.category.name},
            **changed,
        )
        TaxCategory.objects.filter(pk=rate.category_id).update(is_template=False)
        _clear_tax_verification(request, "tax rate changed")
    return rate


# --- Invoice series --------------------------------------------------------------------


def _local_date(outlet: Outlet, at: datetime) -> date:
    return at.astimezone(ZoneInfo(outlet.timezone)).date()


def default_prefixes(outlet: Outlet) -> dict[str, str]:
    invoice, credit = _default_prefixes(outlet.code)
    return {InvoiceSeries.Kind.INVOICE: invoice, InvoiceSeries.Kind.CREDIT_NOTE: credit}


def _prefix_owner(prefix: str, fy: str, outlet_id: int, kind: str) -> InvoiceSeries | None:
    """Another series using this prefix in the same financial year. Two series sharing a
    prefix would print the same document number twice, which GST forbids."""
    return (
        InvoiceSeries.objects.filter(fy=fy, prefix=prefix)
        .exclude(outlet_id=outlet_id, kind=kind)
        .select_related("outlet")
        .first()
    )


def _free_prefix(prefix: str, fy: str, outlet: Outlet, kind: str) -> str:
    """``prefix``, or the first of PREF2, PREF3... that no other series uses this year
    (two outlet codes can share their first five letters)."""
    candidate, n = prefix, 2
    while _prefix_owner(candidate, fy, outlet.pk, kind) is not None:
        candidate, n = f"{prefix[:4].rstrip('-')}{n}", n + 1
    return candidate


def ensure_series(outlet: Outlet, kind: str, fy: str) -> InvoiceSeries:
    """The series row for (outlet, kind, fy), created on first use with the prefix the
    outlet used the year before (or its default)."""
    series = InvoiceSeries.objects.filter(outlet=outlet, kind=kind, fy=fy).first()
    if series is not None:
        return series
    previous = InvoiceSeries.objects.filter(outlet=outlet, kind=kind).order_by("-fy").first()
    prefix = previous.prefix if previous else default_prefixes(outlet)[kind]
    prefix = _free_prefix(prefix, fy, outlet, kind)
    try:
        with transaction.atomic():  # savepoint: a concurrent creator may win the race
            series = InvoiceSeries.objects.create(outlet=outlet, kind=kind, fy=fy, prefix=prefix)
    except IntegrityError:
        return InvoiceSeries.objects.get(outlet=outlet, kind=kind, fy=fy)
    record_event(
        actions.INVOICE_SERIES_CREATED,
        outlet_id=outlet.pk,
        target_type="invoice_series",
        target_id=series.public_id,
        after={"kind": kind, "fy": fy, "prefix": prefix},
    )
    return series


@dataclass(frozen=True)
class AllocatedNumber:
    series: InvoiceSeries
    number: int
    text: str  # "DRV/2627/00123"


@transaction.atomic
def allocate_number(outlet: Outlet, kind: str, at: datetime | None = None) -> AllocatedNumber:
    """Take the next number for an invoice or credit note issued now (or at ``at``).
    The series row stays locked until the caller's transaction commits, so numbers are
    unique and without gaps unless that transaction rolls back."""
    fy = financial_year(_local_date(outlet, at or timezone.now()))
    ensure_series(outlet, kind, fy)
    series = InvoiceSeries.objects.select_for_update().get(outlet=outlet, kind=kind, fy=fy)
    number = series.next_number
    if number > MAX_NUMBER:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            f"The {series.prefix} series for {fy} has used all {MAX_NUMBER:,} numbers. "
            "Ask the owner to start a new series for this outlet.",
        )
    series.next_number = number + 1
    series.save(update_fields=["next_number", "updated_at"])
    return AllocatedNumber(series, number, format_number(series.prefix, fy, number))


@transaction.atomic
def update_series_prefix(
    request: HttpRequest | None, public_id: Any, version: int | None, prefix: str
) -> InvoiceSeries:
    series = lock_versioned(InvoiceSeries.objects.all(), public_id, version)
    prefix = prefix.strip().upper()
    if problems := prefix_errors(prefix):
        raise field_errors({"prefix": problems})
    clash = _prefix_owner(prefix, series.fy, series.outlet_id, series.kind)
    if clash is not None:
        raise field_error(
            "prefix",
            f"{prefix} is already used for {clash.get_kind_display().lower()}s at "
            f"{clash.outlet.name} in {series.fy}. Two series can't share a prefix.",
        )
    if series.has_issued and prefix != series.prefix:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            f"Numbers for {series.fy} have already been issued with {series.prefix}. "
            "The prefix can change from the next financial year.",
        )
    before = {"prefix": series.prefix}
    series.prefix = prefix
    bump_and_save(series)
    if before["prefix"] != prefix:
        record_event(
            actions.INVOICE_SERIES_UPDATED,
            request=request,
            outlet_id=series.outlet_id,
            target_type="invoice_series",
            target_id=series.public_id,
            before=before,
            after={"prefix": prefix},
            data={"kind": series.kind, "fy": series.fy},
        )
    return series


# --- Outlet set-up and settings ---------------------------------------------------------


def ensure_outlet_setup(outlet: Outlet) -> None:
    """Settings, a default station and this year's series for an outlet (idempotent)."""
    OutletSettings.objects.get_or_create(outlet=outlet)
    if not KitchenStation.objects.filter(outlet=outlet, is_default=True).exists():
        KitchenStation.objects.create(outlet=outlet, name="Kitchen", is_default=True)
    fy = financial_year(_local_date(outlet, timezone.now()))
    for kind in InvoiceSeries.Kind.values:
        ensure_series(outlet, kind, fy)


def settings_for(outlet: Outlet) -> OutletSettings:
    settings, _ = OutletSettings.objects.get_or_create(outlet=outlet)
    return settings


def _clean_settings(data: dict[str, Any], current: OutletSettings) -> dict[str, Any]:
    errors: dict[str, list[str]] = {}
    cashier = data.get("cashier_discount_limit_pct", current.cashier_discount_limit_pct)
    manager = data.get("manager_discount_limit_pct", current.manager_discount_limit_pct)
    if manager > 100:
        errors["manager_discount_limit_pct"] = ["At most 100%."]
    if cashier > manager:
        errors["cashier_discount_limit_pct"] = ["Can't be higher than the manager limit."]
    amber = data.get("kot_age_amber_min", current.kot_age_amber_min)
    red = data.get("kot_age_red_min", current.kot_age_red_min)
    if amber >= red:
        errors["kot_age_amber_min"] = ["Amber must come before red."]
    if "service_charge_pct" in data and not 0 <= data["service_charge_pct"] <= 100:
        errors["service_charge_pct"] = ["Between 0 and 100%."]
    category = data.get("service_charge_tax_category")
    if category is not None and not category.is_active:
        errors["service_charge_tax_category"] = ["Choose an active tax category."]
    if "payment_methods" in data:
        methods = data["payment_methods"]
        unknown = [m for m in methods if m not in PAYMENT_METHODS]
        if unknown:
            errors["payment_methods"] = [f"Unknown: {', '.join(unknown)}"]
        elif not methods:
            errors["payment_methods"] = ["Keep at least one payment method."]
        else:
            data = {**data, "payment_methods": [m for m in PAYMENT_METHODS if m in methods]}
    if errors:
        raise field_errors(errors)
    return data


@transaction.atomic
def update_outlet_settings(
    request: HttpRequest | None, outlet: Outlet, version: int | None, data: dict[str, Any]
) -> OutletSettings:
    settings_for(outlet)
    current = OutletSettings.objects.select_for_update().get(outlet=outlet)
    check_version(current, version)
    clean = _clean_settings(data, current)
    before = snapshot(current, SETTINGS_FIELDS)
    for key, value in clean.items():
        setattr(current, key, value)
    bump_and_save(current)
    changed = diff(before, snapshot(current, SETTINGS_FIELDS))
    if changed["after"]:
        record_event(
            actions.OUTLET_SETTINGS_UPDATED,
            request=request,
            outlet_id=outlet.pk,
            target_type="outlet_settings",
            target_id=outlet.public_id,
            **changed,
        )
    return current


# --- Go-live checklist (PRD SET-09, build plan §15) ------------------------------------


@dataclass(frozen=True)
class Check:
    code: str
    label: str
    ok: bool
    required: bool = True
    detail: str = ""


def go_live_checklist() -> list[Check]:
    from apps.shared.identity.models import Role
    from apps.tenant.access.models import ManagerPin, RolePermission
    from apps.tenant.menu.models import MenuItem
    from apps.tenant.outlets.models import RestaurantTable

    profile = get_profile()
    today = timezone.localdate()
    config = tax_configuration_for(None, today)
    registered = config is None or config.registration_type != RegistrationType.UNREGISTERED
    outlets = list(Outlet.objects.filter(is_active=True))
    checks: list[Check] = []

    missing = [
        label
        for field, label in [
            ("legal_name", "legal name"),
            ("address", "address"),
            ("state_code", "state"),
            ("phone", "phone"),
        ]
        if not getattr(profile, field)
    ]
    checks.append(
        Check(
            "business_details",
            "Business details are filled in",
            not missing,
            detail=f"Missing: {', '.join(missing)}." if missing else "",
        )
    )
    if registered:
        problem = (
            "No GSTIN yet."
            if not profile.gstin
            else "; ".join(gstin_errors(profile.gstin, profile.state_code))
        )
        checks.append(Check("gstin", "GSTIN is entered and valid", not problem, detail=problem))
    fssai_ok = bool(FSSAI_PATTERN.match(profile.fssai_no or ""))
    checks.append(
        Check(
            "fssai",
            "FSSAI licence number is entered",
            fssai_ok,
            detail="" if fssai_ok else "Needed on every bill.",
        )
    )
    checks.append(
        Check(
            "no_placeholders",
            "No sample (placeholder) details are left",
            not profile.placeholder_fields,
            detail=(
                f"Replace the sample values in: {', '.join(profile.placeholder_fields)}."  # noqa: S608
                if profile.placeholder_fields
                else ""
            ),
        )
    )
    checks.append(
        Check(
            "tax_verified",
            "Tax setup verified with your accountant",
            profile.tax_verified_at is not None,
            detail=(
                ""
                if profile.tax_verified_at
                else "Check the tax categories and rates, then tick 'Tax setup verified'."
            ),
        )
    )
    fy = financial_year(today)
    no_series = [
        o.name
        for o in outlets
        if not InvoiceSeries.objects.filter(
            outlet=o, kind=InvoiceSeries.Kind.INVOICE, fy=fy
        ).exists()
    ]
    checks.append(
        Check(
            "invoice_series",
            f"Invoice numbering is set for {fy}",
            not no_series,
            detail=f"No series for: {', '.join(no_series)}." if no_series else "",
        )
    )
    items = MenuItem.objects.filter(is_active=True, category__is_active=True).count()
    checks.append(
        Check(
            "menu",
            "The menu has items",
            items > 0,
            detail=f"{items} active items." if items else "Add items or import a CSV.",
        )
    )
    no_station = [
        o.name
        for o in outlets
        if not KitchenStation.objects.filter(outlet=o, is_default=True).exists()
    ]
    checks.append(
        Check(
            "stations",
            "Each outlet has a default kitchen station",
            not no_station,
            detail=f"Missing for: {', '.join(no_station)}." if no_station else "",
        )
    )
    no_tables = [
        o.name
        for o in outlets
        if not RestaurantTable.objects.filter(outlet=o, is_active=True).exists()
    ]
    checks.append(
        Check(
            "tables",
            "Tables are set up (dine-in)",
            not no_tables,
            required=False,
            detail=f"No tables in: {', '.join(no_tables)}." if no_tables else "",
        )
    )
    approver_roles = set(
        RolePermission.objects.filter(code="billing.void").values_list("role__code", flat=True)
    ) or {Role.OWNER}
    from apps.shared.identity.models import TenantMembership

    approvers = TenantMembership.objects.filter(
        tenant__schema_name=_schema(),
        status=TenantMembership.Status.ACTIVE,
        role__in=approver_roles,
        user_id__in=ManagerPin.objects.values_list("user_id", flat=True),
    ).count()
    checks.append(
        Check(
            "manager_pins",
            "At least one manager or owner has an approval PIN",
            approvers > 0,
            detail=("" if approvers else "An owner or manager needs to set an approval PIN."),
        )
    )
    return checks


def _schema() -> str:
    from django.db import connection

    return str(connection.schema_name)  # type: ignore[attr-defined]


def _actor(request: HttpRequest | None) -> int | None:
    from apps.tenant.access.context import get_access

    access = get_access(request) if request is not None else None
    return access.user_id if access else None
