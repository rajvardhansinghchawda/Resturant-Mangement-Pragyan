"""Routes for the public schema: apex, www and admin hosts (PRD §6.2).

Auth (login, me, ...) answers only on the admin host, for platform superadmins; the
Superadmin API likewise (``apps.shared.tenancy.views.IsPlatformSuperadmin``). On the
apex and www hosts those routes answer 404.
"""

from apps.shared.identity.urls import auth_urlpatterns
from apps.shared.tenancy.urls import superadmin_urlpatterns
from config.urls_common import api_docs_urlpatterns, api_not_found_urlpatterns

urlpatterns = [
    *auth_urlpatterns,
    *superadmin_urlpatterns,
    *api_docs_urlpatterns,
    *api_not_found_urlpatterns,
]

handler404 = "common.errors.json_404_view"
handler500 = "common.errors.json_500_view"
