"""Orders, floor and kitchen routes (build plan §9.8). See views.py for the table."""

from django.urls import path

from apps.tenant.orders import views

ORDER = "api/v1/orders/<uuid:public_id>"
TICKET = "api/v1/kitchen/tickets/<uuid:public_id>"

urlpatterns = [
    path("api/v1/orders/", views.OrderListView.as_view(), name="orders"),
    path(f"{ORDER}/", views.OrderDetailView.as_view(), name="order"),
    path(f"{ORDER}/items/", views.OrderItemsView.as_view(), name="order-items"),
    path(
        f"{ORDER}/items/<uuid:item_id>/cancel",
        views.OrderItemCancelView.as_view(),
        name="order-item-cancel",
    ),
    path(f"{ORDER}/place", views.PlaceOrderView.as_view(), name="order-place"),
    path(f"{ORDER}/send-kot", views.SendKotView.as_view(), name="order-send-kot"),
    path(f"{ORDER}/transition", views.OrderTransitionView.as_view(), name="order-transition"),
    path(f"{ORDER}/cancel", views.OrderCancelView.as_view(), name="order-cancel"),
    path(f"{ORDER}/void", views.OrderVoidView.as_view(), name="order-void"),
    path(f"{ORDER}/hold", views.OrderHoldView.as_view(), name="order-hold"),
    path(f"{ORDER}/resume", views.OrderResumeView.as_view(), name="order-resume"),
    path(f"{ORDER}/move-table", views.OrderMoveTableView.as_view(), name="order-move-table"),
    path("api/v1/floor/", views.FloorView.as_view(), name="floor"),
    path("api/v1/kitchen/tickets/", views.TicketListView.as_view(), name="kitchen-tickets"),
    path(f"{TICKET}/status", views.TicketStatusView.as_view(), name="kitchen-ticket-status"),
    path(f"{TICKET}/print", views.TicketPrintView.as_view(), name="kitchen-ticket-print"),
]
