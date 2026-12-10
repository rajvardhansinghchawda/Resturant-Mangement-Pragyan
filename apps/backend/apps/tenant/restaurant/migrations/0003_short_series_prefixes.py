"""Shorten invoice-series prefixes to the 16-character GST format (ADR 0012).

Numbers are now PREFIX/2627/00001 with a prefix of at most 5 characters. Series made
before this had defaults like ``MAIN-CN`` or ``DRV-CN``. No invoice had been issued
when this shipped, so every such series is renamed: ``DRV-CN`` -> ``DRVC``,
``MAIN-CN`` -> ``MAINC``. A series that has issued numbers is never touched.
"""

from django.db import migrations

from common.numbering import PREFIX_PATTERN, default_prefixes


def forwards(apps, schema_editor):
    InvoiceSeries = apps.get_model("restaurant", "InvoiceSeries")
    taken = {(s.fy, s.prefix) for s in InvoiceSeries.objects.all()}
    for series in InvoiceSeries.objects.order_by("id"):
        if PREFIX_PATTERN.match(series.prefix) or series.next_number > 1:
            continue
        invoice, credit = default_prefixes(series.prefix)
        new = credit if series.kind == "CREDIT_NOTE" else invoice
        candidate, n = new, 2
        while (series.fy, candidate) in taken:
            candidate, n = f"{new[:4].rstrip('-')}{n}", n + 1
        taken.discard((series.fy, series.prefix))
        taken.add((series.fy, candidate))
        series.prefix = candidate
        series.version += 1
        series.save(update_fields=["prefix", "version"])


class Migration(migrations.Migration):
    dependencies = [("restaurant", "0002_tenant_defaults")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
