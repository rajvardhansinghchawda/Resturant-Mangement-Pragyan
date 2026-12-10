"""Daily clean-up of idempotency records older than 24 hours, in every active tenant."""

from __future__ import annotations

from celery import shared_task

from apps.shared.tenancy.models import Client
from common.tenant_tasks import tenant_scope


@shared_task(name="idempotency.purge_expired")
def purge_expired_records() -> int:
    from apps.tenant.idempotency.decorators import purge_expired

    total = 0
    schemas = Client.objects.filter(status=Client.Status.ACTIVE).values_list(
        "schema_name", flat=True
    )
    for schema in list(schemas):
        with tenant_scope(schema):
            total += purge_expired()
    return total
