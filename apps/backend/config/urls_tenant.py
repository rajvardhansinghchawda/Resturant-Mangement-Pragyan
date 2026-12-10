"""Routes for tenant hosts (<slug>.<BASE_DOMAIN>). Module routes are added per sprint.

Path style: collections and objects end with "/" (``/members/``, ``/members/{id}/``);
actions and auth endpoints don't (``/members/{id}/deactivate``, ``/auth/login``).
"""

from django.urls import path

from apps.shared.identity.urls import auth_urlpatterns, tenant_only_urlpatterns
from apps.tenant.access import views as access_views
from apps.tenant.audit import views as audit_views
from apps.tenant.billing.urls import urlpatterns as billing_urlpatterns
from apps.tenant.inventory.urls import urlpatterns as inventory_urlpatterns
from apps.tenant.menu.urls import urlpatterns as menu_urlpatterns
from apps.tenant.orders.urls import urlpatterns as order_urlpatterns
from apps.tenant.outlets.urls import urlpatterns as outlet_urlpatterns
from apps.tenant.reports.urls import urlpatterns as report_urlpatterns
from apps.tenant.restaurant.urls import urlpatterns as restaurant_urlpatterns
from config.urls_common import api_docs_urlpatterns, api_not_found_urlpatterns

urlpatterns = [
    *auth_urlpatterns,
    *tenant_only_urlpatterns,
    *outlet_urlpatterns,
    *restaurant_urlpatterns,
    *menu_urlpatterns,
    *order_urlpatterns,
    *billing_urlpatterns,
    *inventory_urlpatterns,
    *report_urlpatterns,
    path("api/v1/members/", access_views.MemberListView.as_view(), name="members"),
    path(
        "api/v1/members/<uuid:public_id>/",
        access_views.MemberDetailView.as_view(),
        name="member",
    ),
    path(
        "api/v1/members/<uuid:public_id>/deactivate",
        access_views.MemberDeactivateView.as_view(),
        name="member-deactivate",
    ),
    path(
        "api/v1/members/<uuid:public_id>/reactivate",
        access_views.MemberReactivateView.as_view(),
        name="member-reactivate",
    ),
    path(
        "api/v1/approvals/approvers",
        access_views.ApproverListView.as_view(),
        name="approvers",
    ),
    path("api/v1/audit/events/", audit_views.AuditEventListView.as_view(), name="audit-events"),
    *api_docs_urlpatterns,
    *api_not_found_urlpatterns,
]

handler404 = "common.errors.json_404_view"
handler500 = "common.errors.json_500_view"
