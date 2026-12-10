"""Host-based tenant resolution (build plan §5 rules; edge case T7)."""

import json

import pytest
from django.core.management import call_command

from apps.shared.tenancy.models import Client, Domain


@pytest.mark.django_db
def test_create_public_tenant_is_idempotent():
    call_command("create_public_tenant", verbosity=0)
    call_command("create_public_tenant", verbosity=0)
    assert Client.objects.filter(schema_name="public").count() == 1
    public = Client.objects.get(schema_name="public")
    assert set(Domain.objects.filter(tenant=public).values_list("domain", flat=True)) == {
        "localhost",
        "www.localhost",
        "admin.localhost",
    }
    assert Domain.objects.get(domain="localhost").is_primary


@pytest.mark.django_db
def test_unknown_tenant_host_is_json_404(client, public_tenant):
    response = client.get("/api/v1/anything", HTTP_HOST="nobody.localhost")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "not_found"
    assert body["error"]["request_id"] == response["X-Request-ID"]


@pytest.mark.django_db
def test_unknown_host_looks_like_any_other_404(client, public_tenant):
    """An unknown tenant must be indistinguishable from a missing URL on a real host."""
    unknown = client.get("/api/v1/nope", HTTP_HOST="nobody.localhost").json()["error"]
    missing = client.get("/api/v1/nope", HTTP_HOST="localhost").json()["error"]
    unknown.pop("request_id")
    missing.pop("request_id")
    assert unknown == missing


@pytest.mark.django_db
def test_unknown_api_path_is_json_even_with_debug(client, public_tenant, settings):
    settings.DEBUG = True  # Django would otherwise render its HTML technical 404
    response = client.get("/api/v1/nope", HTTP_HOST="localhost")
    assert response.status_code == 404
    assert response["Content-Type"] == "application/json"
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.django_db
def test_host_outside_allowed_hosts_is_rejected(client, public_tenant):
    response = client.get("/api/v1/health/live/x", HTTP_HOST="evil.example.com")
    assert response.status_code in (400, 404)


@pytest.mark.django_db
def test_public_host_routes_to_public_urlconf(client, public_tenant):
    # Docs are staff-only outside dev, so an anonymous call is refused, in JSON.
    response = client.get(
        "/api/v1/schema/", HTTP_HOST="localhost", HTTP_ACCEPT="application/vnd.oai.openapi+json"
    )
    assert response.status_code == 401
    assert json.loads(response.content)["error"]["code"] == "not_authenticated"


@pytest.mark.django_db
def test_request_id_is_echoed_when_valid(client, public_tenant):
    response = client.get(
        "/api/v1/nope", HTTP_HOST="localhost", HTTP_X_REQUEST_ID="trace-abc-12345"
    )
    assert response["X-Request-ID"] == "trace-abc-12345"


@pytest.mark.django_db
def test_invalid_request_id_is_replaced(client, public_tenant):
    response = client.get("/api/v1/nope", HTTP_HOST="localhost", HTTP_X_REQUEST_ID="bad id!")
    assert response["X-Request-ID"] != "bad id!"
    assert len(response["X-Request-ID"]) == 32
