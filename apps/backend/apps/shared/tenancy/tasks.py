from __future__ import annotations

from celery import Task, shared_task
from django.db import OperationalError

from apps.shared.tenancy.services import run_provisioning


@shared_task(
    bind=True,
    name="tenancy.provision_tenant",
    acks_late=True,
    autoretry_for=(OperationalError,),  # database blips only; logic errors fail at once
    retry_backoff=True,
    retry_backoff_max=300,
    max_retries=3,
)
def provision_tenant(self: Task, schema_name: str) -> str:
    """Run (or resume) provisioning. The payload is only the schema name (PRD §16.3).
    Failures are recorded as ProvisioningEvents; retry with the superadmin API or
    ``manage.py provision_tenant --slug <slug>``."""
    client = run_provisioning(schema_name, task_id=str(self.request.id or ""))
    return str(client.status)
