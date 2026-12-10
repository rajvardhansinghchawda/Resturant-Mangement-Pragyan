"""Bring every active tenant's system roles in line with ``access/catalog.py``.

    python manage.py sync_roles            # all ACTIVE tenants
    python manage.py sync_roles --slug desirasoi

Run after changing the permission catalogue or the default role matrix.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django_tenants.utils import tenant_context

from apps.shared.tenancy.models import Client
from apps.tenant.access.services import sync_default_roles
from apps.tenant.audit import actions
from apps.tenant.audit.services import record_event


class Command(BaseCommand):
    help = "Sync system roles and permissions from the catalogue into tenant schemas."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--slug", default=None)

    def handle(self, *args: Any, **opts: Any) -> None:
        tenants = Client.objects.filter(status=Client.Status.ACTIVE).exclude(schema_name="public")
        if opts["slug"]:
            tenants = tenants.filter(slug=opts["slug"])
        for tenant in tenants:
            with tenant_context(tenant):
                counts = sync_default_roles()
                record_event(actions.ROLES_SYNCED, data={"permissions_per_role": counts})
            self.stdout.write(f"{tenant.slug}: {counts}")
        self.stdout.write(self.style.SUCCESS("Roles synced."))
