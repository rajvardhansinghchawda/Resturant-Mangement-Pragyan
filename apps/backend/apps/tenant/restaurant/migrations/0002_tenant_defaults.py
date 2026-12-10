"""Give every tenant schema its set-up defaults.

Runs in each tenant schema: existing tenants get them on upgrade, and a new tenant gets
them from its first ``migrate`` during provisioning, so there is one path for both.

- the RestaurantProfile row (the singleton);
- the business-wide GST configuration: Regular registration, prices exclusive of tax,
  from 1 July 2017 (the start of GST);
- template tax categories, marked "Template - verify with your accountant". They are a
  starting point, not tax advice; go-live stays blocked until an owner ticks "Tax setup
  verified" (build plan §7);
- for each outlet that already exists: its OutletSettings and a default kitchen station.
  Outlets created later get both from apps.tenant.outlets.services.create_outlet.
"""

from datetime import date
from decimal import Decimal

from django.db import migrations

GST_START = date(2017, 7, 1)
NOTE = "Template - verify with your accountant"

# name, HSN/SAC, cgst, sgst, igst
TEMPLATES = [
    ("Restaurant service 5%", "996331", "2.5", "2.5", "5"),
    ("Restaurant service 18% (with ITC)", "996331", "9", "9", "18"),
    ("Nil-rated / exempt 0%", "", "0", "0", "0"),
]


def forwards(apps, schema_editor):
    Profile = apps.get_model("restaurant", "RestaurantProfile")
    TaxConfiguration = apps.get_model("restaurant", "TaxConfiguration")
    TaxCategory = apps.get_model("restaurant", "TaxCategory")
    TaxRate = apps.get_model("restaurant", "TaxRate")
    OutletSettings = apps.get_model("restaurant", "OutletSettings")
    Outlet = apps.get_model("outlets", "Outlet")
    KitchenStation = apps.get_model("outlets", "KitchenStation")

    Profile.objects.get_or_create(singleton=True)
    if not TaxConfiguration.objects.filter(outlet__isnull=True).exists():
        TaxConfiguration.objects.create(
            outlet=None,
            registration_type="REGULAR",
            prices_include_tax=False,
            effective_from=GST_START,
        )
    for name, hsn, cgst, sgst, igst in TEMPLATES:
        category, created = TaxCategory.objects.get_or_create(
            name=name, defaults={"hsn_sac": hsn, "description": NOTE, "is_template": True}
        )
        if created:
            TaxRate.objects.create(
                category=category,
                cgst=Decimal(cgst),
                sgst=Decimal(sgst),
                igst=Decimal(igst),
                effective_from=GST_START,
            )
    for outlet in Outlet.objects.all():
        OutletSettings.objects.get_or_create(
            outlet=outlet, defaults={"payment_methods": ["CASH", "UPI", "CARD", "OTHER"]}
        )
        if not KitchenStation.objects.filter(outlet=outlet, is_default=True).exists():
            KitchenStation.objects.create(outlet=outlet, name="Kitchen", is_default=True)


class Migration(migrations.Migration):
    dependencies = [
        ("restaurant", "0001_initial"),
        ("outlets", "0002_outlet_details_areas_tables_stations"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
