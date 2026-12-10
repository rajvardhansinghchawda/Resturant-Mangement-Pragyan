"""manage.py check_stock_ledger [--slug desirasoi]

Checks balance == sum of movements for every outlet and ingredient in every active
tenant (or one). Exit code 1 if anything is off (build plan §12.12)."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.shared.tenancy.models import Client
from apps.tenant.inventory.ledger import mismatches
from common.tenant_tasks import tenant_scope


class Command(BaseCommand):
    help = "Check that every stock balance equals the sum of its ledger movements."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--slug", help="Only this tenant")

    def handle(self, *args: Any, **options: Any) -> None:
        tenants = Client.objects.filter(status=Client.Status.ACTIVE).exclude(schema_name="public")
        if options.get("slug"):
            tenants = tenants.filter(slug=options["slug"])
        bad = 0
        for schema, slug in list(tenants.values_list("schema_name", "slug")):
            with tenant_scope(schema):
                found = mismatches()
            for m in found:
                self.stderr.write(
                    f"{slug}: outlet {m.outlet_id} ingredient {m.ingredient_id}: "
                    f"balance {m.balance} != ledger {m.ledger}"
                )
            self.stdout.write(f"{slug}: {'ok' if not found else f'{len(found)} mismatches'}")
            bad += len(found)
        if bad:
            raise CommandError(f"{bad} stock balances don't match the ledger.")
