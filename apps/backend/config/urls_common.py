"""URL patterns served on every host (public and tenant).

Health endpoints are answered by common.health.HealthCheckMiddleware before tenant
resolution, so they don't appear here.
"""

from django.urls import path, re_path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from common.errors import json_404_view

api_docs_urlpatterns = [
    path("api/v1/schema/", SpectacularAPIView.as_view(), name="api-schema"),
    path("api/v1/docs/", SpectacularSwaggerView.as_view(url_name="api-schema"), name="api-docs"),
]

# Must be the LAST pattern in each urlconf: unknown /api/* paths get the JSON error shape
# even with DEBUG=True (Django only uses handler404 when DEBUG is off).
api_not_found_urlpatterns = [re_path(r"^api/", json_404_view)]
