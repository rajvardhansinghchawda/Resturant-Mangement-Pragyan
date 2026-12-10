"""``manage.py check_billing_totals [--slug desirasoi]``: every bill adds up, or exit 1."""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.shared.tenancy.models import Client
from apps.tenant.reports.reconcile import problems
from common.tenant_tasks import tenant_scope


class Command(BaseCommand):
    help = "Check that every invoice's totals match its lines, taxes, payments and refunds."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--slug", help="only this restaurant")

    def handle(self, *args: Any, **options: Any) -> None:
        tenants = Client.objects.exclude(schema_name="public").order_by("slug")
        if options["slug"]:
            tenants = tenants.filter(slug=options["slug"])
            if not tenants:
                raise CommandError(f"No restaurant with the slug {options['slug']!r}.")
        bad = 0
        for client in list(tenants):
            with tenant_scope(client.schema_name):
                found = list(problems())
            bad += len(found)
            for line in found:
                self.stderr.write(f"{client.slug}: {line}")
            if not found:
                self.stdout.write(f"{client.slug}: every bill adds up")
        if bad:
            raise CommandError(f"{bad} figure(s) don't add up.")
