import pytest
from django.core.management import call_command
from django.db import connection
from rest_framework.test import APIClient

PUBLIC_HOST = "localhost"


@pytest.fixture
def public_tenant(db):
    call_command("create_public_tenant", verbosity=0)
    from apps.shared.tenancy.models import Client

    return Client.objects.get(schema_name="public")


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture(autouse=True)
def _reset_schema():
    """Tenant middleware switches the connection schema; never let it leak between tests."""
    yield
    connection.set_schema_to_public()
