"""Tenant provisioning and lifecycle (PRD §7.4-7.5; build plan §5 rules, T5-T7).

Two phases:

1. ``request_provisioning`` (fast, one transaction): validate the slug, create the
   ``Client`` (status PROVISIONING) and its primary ``Domain``, record a REQUESTED event,
   and, on commit, queue the Celery task.
2. ``run_provisioning`` (slow, in the worker or the command): the steps below. Each
   successful step writes a SUCCEEDED ``ProvisioningEvent``; a re-run skips those, so a
   failed provision continues from where it stopped (T5). The tenant only becomes
   ACTIVE after the last step, so nobody can use a half-built tenant.

       SCHEMA    create the PostgreSQL schema and run tenant migrations
       SEED      default roles + permissions, default outlet
       OWNER     create or link the owner's account; OWNER membership; set-password email
       ACTIVATE  status -> ACTIVE
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.management import call_command
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.utils import timezone
from django_tenants.utils import schema_exists, tenant_context

from apps.shared.identity.models import Role, TenantMembership, User, normalize_email
from apps.shared.identity.sessions import revoke_tenant_sessions
from apps.shared.platform_audit import services as platform_audit
from apps.shared.tenancy.models import Client, Domain, ProvisioningEvent
from common.errors import ApiError, ErrorCode
from common.request_meta import app_url

logger = logging.getLogger(__name__)

# Build plan §5: lowercase a-z0-9-, 3-30 chars, not reserved. Also: starts with a
# letter and doesn't end with "-", because the slug becomes a PostgreSQL schema name
# ("-" -> "_"), and schema names can't start with a digit or with "pg_".
SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,28}[a-z0-9]$")
RESERVED_SLUGS = frozenset(
    {"admin", "www", "api", "app", "static", "mail", "menu", "help", "status", "public"}
)

Step = ProvisioningEvent.Step


def _field_error(field: str, message: str) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_ERROR,
        "Some fields are invalid.",
        details={"field_errors": {field: [message]}},
    )


def validate_slug(raw: str) -> str:
    slug = (raw or "").strip().lower()
    if not SLUG_RE.match(slug):
        raise _field_error(
            "slug",
            "Use 3-30 lowercase letters, digits or hyphens, starting with a letter "
            "and not ending with a hyphen.",
        )
    if slug in RESERVED_SLUGS or slug.startswith("pg-"):
        raise _field_error("slug", "This address is reserved.")
    return slug


def schema_name_for(slug: str) -> str:
    return slug.replace("-", "_")


def domain_for(slug: str) -> str:
    return f"{slug}.{settings.BASE_DOMAIN}"


@dataclass(frozen=True)
class ProvisionRequest:
    name: str
    slug: str
    owner_email: str
    owner_name: str = ""
    outlet_name: str = "Main outlet"


def request_provisioning(
    req: ProvisionRequest,
    *,
    request: HttpRequest | None = None,
    enqueue: bool = True,
) -> Client:
    """Phase 1. Raises a validation_error ApiError for a bad or taken slug (T6)."""
    slug = validate_slug(req.slug)
    name = req.name.strip()
    if not name:
        raise _field_error("name", "Enter the business name.")
    owner_email = normalize_email(req.owner_email)
    try:
        validate_email(owner_email)
    except DjangoValidationError as exc:
        raise _field_error("owner_email", "Enter a valid email address.") from exc

    taken = _field_error("slug", "This address is already taken.")
    with transaction.atomic():
        if Client.objects.filter(slug=slug).exists():
            raise taken
        try:
            with transaction.atomic():  # savepoint: a race lands here, not in a 500
                client: Client = Client.objects.create(
                    schema_name=schema_name_for(slug),
                    slug=slug,
                    name=name,
                    status=Client.Status.PROVISIONING,
                )
                Domain.objects.create(domain=domain_for(slug), tenant=client, is_primary=True)
        except (IntegrityError, DjangoValidationError) as exc:
            raise taken from exc
        ProvisioningEvent.objects.create(
            tenant=client,
            step=Step.REQUESTED,
            status=ProvisioningEvent.Status.SUCCEEDED,
            data={
                "owner_email": owner_email,
                "owner_name": req.owner_name.strip(),
                "outlet_name": req.outlet_name.strip() or "Main outlet",
            },
        )
        platform_audit.record_platform_event(
            platform_audit.TENANT_PROVISION_REQUESTED,
            request=request,
            tenant_id=client.pk,
            target_type="tenant",
            target_id=slug,
            data={"name": name, "owner_email": owner_email},
        )
        if enqueue:
            enqueue_provisioning(client)
    return client


def enqueue_provisioning(client: Client) -> None:
    from apps.shared.tenancy.tasks import provision_tenant

    schema = client.schema_name
    transaction.on_commit(lambda: provision_tenant.delay(schema))


# --- Phase 2: the steps --------------------------------------------------------------------


def _step_schema(client: Client, params: dict[str, Any], owner_password: str | None) -> None:
    if schema_exists(client.schema_name):
        # A previous attempt created it; bring its migrations up to date.
        call_command(
            "migrate_schemas",
            tenant=True,
            schema_name=client.schema_name,
            interactive=False,
            verbosity=0,
        )
    else:
        client.create_schema(check_if_exists=True, verbosity=0)


def _step_seed(client: Client, params: dict[str, Any], owner_password: str | None) -> None:
    from apps.tenant.access.services import sync_default_roles
    from apps.tenant.outlets.models import Outlet
    from apps.tenant.restaurant.services import ensure_outlet_setup

    with tenant_context(client):
        sync_default_roles()
        outlet, _ = Outlet.objects.get_or_create(
            code="MAIN", defaults={"name": params.get("outlet_name") or "Main outlet"}
        )
        # Settings with the defaults, a default "Kitchen" station, this year's invoice
        # series. Profile, GST default and tax templates come from tenant migrations.
        ensure_outlet_setup(outlet)


def _step_owner(client: Client, params: dict[str, Any], owner_password: str | None) -> None:
    from apps.shared.identity.tasks import send_password_email
    from apps.tenant.audit import actions
    from apps.tenant.audit.services import record_event

    email = params["owner_email"]
    user = User.objects.filter(email=email).first()
    if user is None:
        user = User.objects.create_user(
            email, password=owner_password, full_name=params.get("owner_name", "")
        )
    membership, created = TenantMembership.objects.get_or_create(
        user=user,
        tenant=client,
        defaults={
            "role": Role.OWNER,
            "status": TenantMembership.Status.ACTIVE,
            "joined_at": timezone.now(),
        },
    )
    if created:
        with tenant_context(client):
            record_event(
                actions.MEMBER_ADDED,
                target_type="member",
                target_id=membership.public_id,
                after={"email": email, "role": Role.OWNER},
                data={"source": "provisioning"},
            )
    if not user.has_usable_password():
        base_url = app_url(domain_for(client.slug), "")
        user_id = user.pk
        transaction.on_commit(lambda: send_password_email.delay(user_id, base_url, "invite"))


def _step_activate(client: Client, params: dict[str, Any], owner_password: str | None) -> None:
    client.status = Client.Status.ACTIVE
    client.save(update_fields=["status", "updated_at"])
    platform_audit.record_platform_event(
        platform_audit.TENANT_ACTIVATED,
        tenant_id=client.pk,
        target_type="tenant",
        target_id=client.slug,
    )


STEPS: list[tuple[str, Callable[[Client, dict[str, Any], str | None], None]]] = [
    (Step.SCHEMA, _step_schema),
    (Step.SEED, _step_seed),
    (Step.OWNER, _step_owner),
    (Step.ACTIVATE, _step_activate),
]


def completed_steps(client: Client) -> set[str]:
    return set(
        client.provisioning_events.filter(status=ProvisioningEvent.Status.SUCCEEDED).values_list(
            "step", flat=True
        )
    )


def run_provisioning(
    schema_name: str, *, owner_password: str | None = None, task_id: str = ""
) -> Client:
    """Phase 2. Idempotent: finished steps are skipped; an ACTIVE tenant is left alone.
    A failing step records a FAILED event and re-raises; the tenant stays PROVISIONING.

    ``owner_password`` is for the command line in development only. Without it the
    owner gets a set-password email.
    """
    client: Client = Client.objects.get(schema_name=schema_name)
    if client.status == Client.Status.ACTIVE:
        return client
    if client.status != Client.Status.PROVISIONING:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION,
            f"Tenant is {client.status}; only a PROVISIONING tenant can be provisioned.",
        )
    requested = client.provisioning_events.filter(step=Step.REQUESTED).first()
    params: dict[str, Any] = requested.data if requested else {}
    done = completed_steps(client)

    for step, run in STEPS:
        if step in done:
            continue
        try:
            with transaction.atomic():
                run(client, params, owner_password)
                ProvisioningEvent.objects.create(
                    tenant=client,
                    step=step,
                    status=ProvisioningEvent.Status.SUCCEEDED,
                    task_id=task_id,
                )
        except Exception as exc:
            logger.exception("Provisioning step %s failed for %s", step, schema_name)
            ProvisioningEvent.objects.create(
                tenant=client,
                step=step,
                status=ProvisioningEvent.Status.FAILED,
                message=f"{type(exc).__name__}: {exc}"[:2000],
                task_id=task_id,
            )
            raise
    client.refresh_from_db()
    return client


def retry_provisioning(client: Client, *, request: HttpRequest | None = None) -> None:
    if client.status != Client.Status.PROVISIONING:
        raise ApiError(
            ErrorCode.INVALID_TRANSITION, f"Tenant is {client.status}; nothing to retry."
        )
    with transaction.atomic():
        platform_audit.record_platform_event(
            platform_audit.TENANT_PROVISION_RETRIED,
            request=request,
            tenant_id=client.pk,
            target_type="tenant",
            target_id=client.slug,
        )
        enqueue_provisioning(client)


# --- Lifecycle -------------------------------------------------------------------------------


@transaction.atomic
def suspend_tenant(client: Client, *, reason: str, request: HttpRequest | None = None) -> Client:
    """T4: everyone on the tenant is logged out; every API call then answers 423.
    Requests that already committed stay committed."""
    client = Client.objects.select_for_update().get(pk=client.pk)
    if client.status != Client.Status.ACTIVE:
        raise ApiError(ErrorCode.INVALID_TRANSITION, f"Tenant is {client.status}, not ACTIVE.")
    client.status = Client.Status.SUSPENDED
    client.save(update_fields=["status", "updated_at"])
    revoke_tenant_sessions(client.schema_name)
    platform_audit.record_platform_event(
        platform_audit.TENANT_SUSPENDED,
        request=request,
        tenant_id=client.pk,
        target_type="tenant",
        target_id=client.slug,
        data={"reason": reason},
    )
    return client


@transaction.atomic
def reactivate_tenant(client: Client, *, reason: str, request: HttpRequest | None = None) -> Client:
    client = Client.objects.select_for_update().get(pk=client.pk)
    if client.status != Client.Status.SUSPENDED:
        raise ApiError(ErrorCode.INVALID_TRANSITION, f"Tenant is {client.status}, not SUSPENDED.")
    client.status = Client.Status.ACTIVE
    client.save(update_fields=["status", "updated_at"])
    platform_audit.record_platform_event(
        platform_audit.TENANT_REACTIVATED,
        request=request,
        tenant_id=client.pk,
        target_type="tenant",
        target_id=client.slug,
        data={"reason": reason},
    )
    return client
