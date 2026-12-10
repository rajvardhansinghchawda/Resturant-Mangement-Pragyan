"""Nightly reconciliation of bill totals (build plan §17)."""

from __future__ import annotations

import logging

from celery import shared_task

from apps.shared.tenancy.models import Client
from common.tenant_tasks import tenant_scope

log = logging.getLogger(__name__)


@shared_task(name="reports.check_billing_totals")
def check_billing_totals() -> int:
    from apps.tenant.reports.reconcile import problems

    bad = 0
    for client in list(
        Client.objects.filter(status=Client.Status.ACTIVE).exclude(schema_name="public")
    ):
        with tenant_scope(client.schema_name):
            for problem in problems():
                bad += 1
                log.error("billing mismatch in %s: %s", client.slug, problem)
    return bad
