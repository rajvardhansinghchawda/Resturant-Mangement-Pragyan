"""Unit conversion (build plan §12.2).

Every ledger quantity is in the ingredient's base unit (g, ml or pc). A quantity typed
in another unit converts:

1. through the ingredient's own conversion for that unit, if it has one
   ("1 crate of tomato = 20000 g", "1 kg of onion = 8 pc"); otherwise
2. through the standard factor, when the unit has the same dimension as the base unit
   (kg -> g: x1000, L -> ml: x1000).

Anything else (kg for an ingredient counted in pieces, with no conversion) is refused
with a clear message (edge cases I8, I9).
"""

from __future__ import annotations

from decimal import Decimal

from apps.tenant.inventory.models import (
    BASE_UNIT_CODES,
    Dimension,
    Ingredient,
    IngredientUnitConversion,
    UnitOfMeasure,
)
from common.errors import ApiError, ErrorCode
from common.money import round_qty


class ConversionError(ValueError):
    """The unit can't be converted to this ingredient's base unit."""


def factor_for(ingredient: Ingredient, uom: UnitOfMeasure) -> Decimal:
    """Base units in one ``uom`` of ``ingredient``."""
    if uom.pk == ingredient.base_uom_id:
        return Decimal("1")
    own = IngredientUnitConversion.objects.filter(ingredient=ingredient, uom=uom).first()
    if own is not None:
        return Decimal(own.factor)
    base = ingredient.base_uom
    if uom.dimension != Dimension.PACK and uom.dimension == base.dimension and uom.factor:
        return Decimal(uom.factor) / Decimal(base.factor or 1)
    raise ConversionError(
        f"{ingredient.name} is kept in {base.code}; {uom.code} can't be converted to it. "
        f"Add a conversion for {uom.code} on the ingredient first."
    )


def to_base(ingredient: Ingredient, quantity: Decimal, uom: UnitOfMeasure) -> Decimal:
    """``quantity`` in ``uom`` -> base units, rounded to 3 decimals."""
    return round_qty(Decimal(quantity) * factor_for(ingredient, uom))


def to_base_or_400(
    ingredient: Ingredient, quantity: Decimal, uom: UnitOfMeasure, field: str = "uom"
) -> Decimal:
    try:
        base = to_base(ingredient, quantity, uom)
    except ConversionError as exc:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            str(exc),
            details={"field_errors": {field: [str(exc)]}},
        ) from None
    if base <= 0:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "That is less than 0.001 of the base unit.",
            details={"field_errors": {"quantity": ["Too small to record."]}},
        )
    return base


def is_base_unit(uom: UnitOfMeasure) -> bool:
    return BASE_UNIT_CODES.get(Dimension(uom.dimension)) == uom.code.lower()
