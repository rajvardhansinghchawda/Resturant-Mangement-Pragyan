"""Dashboard, report and day-end routes (build plan §11, §13). See views.py."""

from django.urls import path

from apps.tenant.reports import views
from apps.tenant.reports.catalog import DEFINITIONS

urlpatterns = [
    path("api/v1/dashboard", views.DashboardView.as_view(), name="dashboard"),
    *(
        path(
            f"api/v1/reports/{d.slug}",
            views.ReportView.as_view(definition=d),
            name=f"report-{d.slug}",
        )
        for d in DEFINITIONS
    ),
    path("api/v1/day-end", views.DayEndView.as_view(), name="day-end"),
    path("api/v1/day-end/close", views.DayCloseView.as_view(), name="day-end-close"),
    path("api/v1/day-end/print", views.DayPrintView.as_view(), name="day-end-print"),
]
