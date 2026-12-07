import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

app = Celery("restaurant_os", include=["common.tasks"])
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
# Tenant-aware task base (schema set from a validated payload, PRD §16.3) lands with the
# first tenant task in Sprint 1 (provisioning).
