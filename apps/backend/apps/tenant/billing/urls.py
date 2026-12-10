"""Billing routes (build plan §10, §11). See views.py and money_views.py for the tables."""

from django.urls import path

from apps.tenant.billing import money_views, views

ORDER = "api/v1/orders/<uuid:public_id>"
INVOICE = "api/v1/invoices/<uuid:public_id>"
CREDIT_NOTE = "api/v1/credit-notes/<uuid:public_id>"
SESSION = "api/v1/cash-sessions/<uuid:public_id>"

urlpatterns = [
    path(f"{ORDER}/bill-preview", views.BillPreviewView.as_view(), name="order-bill-preview"),
    path(f"{ORDER}/invoice", views.InvoiceIssueView.as_view(), name="order-invoice"),
    path("api/v1/invoices/", views.InvoiceListView.as_view(), name="invoices"),
    path(f"{INVOICE}/", views.InvoiceDetailView.as_view(), name="invoice"),
    path(f"{INVOICE}/print", views.InvoicePrintView.as_view(), name="invoice-print"),
    # Sprint 4.3-4.5
    path(
        f"{INVOICE}/payments",
        money_views.InvoicePaymentsView.as_view(),
        name="invoice-payments",
    ),
    path(
        "api/v1/payments/<uuid:public_id>/reverse",
        money_views.PaymentReverseView.as_view(),
        name="payment-reverse",
    ),
    path(f"{INVOICE}/void", money_views.InvoiceVoidView.as_view(), name="invoice-void"),
    path(
        f"{INVOICE}/credit-note-preview",
        money_views.CreditNotePreviewView.as_view(),
        name="invoice-credit-note-preview",
    ),
    path(
        f"{INVOICE}/credit-notes",
        money_views.CreditNoteIssueView.as_view(),
        name="invoice-credit-notes",
    ),
    path("api/v1/credit-notes/", money_views.CreditNoteListView.as_view(), name="credit-notes"),
    path(f"{CREDIT_NOTE}/", money_views.CreditNoteDetailView.as_view(), name="credit-note"),
    path(
        f"{CREDIT_NOTE}/print",
        money_views.CreditNotePrintView.as_view(),
        name="credit-note-print",
    ),
    path("api/v1/cash-sessions/", money_views.CashSessionListView.as_view(), name="cash-sessions"),
    path(
        "api/v1/cash-sessions/current",
        money_views.CurrentSessionView.as_view(),
        name="cash-session-current",
    ),
    path(f"{SESSION}/", money_views.CashSessionDetailView.as_view(), name="cash-session"),
    path(
        f"{SESSION}/movements",
        money_views.CashMovementView.as_view(),
        name="cash-session-movements",
    ),
    path(f"{SESSION}/close", money_views.CashSessionCloseView.as_view(), name="cash-session-close"),
]
