"""Inventory (tenant schema). Build plan §12, PRD §13, §14.5 (subset).

The ledger
----------
``StockMovement`` is the stock ledger: one row per change to one ingredient's stock at
one outlet, never edited or deleted (append-only, like the audit log). ``StockBalance``
holds the running quantity and weighted-average cost per outlet and ingredient. Both are
written ONLY by ``posting.post_movements``, which locks the balance rows in ingredient
order and writes the movement and the new balance in the same transaction, so

    balance.quantity == sum(movement.quantity)        for every outlet and ingredient

always holds (``manage.py check_stock_ledger`` proves it).

Units
-----
Every ledger quantity is in the ingredient's BASE unit: grams, millilitres or pieces.
Staff may type other units: standard ones convert within a dimension (1 kg = 1000 g),
and an ingredient may have its own ("1 crate of tomato = 20 kg"), see ``units.py``.

Documents
---------
Goods receipts, wastage records, adjustments and stock counts are the documents people
create; each posts movements that point back at it (``reference_type`` / ``reference_id``).
Sales consumption points at the order line (``order_item_id``), so a cancel reverses
exactly what was taken.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from common.append_only import AppendOnlyModel
from common.money import MoneyField, QuantityField, RateField

COST_MAX_DIGITS, COST_DECIMALS = 16, 6
FACTOR_MAX_DIGITS, FACTOR_DECIMALS = 14, 4


def CostField(**kwargs: Any) -> Any:
    """Cost per BASE unit (per gram, per ml, per piece): needs more than 2 decimals,
    e.g. paneer at ₹380/kg is ₹0.380000/g."""
    kwargs.setdefault("default", Decimal("0"))
    return models.DecimalField(
        max_digits=COST_MAX_DIGITS,
        decimal_places=COST_DECIMALS,
        **kwargs,
    )


def FactorField(**kwargs: Any) -> Any:
    return models.DecimalField(
        max_digits=FACTOR_MAX_DIGITS,
        decimal_places=FACTOR_DECIMALS,
        **kwargs,
    )


class Dimension(models.TextChoices):
    MASS = "MASS", "Weight"
    VOLUME = "VOLUME", "Volume"
    COUNT = "COUNT", "Count"
    PACK = "PACK", "Pack (needs a conversion per ingredient)"


BASE_UNIT_CODES = {Dimension.MASS: "g", Dimension.VOLUME: "ml", Dimension.COUNT: "pc"}


class UnitOfMeasure(models.Model):
    """A unit staff can type. ``factor`` = how many base units of its dimension one of
    it holds (kg: 1000 g). PACK units (crate, tray, packet) have no standard size: they
    convert only through an ingredient's own conversion."""

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    code = models.CharField(max_length=20)  # "kg", "crate"
    name = models.CharField(max_length=40)
    dimension = models.CharField(max_length=6, choices=Dimension.choices)
    factor = FactorField(null=True, blank=True)
    is_system = models.BooleanField(default=False)  # seeded; can't be changed
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["dimension", "factor", "code"]
        constraints = [
            models.UniqueConstraint(Lower("code"), name="inventory_uom_unique_code"),
            models.CheckConstraint(
                condition=(Q(dimension="PACK") & Q(factor__isnull=True))
                | (~Q(dimension="PACK") & Q(factor__gt=0)),
                name="inventory_uom_factor_by_dimension",
            ),
        ]

    def __str__(self) -> str:
        return self.code

    @property
    def is_base(self) -> bool:
        return self.dimension != Dimension.PACK and self.factor == 1


class Ingredient(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(max_length=100)
    category = models.CharField(max_length=60, blank=True)  # "Dairy", "Vegetables"
    base_uom = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name="+")
    purchase_uom = models.ForeignKey(
        UnitOfMeasure, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )  # what it is usually bought in: the default on the receive-goods screen
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="inventory_ingredient_unique_name"),
        ]

    def __str__(self) -> str:
        return self.name


class IngredientUnitConversion(models.Model):
    """'1 crate of tomato = 20000 g': ``factor`` is in the ingredient's base unit."""

    ingredient = models.ForeignKey(Ingredient, on_delete=models.CASCADE, related_name="conversions")
    uom = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name="+")
    factor = FactorField()

    class Meta:
        ordering = ["ingredient_id", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ingredient", "uom"], name="inventory_conv_unique"),
            models.CheckConstraint(condition=Q(factor__gt=0), name="inventory_conv_factor_gt_0"),
        ]

    def __str__(self) -> str:
        return f"1 {self.uom_id} = {self.factor} base of {self.ingredient_id}"


class OutletIngredientSetting(models.Model):
    """Per-outlet alert levels, in base units. 0 = no alert."""

    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    ingredient = models.ForeignKey(
        Ingredient, on_delete=models.PROTECT, related_name="outlet_settings"
    )
    reorder_level = QuantityField(default=Decimal("0"))
    critical_level = QuantityField(default=Decimal("0"))
    updated_by_id = models.BigIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["outlet", "ingredient"], name="inventory_outlet_setting_unique"
            ),
            models.CheckConstraint(
                condition=Q(critical_level__gte=0)
                & Q(reorder_level__gte=models.F("critical_level")),
                name="inventory_levels_critical_le_reorder",
            ),
        ]

    def __str__(self) -> str:
        return f"levels of {self.ingredient_id} at {self.outlet_id}"


class StockBalance(models.Model):
    """Quantity on hand (base units; may be negative under ALLOW policies) and the
    weighted-average cost per base unit. Written only by the posting service."""

    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name="balances")
    quantity = QuantityField(default=Decimal("0"))
    avg_cost = CostField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["outlet", "ingredient"], name="inventory_balance_unique"
            ),
            models.CheckConstraint(condition=Q(avg_cost__gte=0), name="inventory_avg_cost_gte_0"),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} of {self.ingredient_id} at {self.outlet_id}"


class MovementType(models.TextChoices):
    OPENING = "OPENING", "Opening stock"
    PURCHASE_RECEIPT = "PURCHASE_RECEIPT", "Goods received"
    SALE_CONSUMPTION = "SALE_CONSUMPTION", "Used in sales"
    CONSUMPTION_REVERSAL = "CONSUMPTION_REVERSAL", "Returned from a cancelled sale"
    WASTAGE = "WASTAGE", "Wastage"
    ADJUSTMENT_IN = "ADJUSTMENT_IN", "Adjustment in"
    ADJUSTMENT_OUT = "ADJUSTMENT_OUT", "Adjustment out"


INBOUND = frozenset(
    {
        MovementType.OPENING,
        MovementType.PURCHASE_RECEIPT,
        MovementType.CONSUMPTION_REVERSAL,
        MovementType.ADJUSTMENT_IN,
    }
)


class StockMovement(AppendOnlyModel):
    """One change to stock. ``quantity`` is signed (+ in, - out) in base units and
    ``value`` = quantity x unit_cost, signed the same way. Mistakes are fixed with a new
    opposite movement, never by editing (edge case I19)."""

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name="+")
    movement_type = models.CharField(max_length=20, choices=MovementType.choices)
    quantity = QuantityField()
    unit_cost = CostField()
    value = MoneyField()
    balance_after = QuantityField()
    avg_cost_after = CostField()
    # What made it: "goods_receipt", "wastage", "adjustment", "stock_count", "opening",
    # "order" (with order_item_id). reference_id is the document's public_id.
    reference_type = models.CharField(max_length=20)
    reference_id = models.CharField(max_length=64, blank=True)
    order_item_id = models.BigIntegerField(null=True, blank=True)
    reason = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=200, blank=True)
    actor_user_id = models.BigIntegerField(null=True, blank=True)  # NULL = the system
    approver_user_id = models.BigIntegerField(null=True, blank=True)
    business_date = models.DateField()
    lot_id = models.BigIntegerField(null=True, blank=True)  # lots and expiry: Phase 2
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            # Opening stock is entered once per outlet and ingredient (build plan §12.8).
            models.UniqueConstraint(
                fields=["outlet", "ingredient"],
                condition=Q(movement_type="OPENING"),
                name="inventory_one_opening_per_outlet_ingredient",
            ),
            models.CheckConstraint(condition=~Q(quantity=0), name="inventory_movement_qty_ne_0"),
        ]
        indexes = [
            models.Index(fields=["outlet", "ingredient", "created_at"]),
            models.Index(fields=["outlet", "business_date"]),
            models.Index(fields=["order_item_id"]),
            models.Index(fields=["reference_type", "reference_id"]),
        ]

    def __str__(self) -> str:
        return f"{self.movement_type} {self.quantity} of {self.ingredient_id}"


class Recipe(models.Model):
    """What one unit of a menu item (or of one of its variants) uses. A variant recipe
    wins over the item recipe (build plan §12.5). ``yield_qty``: how many portions the
    lines make (a batch of 4 portions -> each sale uses a quarter)."""

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    menu_item = models.ForeignKey("menu.MenuItem", on_delete=models.PROTECT, related_name="+")
    variant = models.ForeignKey(
        "menu.MenuItemVariant", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    yield_qty = QuantityField(default=Decimal("1"))
    notes = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["menu_item_id", "variant_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["menu_item"],
                condition=Q(variant__isnull=True, is_active=True),
                name="inventory_one_item_recipe",
            ),
            models.UniqueConstraint(
                fields=["menu_item", "variant"],
                condition=Q(variant__isnull=False, is_active=True),
                name="inventory_one_variant_recipe",
            ),
            models.CheckConstraint(condition=Q(yield_qty__gt=0), name="inventory_yield_gt_0"),
        ]

    def __str__(self) -> str:
        return f"recipe of {self.menu_item_id}/{self.variant_id}"


class RecipeIngredient(models.Model):
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="lines")
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name="+")
    quantity = QuantityField()
    uom = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name="+")
    wastage_pct = RateField(default=Decimal("0"))  # 5 = 5% extra for peel, trim, spill
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["recipe_id", "sort_order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["recipe", "ingredient"], name="inventory_recipe_ingredient_unique"
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="inventory_recipe_qty_gt_0"),
            models.CheckConstraint(
                condition=Q(wastage_pct__gte=0, wastage_pct__lte=100),
                name="inventory_recipe_wastage_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} {self.uom_id} of {self.ingredient_id}"


class ModifierRecipe(models.Model):
    """'Extra cheese' = +30 g cheese per unit of the item it is chosen with."""

    modifier_option = models.ForeignKey(
        "menu.ModifierOption", on_delete=models.PROTECT, related_name="+"
    )
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name="+")
    quantity = QuantityField()
    uom = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name="+")
    updated_by_id = models.BigIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["modifier_option_id", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["modifier_option", "ingredient"], name="inventory_modifier_recipe_unique"
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="inventory_modrecipe_qty_gt_0"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} {self.uom_id} of {self.ingredient_id}"


class WastageReason(models.TextChoices):
    EXPIRED = "EXPIRED", "Expired"
    SPOILED = "SPOILED", "Spoiled"
    PREP_ERROR = "PREP_ERROR", "Preparation error"
    RETURNED = "RETURNED", "Returned by guest"
    OTHER = "OTHER", "Other"


class WastageRecord(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name="+")
    quantity = QuantityField()  # as typed, in ``uom``
    uom = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name="+")
    base_quantity = QuantityField()
    reason = models.CharField(max_length=12, choices=WastageReason.choices)
    note = models.CharField(max_length=200, blank=True)
    unit_cost = CostField()
    value = MoneyField()
    actor_user_id = models.BigIntegerField(null=True, blank=True)
    approver_user_id = models.BigIntegerField(null=True, blank=True)
    business_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["outlet", "business_date"])]

    def __str__(self) -> str:
        return f"wastage {self.base_quantity} of {self.ingredient_id}"


class StockAdjustment(models.Model):
    class Direction(models.TextChoices):
        IN = "IN", "In (found more)"
        OUT = "OUT", "Out (missing)"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name="+")
    direction = models.CharField(max_length=3, choices=Direction.choices)
    quantity = QuantityField()
    uom = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name="+")
    base_quantity = QuantityField()
    reason = models.CharField(max_length=120)
    note = models.CharField(max_length=200, blank=True)
    unit_cost = CostField()
    value = MoneyField()
    actor_user_id = models.BigIntegerField(null=True, blank=True)
    approver_user_id = models.BigIntegerField(null=True, blank=True)
    business_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["outlet", "business_date"])]

    def __str__(self) -> str:
        return f"adjustment {self.direction} {self.base_quantity} of {self.ingredient_id}"


class GoodsReceipt(models.Model):
    """A direct goods receipt (no purchase order in Phase 1). Posted when created and
    never edited: a mistake is fixed with an ADJUSTMENT_OUT "receipt correction" and a
    new receipt (build plan §12.8)."""

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    supplier_name = models.CharField(max_length=120)
    supplier_invoice_no = models.CharField(max_length=40, blank=True)
    invoice_date = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=300, blank=True)
    taxable_total = MoneyField()
    tax_total = MoneyField()
    total = MoneyField()
    po_id = models.BigIntegerField(null=True, blank=True)  # purchase orders: Phase 2
    business_date = models.DateField()
    created_by_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["outlet", "business_date"])]

    def __str__(self) -> str:
        return f"receipt from {self.supplier_name}"


class GoodsReceiptLine(models.Model):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name="+")
    quantity = QuantityField()  # as received, in ``uom``
    uom = models.ForeignKey(UnitOfMeasure, on_delete=models.PROTECT, related_name="+")
    base_quantity = QuantityField()
    rate = CostField()  # per ``uom``, excluding GST
    unit_cost = CostField()  # per base unit: what the weighted average uses
    gst_pct = RateField(default=Decimal("0"))
    taxable_value = MoneyField()
    tax_amount = MoneyField()
    total = MoneyField()

    class Meta:
        ordering = ["receipt_id", "line_no"]
        constraints = [
            models.UniqueConstraint(fields=["receipt", "line_no"], name="inventory_grn_line_no"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="inventory_grn_qty_gt_0"),
            models.CheckConstraint(condition=Q(rate__gte=0), name="inventory_grn_rate_gte_0"),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} {self.uom_id} of {self.ingredient_id}"


class StockCount(models.Model):
    """Start (snapshot of system quantities) -> enter counted quantities -> post.
    Variances are worked out against the system quantity WHEN POSTED, so sales made
    while staff were counting are respected (edge case I12)."""

    class Status(models.TextChoices):
        OPEN = "OPEN", "Counting"
        POSTED = "POSTED", "Posted"
        CANCELLED = "CANCELLED", "Cancelled"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    note = models.CharField(max_length=200, blank=True)
    started_by_id = models.BigIntegerField(null=True, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    posted_by_id = models.BigIntegerField(null=True, blank=True)
    approver_user_id = models.BigIntegerField(null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    business_date = models.DateField(null=True, blank=True)  # set when posted
    variance_value = MoneyField()  # signed sum of line variances
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-started_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["outlet"],
                condition=Q(status="OPEN"),
                name="inventory_one_open_count_per_outlet",
            ),
        ]

    def __str__(self) -> str:
        return f"count {self.public_id} ({self.status})"


class StockCountLine(models.Model):
    count = models.ForeignKey(StockCount, on_delete=models.CASCADE, related_name="lines")
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name="+")
    system_qty_at_start = QuantityField()
    counted_qty = QuantityField(null=True, blank=True)  # base units; NULL = not counted
    counted_by_id = models.BigIntegerField(null=True, blank=True)
    counted_at = models.DateTimeField(null=True, blank=True)
    system_qty_at_post = QuantityField(null=True, blank=True)
    variance_qty = QuantityField(null=True, blank=True)  # counted - system at post
    unit_cost = CostField(null=True, blank=True)
    variance_value = MoneyField(null=True, blank=True)

    class Meta:
        ordering = ["count_id", "ingredient__name", "id"]
        constraints = [
            models.UniqueConstraint(fields=["count", "ingredient"], name="inventory_count_line"),
            models.CheckConstraint(
                condition=Q(counted_qty__isnull=True) | Q(counted_qty__gte=0),
                name="inventory_count_qty_gte_0",
            ),
        ]

    def __str__(self) -> str:
        return f"count line {self.ingredient_id}"


class StockDigestLog(models.Model):
    """One low-stock digest per outlet per local day, so a beat restart never sends
    two (build plan §12.9)."""

    outlet = models.ForeignKey("outlets.Outlet", on_delete=models.PROTECT, related_name="+")
    digest_date = models.DateField()
    recipients = models.PositiveIntegerField(default=0)
    flagged = models.PositiveIntegerField(default=0)
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["outlet", "digest_date"], name="inventory_digest_once"),
        ]

    def __str__(self) -> str:
        return f"digest {self.outlet_id} {self.digest_date}"
