from django.apps import AppConfig


class ReportsConfig(AppConfig):
    name = "apps.tenant.reports"
    label = "reports"
    verbose_name = "Reports"

    def ready(self) -> None:
        from apps.tenant.reports import signals

        signals.connect()
