"""Restaurant set-up routes: profile, GST, invoice numbering, go-live checklist."""

from django.urls import path

from apps.tenant.restaurant import views

urlpatterns = [
    path("api/v1/settings/profile/", views.ProfileView.as_view(), name="profile"),
    path(
        "api/v1/settings/tax-verification",
        views.TaxVerificationView.as_view(),
        name="tax-verification",
    ),
    path(
        "api/v1/settings/tax-configurations/",
        views.TaxConfigurationListView.as_view(),
        name="tax-configurations",
    ),
    path(
        "api/v1/settings/tax-configurations/<uuid:public_id>/",
        views.TaxConfigurationDetailView.as_view(),
        name="tax-configuration",
    ),
    path(
        "api/v1/settings/tax-categories/",
        views.TaxCategoryListView.as_view(),
        name="tax-categories",
    ),
    path(
        "api/v1/settings/tax-categories/<uuid:public_id>/",
        views.TaxCategoryDetailView.as_view(),
        name="tax-category",
    ),
    path(
        "api/v1/settings/tax-categories/<uuid:public_id>/rates/",
        views.TaxRateCreateView.as_view(),
        name="tax-category-rates",
    ),
    path(
        "api/v1/settings/tax-rates/<uuid:public_id>/",
        views.TaxRateDetailView.as_view(),
        name="tax-rate",
    ),
    path(
        "api/v1/settings/invoice-series/",
        views.InvoiceSeriesListView.as_view(),
        name="invoice-series-list",
    ),
    path(
        "api/v1/settings/invoice-series/<uuid:public_id>/",
        views.InvoiceSeriesDetailView.as_view(),
        name="invoice-series",
    ),
    path("api/v1/settings/go-live/", views.GoLiveView.as_view(), name="go-live"),
]
