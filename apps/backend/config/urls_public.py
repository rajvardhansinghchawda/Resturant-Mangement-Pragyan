"""Routes for the public schema: apex, www and admin hosts (PRD §6.2).

Superadmin endpoints (/api/v1/superadmin/*) arrive in Sprint 1.
"""

from config.urls_common import api_docs_urlpatterns, api_not_found_urlpatterns

urlpatterns = [*api_docs_urlpatterns, *api_not_found_urlpatterns]

handler404 = "common.errors.json_404_view"
handler500 = "common.errors.json_500_view"
