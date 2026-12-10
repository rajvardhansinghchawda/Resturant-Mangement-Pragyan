"""Inventory routes (build plan §12). See views.py for the table."""

from django.urls import path

from apps.tenant.inventory import views

INV = "api/v1/inventory"

urlpatterns = [
    path(f"{INV}/units/", views.UnitListView.as_view(), name="inventory-units"),
    path(f"{INV}/ingredients/", views.IngredientListView.as_view(), name="inventory-ingredients"),
    path(
        f"{INV}/ingredients/<uuid:public_id>/",
        views.IngredientDetailView.as_view(),
        name="inventory-ingredient",
    ),
    path(
        f"{INV}/ingredients/<uuid:public_id>/levels",
        views.IngredientLevelsView.as_view(),
        name="inventory-ingredient-levels",
    ),
    path(f"{INV}/recipes/", views.RecipeListView.as_view(), name="inventory-recipes"),
    path(
        f"{INV}/recipes/<uuid:public_id>/",
        views.RecipeDetailView.as_view(),
        name="inventory-recipe",
    ),
    path(
        f"{INV}/modifier-recipes/",
        views.ModifierRecipeListView.as_view(),
        name="inventory-modifier-recipes",
    ),
    path(
        f"{INV}/modifier-recipes/<uuid:public_id>/",
        views.ModifierRecipeView.as_view(),
        name="inventory-modifier-recipe",
    ),
    path(
        f"{INV}/recipe-coverage",
        views.RecipeCoverageView.as_view(),
        name="inventory-recipe-coverage",
    ),
    path(f"{INV}/stock/", views.StockListView.as_view(), name="inventory-stock"),
    path(f"{INV}/stock/summary", views.StockSummaryView.as_view(), name="inventory-stock-summary"),
    path(f"{INV}/movements/", views.MovementListView.as_view(), name="inventory-movements"),
    path(f"{INV}/preview", views.PreviewView.as_view(), name="inventory-preview"),
    path(f"{INV}/opening-stock", views.OpeningStockView.as_view(), name="inventory-opening"),
    path(f"{INV}/receipts/", views.ReceiptListView.as_view(), name="inventory-receipts"),
    path(
        f"{INV}/receipts/<uuid:public_id>/",
        views.ReceiptDetailView.as_view(),
        name="inventory-receipt",
    ),
    path(f"{INV}/wastage/", views.WastageListView.as_view(), name="inventory-wastage"),
    path(f"{INV}/adjustments/", views.AdjustmentListView.as_view(), name="inventory-adjustments"),
    path(f"{INV}/counts/", views.CountListView.as_view(), name="inventory-counts"),
    path(
        f"{INV}/counts/<uuid:public_id>/", views.CountDetailView.as_view(), name="inventory-count"
    ),
    path(
        f"{INV}/counts/<uuid:public_id>/entries",
        views.CountEntriesView.as_view(),
        name="inventory-count-entries",
    ),
    path(
        f"{INV}/counts/<uuid:public_id>/post",
        views.CountPostView.as_view(),
        name="inventory-count-post",
    ),
    path(
        f"{INV}/counts/<uuid:public_id>/cancel",
        views.CountCancelView.as_view(),
        name="inventory-count-cancel",
    ),
]
