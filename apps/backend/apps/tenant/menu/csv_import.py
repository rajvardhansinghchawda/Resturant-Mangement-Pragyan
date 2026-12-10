"""Menu import from a CSV file (build plan §8 task 2.6, PRD MENU-09, edge cases M8, M9).

All or nothing (M8): every row is checked first. If any row has a problem, nothing is
saved and the response lists each problem with its line number and column, so the
owner can fix the spreadsheet and upload again. ``dry_run`` checks without saving.

Encoding (M9): UTF-8, with or without the byte-order mark Excel adds, so Hindi names
("पनीर टिक्का") survive. Other encodings are refused with a clear message.

Columns (first line; names are not case-sensitive, order doesn't matter):

    category*, name*, short_code*, base_price*, tax_category*,
    food_type, hsn_sac, description, is_active, allow_fractional_qty, sort_order, variants

- An item is matched by ``short_code``: a known code updates that item, a new code
  creates one. Unknown categories are created. Tax categories must already exist
  (matched by name, M11).
- ``food_type``: veg, non-veg or egg (default veg).
- Yes/no columns accept yes/no, true/false, 1/0; empty keeps the current value
  (new items: is_active yes, allow_fractional_qty no).
- ``variants``: "Half:150; Full:280" (the first is the default). Empty leaves an
  existing item's variants as they are.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction
from django.http import HttpRequest

from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event
from apps.tenant.menu import services
from apps.tenant.menu.models import FoodType, MenuCategory, MenuItem
from apps.tenant.restaurant.models import TaxCategory
from common.errors import ApiError, ErrorCode
from common.india import HSN_SAC_PATTERN
from common.money import round_money

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 2000
MAX_REPORTED_ERRORS = 200
REQUIRED = ["category", "name", "short_code", "base_price", "tax_category"]
OPTIONAL = [
    "food_type",
    "hsn_sac",
    "description",
    "is_active",
    "allow_fractional_qty",
    "sort_order",
    "variants",
]
FOOD_TYPES = {
    "veg": FoodType.VEG,
    "non-veg": FoodType.NON_VEG,
    "nonveg": FoodType.NON_VEG,
    "non_veg": FoodType.NON_VEG,
    "non veg": FoodType.NON_VEG,
    "egg": FoodType.EGG,
}
TRUE = {"yes", "y", "true", "1"}
FALSE = {"no", "n", "false", "0"}
TEMPLATE_HEADER = ",".join(REQUIRED + OPTIONAL)


@dataclass
class RowError:
    line: int  # line number in the file (the header is line 1)
    column: str
    message: str


@dataclass
class ParsedRow:
    line: int
    category: str
    item: dict[str, Any]
    variants: list[dict[str, Any]] | None


@dataclass
class ImportResult:
    dry_run: bool
    rows: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    categories_created: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _fail(message: str, errors: list[RowError] | None = None) -> ApiError:
    details: dict[str, Any] = {}
    if errors is not None:
        details = {
            "error_count": len(errors),
            "rows": [
                {"line": e.line, "column": e.column, "message": e.message}
                for e in errors[:MAX_REPORTED_ERRORS]
            ],
        }
    return ApiError(ErrorCode.VALIDATION_ERROR, message, details=details)


def _decode(raw: bytes) -> str:
    if len(raw) > MAX_BYTES:
        raise _fail("The file is larger than 2 MB. Split it into smaller files.")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _fail(
            "The file isn't UTF-8. In Excel choose 'CSV UTF-8 (Comma delimited)' when saving."
        ) from exc


def _bool(value: str) -> bool | None:
    v = value.strip().lower()
    if not v:
        return None
    if v in TRUE:
        return True
    if v in FALSE:
        return False
    raise ValueError("Use yes or no.")


def _money(value: str) -> Decimal:
    try:
        amount = Decimal(value.strip().replace(",", "").replace("₹", ""))
    except InvalidOperation as exc:
        raise ValueError("Not a number.") from exc
    if not amount.is_finite():
        raise ValueError("Not a number.")
    if amount < 0:
        raise ValueError("A price can't be negative.")
    return round_money(amount)


def _variants(value: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for index, part in enumerate(p for p in value.split(";") if p.strip()):
        name, sep, price = part.rpartition(":")
        if not sep or not name.strip():
            raise ValueError("Write variants as Name:price; Name:price, e.g. Half:150; Full:280.")
        result.append({"name": name.strip(), "price": _money(price), "is_default": index == 0})
    names = [r["name"].lower() for r in result]
    if len(set(names)) != len(names):
        raise ValueError("Two variants have the same name.")
    return result


def parse(raw: bytes) -> tuple[list[ParsedRow], list[RowError]]:
    text = _decode(raw)
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration as exc:
        raise _fail("The file is empty.") from exc
    columns = [h.strip().lower().replace(" ", "_") for h in header]
    missing = [c for c in REQUIRED if c not in columns]
    if missing:
        raise _fail(
            f"Missing column(s): {', '.join(missing)}. The first line must be: {TEMPLATE_HEADER}"
        )
    tax_by_name = {t.name.lower(): t for t in TaxCategory.objects.filter(is_active=True)}
    rows: list[ParsedRow] = []
    errors: list[RowError] = []
    seen_codes: dict[str, int] = {}

    for line, values in enumerate(reader, start=2):
        if not any(v.strip() for v in values):
            continue  # blank line
        if len(rows) >= MAX_ROWS:
            raise _fail(f"At most {MAX_ROWS} items per file.")
        cells = dict(zip(columns, values, strict=False))
        row_errors: list[RowError] = []

        def get(column: str, cells: dict[str, str] = cells) -> str:
            return (cells.get(column) or "").strip()

        def err(column: str, message: str, line: int = line, bucket: list = row_errors) -> None:
            bucket.append(RowError(line, column, message))

        for column in REQUIRED:
            if not get(column):
                err(column, "Required.")
        item: dict[str, Any] = {"name": get("name"), "short_code": get("short_code").upper()}
        code = item["short_code"]
        if code and not services.SHORT_CODE_PATTERN.match(code):
            err("short_code", "Use 1-12 letters, digits or hyphens, e.g. PBM.")
        elif code in seen_codes:
            err("short_code", f"Also used on line {seen_codes[code]}.")
        elif code:
            seen_codes[code] = line
        if get("base_price"):
            try:
                item["base_price"] = _money(get("base_price"))
            except ValueError as exc:
                err("base_price", str(exc))
        if get("tax_category"):
            tax = tax_by_name.get(get("tax_category").lower())
            if tax is None:
                err("tax_category", f"No active tax category called '{get('tax_category')}'.")
            else:
                item["tax_category"] = tax
        if get("food_type"):
            food = FOOD_TYPES.get(get("food_type").lower())
            if food is None:
                err("food_type", "Use veg, non-veg or egg.")
            else:
                item["food_type"] = food
        if get("hsn_sac"):
            if HSN_SAC_PATTERN.match(get("hsn_sac")):
                item["hsn_sac"] = get("hsn_sac")
            else:
                err("hsn_sac", "An HSN/SAC code has 4 to 8 digits.")
        if get("description"):
            item["description"] = get("description")[:500]
        for column in ("is_active", "allow_fractional_qty"):
            try:
                flag = _bool(get(column))
            except ValueError as exc:
                err(column, str(exc))
            else:
                if flag is not None:
                    item[column] = flag
        if get("sort_order"):
            if get("sort_order").isdigit():
                item["sort_order"] = int(get("sort_order"))
            else:
                err("sort_order", "Use a whole number.")
        if len(item["name"]) > 120:
            err("name", "At most 120 characters.")
        if len(get("category")) > 80:
            err("category", "At most 80 characters.")
        variants = None
        if get("variants"):
            try:
                variants = _variants(get("variants"))
            except ValueError as exc:
                err("variants", str(exc))
        errors.extend(row_errors)
        if not row_errors:
            rows.append(ParsedRow(line, get("category"), item, variants))
    if not rows and not errors:
        raise _fail("The file has a header but no items.")
    return rows, errors


@transaction.atomic
def import_menu(request: HttpRequest, raw: bytes, *, dry_run: bool) -> ImportResult:
    rows, errors = parse(raw)
    if errors:
        raise _fail(
            f"{len(errors)} problem(s) found. Nothing was imported; fix them and upload again.",
            errors,
        )
    result = ImportResult(dry_run=dry_run, rows=len(rows))
    categories = {c.name.lower(): c for c in MenuCategory.objects.all()}
    existing = {i.short_code.upper(): i for i in MenuItem.objects.all()}

    for row in rows:
        key = row.category.lower()
        category = categories.get(key)
        if category is None:
            if not dry_run:
                category = services.create_category(request, {"name": row.category})
                categories[key] = category
            else:
                categories[key] = MenuCategory(name=row.category)  # placeholder for dry run
            result.categories_created.append(row.category)
        elif not category.is_active:
            result.warnings.append(
                f"Line {row.line}: category '{category.name}' is inactive, so "
                f"'{row.item['name']}' won't show on the POS."
            )
        item = existing.get(row.item["short_code"])
        if item is None:
            result.created += 1
            if not dry_run:
                services.create_item(
                    request,
                    {**row.item, "category": categories[key]},
                    variants=row.variants,
                    source="csv_import",
                )
            continue
        updates = {**row.item, "category": categories[key]}
        if _same(item, updates) and row.variants is None:
            result.unchanged += 1
            continue
        result.updated += 1
        if not dry_run:
            locked = MenuItem.objects.select_for_update().get(pk=item.pk)
            services.apply_item_update(
                request,
                locked,
                updates,
                variants=row.variants,
                modifier_groups=None,
                source="csv_import",
            )

    if not dry_run:
        record_event(
            actions.MENU_IMPORTED,
            request=request,
            target_type="menu",
            data={
                "rows": result.rows,
                "created": result.created,
                "updated": result.updated,
                "unchanged": result.unchanged,
                "categories_created": result.categories_created,
            },
        )
    return result


def _same(item: MenuItem, updates: dict[str, Any]) -> bool:
    for key, value in updates.items():
        current = getattr(item, key)
        if key in ("category", "tax_category"):
            if current.pk != getattr(value, "pk", None):
                return False
        elif current != value:
            return False
    return True
