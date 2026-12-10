"""Running code for one tenant outside a web request: Celery tasks, commands
(PRD §16.3, §7.6).

    @shared_task(name="reports.generate_export")
    def generate_export(schema_name: str, job_id: str) -> None:
        with tenant_scope(schema_name):
            job = ExportJob.objects.get(public_id=job_id)   # tenant A's schema only
            ...

- The task payload carries the schema name (taken from ``request.tenant`` by the API,
  never from the browser) plus record ids. Never tenant data.
- ``tenant_scope`` checks that the tenant exists and is ACTIVE, switches the connection
  to its schema, and switches back to public afterwards, also after an exception.
- As a second guard, ``config/celery.py`` resets the connection to public after every
  task, so one task can never leave the next one inside a tenant schema.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from django.db import connection
from django_tenants.utils import get_tenant_model, tenant_context


@contextmanager
def tenant_scope(schema_name: str, *, require_active: bool = True) -> Generator[Any]:
    model = get_tenant_model()
    qs = model.objects.filter(schema_name=schema_name)
    if require_active:
        qs = qs.filter(status="ACTIVE")
    tenant = qs.get()  # DoesNotExist: unknown, or not active
    with tenant_context(tenant):
        yield tenant


def reset_to_public(task: Any = None, **_: Any) -> None:
    """Celery signal handler (task_prerun / task_postrun). Skipped for eager tasks
    (tests): they run inside the caller, whose schema must not change under it."""
    if task is not None and getattr(task.request, "is_eager", False):
        return
    connection.set_schema_to_public()  # type: ignore[attr-defined]
