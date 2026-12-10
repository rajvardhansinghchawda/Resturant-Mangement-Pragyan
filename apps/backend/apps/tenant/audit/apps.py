from django.apps import AppConfig


class AuditConfig(AppConfig):
    name = "apps.tenant.audit"
    label = "audit"
    verbose_name = "Audit"
