import os

from celery import Celery
from celery.schedules import crontab
from celery.signals import task_postrun, task_prerun

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

app = Celery("restaurant_os", include=["common.tasks"])
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

app.conf.beat_schedule = {
    # ADR 0003: expired session rows are deleted daily (03:30 IST = 22:00 UTC).
    "clear-expired-sessions": {
        "task": "identity.clear_expired_sessions",
        "schedule": crontab(hour=22, minute=0),
    },
    # Build plan §6.2: idempotency records are kept 24 hours (22:15 UTC = 03:45 IST).
    "purge-idempotency-records": {
        "task": "idempotency.purge_expired",
        "schedule": crontab(hour=22, minute=15),
    },
    # Build plan §12.9: each outlet's low-stock digest goes out once a day after its own
    # low_stock_digest_time (default 22:30 local); checked every 15 minutes.
    "low-stock-digests": {
        "task": "inventory.send_low_stock_digests",
        "schedule": crontab(minute="*/15"),
    },
    # Build plan §12.12: balance == sum of movements, nightly (21:45 UTC = 03:15 IST).
    "check-stock-ledgers": {
        "task": "inventory.check_ledgers",
        "schedule": crontab(hour=21, minute=45),
    },
    # Build plan §17: every bill adds up to its lines and payments, nightly (03:20 IST).
    "check-billing-totals": {
        "task": "reports.check_billing_totals",
        "schedule": crontab(hour=21, minute=50),
    },
}


# Every task starts and ends on the public schema (PRD §16.3): a task that switched to
# a tenant and then crashed can't leave the next task in that tenant's schema.
@task_prerun.connect
def _public_before_task(task: object = None, **kwargs: object) -> None:
    from common.tenant_tasks import reset_to_public

    reset_to_public(task)


@task_postrun.connect
def _public_after_task(task: object = None, **kwargs: object) -> None:
    from common.tenant_tasks import reset_to_public

    reset_to_public(task)
