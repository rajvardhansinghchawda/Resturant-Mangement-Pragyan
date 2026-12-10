from django.apps import AppConfig


class IdempotencyConfig(AppConfig):
    name = "apps.tenant.idempotency"
    label = "idempotency"
    verbose_name = "Idempotency"
