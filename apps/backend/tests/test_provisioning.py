"""Tenant provisioning (build plan Sprint 1.1; §5 rules and edge cases T4-T7)."""

import pytest
from django.core import mail
from django.core.management import CommandError, call_command
from django_tenants.utils import schema_exists, tenant_context

from apps.shared.identity.models import Role, TenantMembership, User
from apps.shared.platform_audit.models import SaaSAuditEvent
from apps.shared.tenancy import services
from apps.shared.tenancy.models import Client, Domain, ProvisioningEvent
from common.errors import ApiError
from tests.conftest import ADMIN_HOST, PASSWORD

Step = ProvisioningEvent.Step


def _request(slug="newplace", email="boss@newplace.test"):
    return services.ProvisionRequest(name="New Place", slug=slug, owner_email=email)


@pytest.mark.parametrize(
    "slug",
    ["ab", "a" * 31, "1cafe", "-cafe", "cafe-", "Cafe!", "café", "my_cafe", "pg-cafe"],
)
def test_bad_slugs_are_rejected(slug):
    with pytest.raises(ApiError) as exc:
        services.validate_slug(slug)
    assert "slug" in exc.value.details["field_errors"]


@pytest.mark.parametrize("slug", ["admin", "www", "api", "app", "static", "mail", "menu", "public"])
def test_reserved_slugs_are_rejected(slug):
    with pytest.raises(ApiError, match="Some fields"):
        services.validate_slug(slug)


def test_slug_is_trimmed_and_lowercased():
    assert services.validate_slug("  Desi-Rasoi2 ") == "desi-rasoi2"
    assert services.schema_name_for("desi-rasoi2") == "desi_rasoi2"


@pytest.mark.django_db
def test_full_provisioning_creates_a_working_tenant(public_tenant):
    client = services.request_provisioning(_request(), enqueue=False)
    assert client.status == Client.Status.PROVISIONING
    assert Domain.objects.get(tenant=client).domain == "newplace.localhost"

    client = services.run_provisioning(client.schema_name)

    assert client.status == Client.Status.ACTIVE
    assert schema_exists("newplace")
    steps = list(client.provisioning_events.values_list("step", "status"))
    assert steps == [(s, "SUCCEEDED") for s in [*Step.values]]

    owner = User.objects.get(email="boss@newplace.test")
    membership = TenantMembership.objects.get(user=owner, tenant=client)
    assert (membership.role, membership.status) == (Role.OWNER, "ACTIVE")
    assert not owner.has_usable_password()  # will set it from the email
    assert len(mail.outbox) == 1
    assert "newplace.localhost/reset-password?uid=" in mail.outbox[0].body

    from apps.tenant.access.models import Role as TenantRole
    from apps.tenant.outlets.models import Outlet

    with tenant_context(client):
        assert set(TenantRole.objects.values_list("code", flat=True)) == set(Role.values)
        assert Outlet.objects.get().code == "MAIN"
    assert SaaSAuditEvent.objects.filter(tenant_id=client.pk).count() == 2  # requested + active


@pytest.mark.django_db
def test_failed_step_is_resumed_not_repeated(public_tenant, monkeypatch):
    """T5: a failure leaves the tenant PROVISIONING with a FAILED event; a retry skips
    the finished steps and completes."""
    client = services.request_provisioning(_request(), enqueue=False)
    calls = {"schema": 0}
    original_schema = services._step_schema

    def counting_schema(*args):
        calls["schema"] += 1
        original_schema(*args)

    def broken_seed(*args):
        raise RuntimeError("seed exploded")

    monkeypatch.setattr(
        services,
        "STEPS",
        [(Step.SCHEMA, counting_schema), (Step.SEED, broken_seed), *services.STEPS[2:]],
    )
    with pytest.raises(RuntimeError):
        services.run_provisioning(client.schema_name)
    client.refresh_from_db()
    assert client.status == Client.Status.PROVISIONING
    failed = client.provisioning_events.get(status="FAILED")
    assert (failed.step, failed.message) == (Step.SEED, "RuntimeError: seed exploded")

    monkeypatch.setattr(
        services,
        "STEPS",
        [(Step.SCHEMA, counting_schema), (Step.SEED, services._step_seed), *services.STEPS[2:]],
    )
    client = services.run_provisioning(client.schema_name)
    assert client.status == Client.Status.ACTIVE
    assert calls["schema"] == 1  # not run again


@pytest.mark.django_db
def test_provisioning_an_active_tenant_does_nothing(tenants):
    client = services.run_provisioning("desirasoi")
    assert client.status == Client.Status.ACTIVE


@pytest.mark.django_db
def test_duplicate_slug_is_a_clean_validation_error(tenants):
    """T6 (sequential half; the database unique constraint covers the race)."""
    with pytest.raises(ApiError) as exc:
        services.request_provisioning(_request(slug="desirasoi"), enqueue=False)
    assert exc.value.details["field_errors"]["slug"] == ["This address is already taken."]


@pytest.mark.django_db
def test_existing_owner_account_is_linked_not_duplicated(tenants):
    """T1: one person, two restaurants, one account."""
    client = services.request_provisioning(_request(email="owner@desirasoi.test"), enqueue=False)
    services.run_provisioning(client.schema_name)
    owner = User.objects.get(email="owner@desirasoi.test")
    assert owner.check_password(PASSWORD)  # untouched
    assert owner.memberships.count() == 2
    assert mail.outbox == []  # already has a password: no set-password email


@pytest.mark.django_db
def test_host_of_a_tenant_still_provisioning_is_404(public_tenant, client):
    services.request_provisioning(_request(), enqueue=False)
    response = client.get("/api/v1/tenant/context", HTTP_HOST="newplace.localhost")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.django_db
def test_command_provisions_and_is_rerunnable(public_tenant, capsys):
    args = ["--slug", "cmdcafe", "--name", "Cmd Cafe", "--owner-email", "o@cmd.test"]
    call_command("provision_tenant", *args, "--owner-password", PASSWORD)
    assert Client.objects.get(slug="cmdcafe").status == Client.Status.ACTIVE
    assert User.objects.get(email="o@cmd.test").check_password(PASSWORD)
    call_command("provision_tenant", "--slug", "cmdcafe")
    assert "already active" in capsys.readouterr().out


@pytest.mark.django_db
def test_command_reports_bad_input(public_tenant):
    with pytest.raises(CommandError, match="lowercase"):
        call_command(
            "provision_tenant", "--slug", "Bad Slug!", "--name", "x", "--owner-email", "a@b.c"
        )
    with pytest.raises(CommandError, match="required"):
        call_command("provision_tenant", "--slug", "newcafe")


# --- Superadmin API ------------------------------------------------------------------------


@pytest.fixture
def superadmin_client(public_tenant):
    from rest_framework.test import APIClient

    User.objects.create_superuser("root@platform.test", PASSWORD)
    client = APIClient(HTTP_HOST=ADMIN_HOST)
    response = client.post(
        "/api/v1/auth/login", {"email": "root@platform.test", "password": PASSWORD}, format="json"
    )
    assert response.status_code == 200, response.content
    assert response.json()["role"] == "PLATFORM_SUPERADMIN"
    return client


@pytest.mark.django_db
def test_superadmin_provisions_through_the_api(
    superadmin_client, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        response = superadmin_client.post(
            "/api/v1/superadmin/tenants/",
            {"name": "Api Cafe", "slug": "apicafe", "owner_email": "o@api.test"},
            format="json",
        )
    assert response.status_code == 202, response.content
    # Celery runs eagerly in tests, so the on-commit task has already finished.
    detail = superadmin_client.get("/api/v1/superadmin/tenants/apicafe/").json()
    assert detail["status"] == "ACTIVE"
    assert detail["primary_domain"] == "apicafe.localhost"
    assert [e["step"] for e in detail["provisioning_events"]][-1] == "ACTIVATE"
    listing = superadmin_client.get("/api/v1/superadmin/tenants/?search=api").json()
    assert [t["slug"] for t in listing["results"]] == ["apicafe"]


@pytest.mark.django_db
def test_superadmin_suspend_logs_everyone_out_and_blocks_with_423(superadmin_client, env_a):
    """T4: suspended mid-service -> 423 tenant_suspended; sessions ended."""
    cashier = env_a.login("CASHIER")
    response = superadmin_client.post(
        "/api/v1/superadmin/tenants/desirasoi/suspend", {"reason": "unpaid"}, format="json"
    )
    assert response.status_code == 200, response.content
    blocked = cashier.get("/api/v1/auth/me")
    assert blocked.status_code == 423
    assert blocked.json()["error"]["code"] == "tenant_suspended"
    login = env_a.client().post(
        "/api/v1/auth/login", {"email": "owner@desirasoi.test", "password": PASSWORD}, format="json"
    )
    assert login.status_code == 423

    superadmin_client.post(
        "/api/v1/superadmin/tenants/desirasoi/activate", {"reason": "paid"}, format="json"
    )
    assert cashier.get("/api/v1/auth/me").status_code == 401  # session was deleted
    env_a.login("CASHIER")  # can log in again


@pytest.mark.django_db
def test_superadmin_api_needs_a_superadmin(env_a):
    from rest_framework.test import APIClient

    client = APIClient(HTTP_HOST=ADMIN_HOST)
    assert client.get("/api/v1/superadmin/tenants/").status_code == 401
    # A restaurant owner can't even log in on the admin host.
    response = client.post(
        "/api/v1/auth/login", {"email": "owner@desirasoi.test", "password": PASSWORD}, format="json"
    )
    assert response.json()["error"]["code"] == "invalid_credentials"
