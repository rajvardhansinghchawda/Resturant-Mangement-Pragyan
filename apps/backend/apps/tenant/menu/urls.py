"""Menu routes."""

from django.urls import path

from apps.tenant.menu import views

urlpatterns = [
    path("api/v1/menu/categories/", views.CategoryListView.as_view(), name="menu-categories"),
    path(
        "api/v1/menu/categories/<uuid:public_id>/",
        views.CategoryDetailView.as_view(),
        name="menu-category",
    ),
    path("api/v1/menu/items/", views.ItemListView.as_view(), name="menu-items"),
    path("api/v1/menu/items/<uuid:public_id>/", views.ItemDetailView.as_view(), name="menu-item"),
    path(
        "api/v1/menu/items/<uuid:public_id>/availability",
        views.ItemAvailabilityView.as_view(),
        name="menu-item-availability",
    ),
    path(
        "api/v1/menu/items/<uuid:public_id>/outlets/<uuid:outlet_id>/",
        views.ItemOutletView.as_view(),
        name="menu-item-outlet",
    ),
    path(
        "api/v1/menu/modifier-groups/",
        views.ModifierGroupListView.as_view(),
        name="menu-modifier-groups",
    ),
    path(
        "api/v1/menu/modifier-groups/<uuid:public_id>/",
        views.ModifierGroupDetailView.as_view(),
        name="menu-modifier-group",
    ),
    path("api/v1/menu/import", views.MenuImportView.as_view(), name="menu-import"),
    path("api/v1/menu/pos-menu/", views.PosMenuView.as_view(), name="pos-menu"),
]
