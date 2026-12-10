"""Outlet, floor (areas, tables) and kitchen station routes."""

from django.urls import path

from apps.tenant.outlets import views

urlpatterns = [
    path("api/v1/outlets/", views.OutletListView.as_view(), name="outlets"),
    path("api/v1/outlets/<uuid:public_id>/", views.OutletDetailView.as_view(), name="outlet"),
    path(
        "api/v1/outlets/<uuid:public_id>/settings/",
        views.OutletSettingsView.as_view(),
        name="outlet-settings",
    ),
    path("api/v1/areas/", views.AreaListView.as_view(), name="areas"),
    path("api/v1/areas/<uuid:public_id>/", views.AreaDetailView.as_view(), name="area"),
    path("api/v1/tables/", views.TableListView.as_view(), name="tables"),
    path("api/v1/tables/<uuid:public_id>/", views.TableDetailView.as_view(), name="table"),
    path("api/v1/stations/", views.StationListView.as_view(), name="stations"),
    path("api/v1/stations/<uuid:public_id>/", views.StationDetailView.as_view(), name="station"),
]
