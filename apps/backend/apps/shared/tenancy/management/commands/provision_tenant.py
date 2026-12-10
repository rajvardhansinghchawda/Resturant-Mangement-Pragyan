"""Create a tenant, or resume one whose provisioning stopped (build plan Sprint 1.1).

    python manage.py provision_tenant --slug desirasoi --name "Desi Rasoi" \\
        --owner-email owner@desirasoi.in --owner-name "Owner Name" \\
        [--owner-password "dev-only-password"] [--outlet-name "Vijaynagar"] [--async]

Runs the steps here and now (in this process) unless ``--async`` is given, in which case
a Celery worker does them. Running it again for an existing slug resumes the
provisioning from the first unfinished step (edge case T5); for an ACTIVE tenant it
does nothing.

``--owner-password`` is for development only (it ends up in shell history). Without it
the owner gets a "set your password" email (Mailpit in development).
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.shared.tenancy import services
from apps.shared.tenancy.models import Client
from common.errors import ApiError


class Command(BaseCommand):
    help = "Provision a tenant (or resume a failed provisioning)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--slug", required=True)
        parser.add_argument("--name", help="Business name (required for a new tenant)")
        parser.add_argument("--owner-email", help="Owner's email (required for a new tenant)")
        parser.add_argument("--owner-name", default="")
        parser.add_argument("--owner-password", default=None, help="Development only")
        parser.add_argument("--outlet-name", default="Main outlet")
        parser.add_argument("--async", action="store_true", dest="run_async")

    def handle(self, *args: Any, **opts: Any) -> None:
        try:
            slug = services.validate_slug(opts["slug"])
            client = Client.objects.filter(slug=slug).first()
            if client is None:
                if not opts["name"] or not opts["owner_email"]:
                    raise CommandError("--name and --owner-email are required for a new tenant.")
                client = services.request_provisioning(
                    services.ProvisionRequest(
                        name=opts["name"],
                        slug=slug,
                        owner_email=opts["owner_email"],
                        owner_name=opts["owner_name"],
                        outlet_name=opts["outlet_name"],
                    ),
                    enqueue=opts["run_async"],
                )
                self.stdout.write(f"Created tenant '{slug}' (schema {client.schema_name}).")
            elif client.status == Client.Status.ACTIVE:
                self.stdout.write(self.style.SUCCESS(f"Tenant '{slug}' is already active."))
                return
            elif opts["run_async"]:
                services.retry_provisioning(client)

            if opts["run_async"]:
                self.stdout.write("Queued; a Celery worker will finish it.")
                return
            client = services.run_provisioning(
                client.schema_name, owner_password=opts["owner_password"]
            )
        except ApiError as exc:
            raise CommandError(f"{exc.message} {exc.details or ''}".strip()) from exc

        for event in client.provisioning_events.all():
            self.stdout.write(f"  {event.step:<10} {event.status:<10} {event.message}")
        self.stdout.write(
            self.style.SUCCESS(
                f"Tenant '{slug}' is {client.status}: http://{services.domain_for(slug)}"
            )
        )
