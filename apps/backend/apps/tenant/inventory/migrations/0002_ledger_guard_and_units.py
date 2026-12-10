"""The stock ledger is append-only in the database too (build plan §12.3: movements are
never edited or deleted), and every tenant gets the standard units."""

from decimal import Decimal

from django.db import migrations

from common.append_only import append_only_trigger

UNITS = [
    # code, name, dimension, factor (base units of the dimension per one)
    ("g", "Gram", "MASS", Decimal("1")),
    ("kg", "Kilogram", "MASS", Decimal("1000")),
    ("ml", "Millilitre", "VOLUME", Decimal("1")),
    ("l", "Litre", "VOLUME", Decimal("1000")),
    ("pc", "Piece", "COUNT", Decimal("1")),
    ("dozen", "Dozen", "COUNT", Decimal("12")),
    ("crate", "Crate", "PACK", None),
    ("tray", "Tray", "PACK", None),
    ("packet", "Packet", "PACK", None),
    ("box", "Box", "PACK", None),
    ("bag", "Bag", "PACK", None),
]


def seed_units(apps, schema_editor):
    unit = apps.get_model("inventory", "UnitOfMeasure")
    for code, name, dimension, factor in UNITS:
        unit.objects.get_or_create(
            code=code,
            defaults={"name": name, "dimension": dimension, "factor": factor, "is_system": True},
        )


class Migration(migrations.Migration):
    dependencies = [("inventory", "0001_initial")]

    operations = [
        append_only_trigger("inventory_stockmovement"),
        migrations.RunPython(seed_units, migrations.RunPython.noop),
    ]
