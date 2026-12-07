"""Routes for tenant hosts (<slug>.<BASE_DOMAIN>). Module routes are added per sprint."""

from config.urls_common import api_docs_urlpatterns, api_not_found_urlpatterns

urlpatterns = [*api_docs_urlpatterns, *api_not_found_urlpatterns]

handler404 = "common.errors.json_404_view"
handler500 = "common.errors.json_500_view"
