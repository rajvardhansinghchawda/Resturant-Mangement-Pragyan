"""Restaurant set-up (tenant schema): business profile, GST, invoice numbering and
per-outlet settings. Build plan §7, PRD SET-01, SET-04, SET-05, SET-06, §12.

- ``RestaurantProfile``: exactly one row per tenant. Legal and brand names, GSTIN,
  FSSAI licence, address, brand colour. ``placeholder_fields`` lists values that were
  filled in by a seed or template and not yet confirmed by a person; go-live is blocked
  while it isn't empty (open decision D2).
- ``TaxConfiguration``: how the business is registered for GST and whether menu prices
  include tax. One row with ``outlet=NULL`` is the business default; an outlet may have
  its own. Effective-dated, and two rows for the same scope may not overlap (S2).
- ``TaxCategory`` / ``TaxRate``: what a menu item is taxed at. A category ("Restaurant
  service 5%") has effective-dated rates (CGST, SGST, IGST, cess). Categories created by
  the system are templates: they say "verify with your accountant" until someone ticks
  "Tax setup verified" (stored on the profile).
- ``InvoiceSeries``: the running number for invoices or credit notes of one outlet in
  one financial year (common/numbering.py).
- ``OutletSettings``: everything an owner tunes per outlet (rounding, service charge,
  limits, thresholds), with the defaults of build plan §16.
"""

from __future__ import annotations

import uuid
from datetime import time
from decimal import Decimal

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from common.money import MoneyField, RateField

TEMPLATE_NOTE = "Template - verify with your accountant"
PAYMENT_METHODS = ["CASH", "UPI", "CARD", "OTHER"]


def default_payment_methods() -> list[str]:
    return list(PAYMENT_METHODS)


class RegistrationType(models.TextChoices):
    REGULAR = "REGULAR", "Regular (tax invoice with GST)"
    COMPOSITION = "COMPOSITION", "Composition (bill of supply, no GST charged)"
    UNREGISTERED = "UNREGISTERED", "Not registered for GST"


class RestaurantProfile(models.Model):
    # Always True; the unique constraint on it makes this a singleton table.
    singleton = models.BooleanField(default=True, editable=False)
    legal_name = models.CharField(max_length=200, blank=True)
    brand_name = models.CharField(max_length=120, blank=True)  # blank = tenant name
    logo_url = models.URLField(blank=True)  # file upload arrives with object storage
    brand_color = models.CharField(max_length=7, blank=True)  # "#B5452C"
    gstin = models.CharField(max_length=15, blank=True)
    state_code = models.CharField(max_length=2, blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=80, blank=True)
    pincode = models.CharField(max_length=6, blank=True)
    fssai_no = models.CharField(max_length=14, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    currency = models.CharField(max_length=3, default="INR", editable=False)
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")
    # Field names whose value is a seed/template placeholder, e.g. ["gstin", "fssai_no"].
    placeholder_fields = models.JSONField(default=list, blank=True)
    tax_verified_at = models.DateTimeField(null=True, blank=True)
    tax_verified_by_id = models.BigIntegerField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["singleton"], name="restaurant_profile_singleton"),
            models.CheckConstraint(
                condition=Q(singleton=True), name="restaurant_profile_only_true"
            ),
        ]

    def __str__(self) -> str:
        return self.brand_name or self.legal_name or "Restaurant profile"


class TaxConfiguration(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey(
        "outlets.Outlet",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tax_configurations",
    )  # NULL = the business default
    registration_type = models.CharField(
        max_length=20, choices=RegistrationType.choices, default=RegistrationType.REGULAR
    )
    prices_include_tax = models.BooleanField(default=False)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)  # inclusive; NULL = open-ended
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["outlet_id", "effective_from", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(effective_to__isnull=True)
                | Q(effective_to__gte=models.F("effective_from")),
                name="restaurant_taxconfig_dates_in_order",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.registration_type} from {self.effective_from}"


class TaxCategory(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(max_length=80)
    hsn_sac = models.CharField(max_length=8, blank=True)  # default code for its items
    description = models.CharField(max_length=200, blank=True)
    is_template = models.BooleanField(default=False)  # made by the system, not yet edited
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        verbose_name_plural = "tax categories"
        constraints = [
            models.UniqueConstraint(Lower("name"), name="restaurant_taxcategory_unique_name"),
        ]

    def __str__(self) -> str:
        return self.name


class TaxRate(models.Model):
    """Percentages, e.g. cgst=2.5000, sgst=2.5000, igst=5.0000 for 5% GST. Intra-state
    sales use CGST+SGST; IGST is kept for completeness (restaurant sales are almost
    always intra-state)."""

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    category = models.ForeignKey(TaxCategory, on_delete=models.PROTECT, related_name="rates")
    cgst = RateField(default=Decimal("0"))
    sgst = RateField(default=Decimal("0"))
    igst = RateField(default=Decimal("0"))
    cess = RateField(default=Decimal("0"))
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)  # inclusive; NULL = open-ended
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["category_id", "effective_from", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(effective_to__isnull=True)
                | Q(effective_to__gte=models.F("effective_from")),
                name="restaurant_taxrate_dates_in_order",
            ),
            models.CheckConstraint(
                condition=Q(cgst__gte=0, sgst__gte=0, igst__gte=0, cess__gte=0)
                & Q(cgst__lte=100, sgst__lte=100, igst__lte=100, cess__lte=100),
                name="restaurant_taxrate_percent_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.cgst}+{self.sgst} from {self.effective_from}"

    @property
    def total_intra_state(self) -> Decimal:
        return Decimal(self.cgst) + Decimal(self.sgst) + Decimal(self.cess)


class InvoiceSeries(models.Model):
    class Kind(models.TextChoices):
        INVOICE = "INVOICE", "Invoice"
        CREDIT_NOTE = "CREDIT_NOTE", "Credit note"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey(
        "outlets.Outlet", on_delete=models.PROTECT, related_name="invoice_series"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    fy = models.CharField(max_length=7)  # "2026-27"
    prefix = models.CharField(max_length=12)  # 1-5 chars, "DRV"; the number reads DRV/2627/00001
    next_number = models.PositiveIntegerField(default=1)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["outlet_id", "kind", "-fy"]
        verbose_name_plural = "invoice series"
        constraints = [
            models.UniqueConstraint(
                fields=["outlet", "kind", "fy"], name="restaurant_series_unique_outlet_kind_fy"
            ),
            models.CheckConstraint(
                condition=Q(next_number__gte=1), name="restaurant_series_next_gte_1"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.prefix}/{self.fy} ({self.kind})"

    @property
    def has_issued(self) -> bool:
        return self.next_number > 1


class OutletSettings(models.Model):
    """Defaults are build plan §16. Money thresholds are in rupees."""

    class Rounding(models.TextChoices):
        NONE = "NONE", "No rounding"
        HALF = "0.50", "Nearest 50 paise"
        RUPEE = "1.00", "Nearest rupee"

    class ConsumptionTrigger(models.TextChoices):
        PLACED = "PLACED", "When the KOT is sent"
        READY = "READY", "When the kitchen marks it ready"

    class NegativeStockPolicy(models.TextChoices):
        ALLOW = "ALLOW", "Allow"
        ALLOW_WITH_ALERT = "ALLOW_WITH_ALERT", "Allow and alert"
        BLOCK = "BLOCK", "Block the sale"

    outlet = models.OneToOneField(
        "outlets.Outlet", on_delete=models.PROTECT, related_name="settings"
    )
    rounding = models.CharField(max_length=4, choices=Rounding.choices, default=Rounding.RUPEE)
    # Service charge (PRD: optional, removable by the guest, taxed like food by default)
    service_charge_enabled = models.BooleanField(default=False)
    service_charge_pct = RateField(default=Decimal("0"))
    service_charge_removable = models.BooleanField(default=True)
    service_charge_tax_category = models.ForeignKey(
        TaxCategory, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    invoice_footer_text = models.CharField(max_length=300, blank=True)
    # Staff limits (PRD SET-06)
    cashier_discount_limit_pct = RateField(default=Decimal("10"))
    manager_discount_limit_pct = RateField(default=Decimal("30"))
    cashier_cancel_window_min = models.PositiveSmallIntegerField(default=5)
    # Approval thresholds
    wastage_approval_value = MoneyField(default=Decimal("500.00"))
    adjustment_approval_value = MoneyField(default=Decimal("500.00"))
    cash_variance_approval = MoneyField(default=Decimal("100.00"))
    # Inventory
    consumption_trigger = models.CharField(
        max_length=10, choices=ConsumptionTrigger.choices, default=ConsumptionTrigger.PLACED
    )
    negative_stock_policy = models.CharField(
        max_length=20,
        choices=NegativeStockPolicy.choices,
        default=NegativeStockPolicy.ALLOW_WITH_ALERT,
    )
    low_stock_digest_time = models.TimeField(default=time(22, 30))
    # Kitchen and printing
    kot_age_amber_min = models.PositiveSmallIntegerField(default=10)
    kot_age_red_min = models.PositiveSmallIntegerField(default=20)
    kitchen_display_enabled = models.BooleanField(default=True)
    auto_print_kot = models.BooleanField(default=False)
    auto_print_bill = models.BooleanField(default=False)
    payment_methods = models.JSONField(default=default_payment_methods)  # CASH, UPI, CARD, OTHER
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "outlet settings"
        constraints = [
            models.CheckConstraint(
                condition=Q(cashier_discount_limit_pct__gte=0)
                & Q(cashier_discount_limit_pct__lte=models.F("manager_discount_limit_pct"))
                & Q(manager_discount_limit_pct__lte=100),
                name="restaurant_settings_discount_limits",
            ),
            models.CheckConstraint(
                condition=Q(kot_age_amber_min__lt=models.F("kot_age_red_min")),
                name="restaurant_settings_kot_amber_before_red",
            ),
            models.CheckConstraint(
                condition=Q(service_charge_pct__gte=0, service_charge_pct__lte=100),
                name="restaurant_settings_service_charge_range",
            ),
        ]

    def __str__(self) -> str:
        return f"settings of outlet {self.outlet_id}"
