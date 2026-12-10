from django.urls import path

from apps.shared.tenancy import views

superadmin_urlpatterns = [
    path("api/v1/superadmin/tenants/", views.TenantListView.as_view(), name="sa-tenants"),
    path(
        "api/v1/superadmin/tenants/<slug:slug>/",
        views.TenantDetailView.as_view(),
        name="sa-tenant",
    ),
    path(
        "api/v1/superadmin/tenants/<slug:slug>/retry",
        views.TenantRetryView.as_view(),
        name="sa-tenant-retry",
    ),
    path(
        "api/v1/superadmin/tenants/<slug:slug>/suspend",
        views.TenantSuspendView.as_view(),
        name="sa-tenant-suspend",
    ),
    path(
        "api/v1/superadmin/tenants/<slug:slug>/activate",
        views.TenantActivateView.as_view(),
        name="sa-tenant-activate",
    ),
]
