"""Health probes answer on any host, before tenant resolution, against real DB + Redis."""

import pytest
from django.test import override_settings


@pytest.mark.django_db
def test_live_on_unknown_host(client):
    response = client.get("/api/v1/health/live", HTTP_HOST="no-such-tenant.localhost")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_ready_checks_database_and_redis(client):
    response = client.get("/api/v1/health/ready/", HTTP_HOST="localhost")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}


@pytest.mark.django_db
@override_settings(REDIS_URL="redis://127.0.0.1:1/0")
def test_ready_fails_when_redis_is_down(client):
    response = client.get("/api/v1/health/ready", HTTP_HOST="localhost")
    assert response.status_code == 503
    assert response.json()["checks"] == {"database": "ok", "redis": "fail"}


@pytest.mark.django_db
def test_health_post_is_not_answered_by_probe(client, public_tenant):
    response = client.post("/api/v1/health/live", HTTP_HOST="localhost")
    assert response.status_code != 200
