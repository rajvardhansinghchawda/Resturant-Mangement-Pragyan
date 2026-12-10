"""Create the public tenant and its domains. Safe to run any number of times.

Domains: the apex (BASE_DOMAIN, primary), www.<apex> and <ADMIN_SUBDOMAIN>.<apex>.
Run after ``migrate_schemas --shared``.
"""

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django_tenants.utils import get_public_schema_name

from apps.shared.tenancy.models import Client, Domain


class Command(BaseCommand):
    help = "Create (or repair) the public tenant and the apex/www/admin domains."

    @transaction.atomic
    def handle(self, *args: object, **options: object) -> None:
        schema = get_public_schema_name()
        tenant, created = Client.objects.get_or_create(
            schema_name=schema,
            defaults={"name": "Platform", "slug": schema, "status": Client.Status.ACTIVE},
        )
        self.stdout.write(f"{'Created' if created else 'Found'} public tenant '{schema}'.")

        apex = settings.BASE_DOMAIN
        wanted = [
            (apex, True),
            (f"www.{apex}", False),
            (f"{settings.ADMIN_SUBDOMAIN}.{apex}", False),
        ]
        for host, primary in wanted:
            domain, made = Domain.objects.get_or_create(
                domain=host, defaults={"tenant": tenant, "is_primary": primary}
            )
            if domain.tenant_id != tenant.pk:
                self.stderr.write(
                    self.style.ERROR(f"Domain {host} belongs to another tenant; left unchanged.")
                )
                continue
            self.stdout.write(f"{'Added' if made else 'Kept'} domain {host}.")
        self.stdout.write(self.style.SUCCESS("Public tenant ready."))
