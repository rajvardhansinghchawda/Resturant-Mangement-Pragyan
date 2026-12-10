"""Inventory background jobs (build plan §12.9, §12.12; PRD §16.3).

``inventory.send_low_stock_digests`` runs every 15 minutes from Celery Beat. For each
active tenant and each active outlet whose local time has passed its
``low_stock_digest_time`` (default 22:30), it emails the low / critical / negative
ingredients once per local day to the outlet's members who hold ``reports.inventory``.
``StockDigestLog`` makes it at-most-once per outlet and day, whatever beat does.

``inventory.check_ledgers`` runs nightly and logs any balance that differs from the
sum of its movements (the same check as ``manage.py check_stock_ledger``).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from celery import shared_task
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.shared.identity.models import TenantMembership
from apps.shared.tenancy.models import Client
from apps.tenant.access.context import build_access
from apps.tenant.outlets.models import Outlet
from common.tenant_tasks import tenant_scope

log = logging.getLogger(__name__)
DIGEST_PERMISSION = "reports.inventory"


def _recipients(tenant: Any, outlet: Outlet) -> list[str]:
    emails = []
    members = TenantMembership.objects.filter(
        tenant=tenant, status=TenantMembership.Status.ACTIVE, user__is_active=True
    ).select_related("user")
    for membership in members:
        access = build_access(membership.user_id, tenant)
        if access and access.has(DIGEST_PERMISSION) and access.can_access_outlet(outlet.pk):
            emails.append(membership.user.email)
    return sorted(set(emails))


def _body(outlet: Outlet, rows: list[Any], day: str) -> str:
    lines = [f"Stock alerts for {outlet.name} on {day}:", ""]
    labels = {"NEGATIVE": "NEGATIVE", "CRITICAL": "Critical", "LOW": "Low"}
    for row in rows:
        level = row.critical_level if row.stock_status == "CRITICAL" else row.reorder_level
        lines.append(
            f"- {labels[row.stock_status]}: {row.name}: {row.on_hand} {row.base_uom.code}"
            + (f" (level {level})" if row.stock_status != "NEGATIVE" else "")
        )
    lines += [
        "",
        "Negative stock means sales used more than was recorded: receive the goods "
        "or count the stock.",
    ]
    return "\n".join(lines)


def send_outlet_digest(tenant: Any, outlet: Outlet, now: datetime | None = None) -> bool:
    """Send today's digest for one outlet if it is due and not sent yet. In the tenant's
    schema. Returns True if an email went out."""
    from apps.tenant.inventory.models import StockDigestLog
    from apps.tenant.inventory.selectors import alerts
    from apps.tenant.restaurant.services import settings_for

    now = now or timezone.now()
    local = now.astimezone(ZoneInfo(outlet.timezone or "Asia/Kolkata"))
    due_at = settings_for(outlet).low_stock_digest_time
    if local.time() < due_at:
        return False
    day = local.date()
    rows = alerts(outlet)
    try:
        with transaction.atomic():
            log_row = StockDigestLog.objects.create(outlet=outlet, digest_date=day)
            if not rows:
                return False
            recipients = _recipients(tenant, outlet)
            log_row.flagged, log_row.recipients = len(rows), len(recipients)
            log_row.save(update_fields=["flagged", "recipients"])
    except IntegrityError:
        return False  # already sent today
    if not recipients:
        return False
    send_mail(
        f"Stock alerts: {outlet.name} ({len(rows)} items)",
        _body(outlet, rows, day.strftime("%d %b %Y")),
        None,
        recipients,
    )
    return True


@shared_task(name="inventory.send_low_stock_digests")
def send_low_stock_digests() -> int:
    sent = 0
    for client in list(
        Client.objects.filter(status=Client.Status.ACTIVE).exclude(schema_name="public")
    ):
        with tenant_scope(client.schema_name):
            for outlet in Outlet.objects.filter(is_active=True):
                try:
                    sent += int(send_outlet_digest(client, outlet))
                except Exception:  # one bad outlet must not stop the others
                    log.exception("low-stock digest failed for outlet %s", outlet.pk)
    return sent


@shared_task(name="inventory.check_ledgers")
def check_ledgers() -> int:
    from apps.tenant.inventory.ledger import mismatches

    bad = 0
    for client in list(
        Client.objects.filter(status=Client.Status.ACTIVE).exclude(schema_name="public")
    ):
        with tenant_scope(client.schema_name):
            for m in mismatches():
                bad += 1
                log.error(
                    "stock ledger mismatch in %s: outlet %s ingredient %s balance %s ledger %s",
                    client.slug,
                    m.outlet_id,
                    m.ingredient_id,
                    m.balance,
                    m.ledger,
                )
    return bad
