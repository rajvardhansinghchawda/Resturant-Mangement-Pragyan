"""Sign-in, sign-out and passwords (PRD AUTH-01...10, AUTH-12; build plan §5).

Where you can log in:
- a tenant host (``desirasoi.localhost``): users with an ACTIVE membership there;
- the admin host (``admin.localhost``): platform superadmins only;
- any other public host (``localhost``, ``www``): nobody (404).

Every answer to a failed login is the same ``invalid_credentials`` error, whether the
email is unknown, the password is wrong or the user isn't a member here, so the login
form can't be used to find out who has an account.
"""

from __future__ import annotations

import time

from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection, transaction
from django.http import HttpRequest
from django_tenants.utils import get_public_schema_name
from rest_framework.exceptions import Throttled

from apps.shared.identity import throttling
from apps.shared.identity.models import TenantMembership, User, normalize_email
from apps.shared.identity.session_store import AUTH_AT_KEY, SEEN_AT_KEY, TENANT_SESSION_KEY
from apps.shared.identity.sessions import revoke_sessions
from common.errors import ApiError, ErrorCode
from common.request_meta import client_ip, is_admin_host

INVALID_CREDENTIALS_MESSAGE = "Email or password is wrong."


def on_public_schema() -> bool:
    return bool(connection.schema_name == get_public_schema_name())  # type: ignore[attr-defined]


def _audit(action: str, request: HttpRequest, **kwargs: object) -> None:
    """Login events go to the tenant's audit log, or the platform log on the admin host."""
    if on_public_schema():
        from apps.shared.platform_audit.services import record_platform_event

        record_platform_event(
            action,
            request=request,
            actor_user_id=kwargs.get("actor_user_id"),  # type: ignore[arg-type]
            data=kwargs.get("data"),  # type: ignore[arg-type]
        )
    else:
        from apps.tenant.audit.services import record_event

        record_event(action, request=request, **kwargs)  # type: ignore[arg-type]


def may_sign_in_here(user: User, request: HttpRequest) -> bool:
    """AUTH-01 / AUTH-04: who may hold a session on this host."""
    if on_public_schema():
        return is_admin_host(request) and user.is_platform_superadmin and user.is_active
    return TenantMembership.objects.filter(
        user=user,
        tenant=request.tenant,  # type: ignore[attr-defined]
        status=TenantMembership.Status.ACTIVE,
    ).exists()


def _require_login_host(request: HttpRequest) -> None:
    if on_public_schema() and not is_admin_host(request):
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")


def login_user(request: HttpRequest, email: str, password: str) -> User:
    from apps.tenant.audit import actions

    _require_login_host(request)
    email = normalize_email(email)  # T12
    ip = client_ip(request)

    wait = throttling.seconds_locked(ip, email)
    if wait:
        raise Throttled(wait=wait)

    user = authenticate(request, username=email, password=password)
    if user is None or not isinstance(user, User) or not may_sign_in_here(user, request):
        locked = throttling.record_failure(ip, email)
        known = User.objects.filter(email=email).values_list("id", flat=True).first()
        _audit(actions.LOGIN_FAILED, request, actor_user_id=known, data={"email": email})
        if locked:
            _audit(actions.LOGIN_LOCKED, request, actor_user_id=known, data={"email": email})
        raise ApiError(ErrorCode.INVALID_CREDENTIALS, INVALID_CREDENTIALS_MESSAGE)

    throttling.clear_account(email)
    login(request, user)  # new session key (no session fixation)
    now = int(time.time())
    session = request.session
    session[TENANT_SESSION_KEY] = connection.schema_name  # type: ignore[attr-defined]  # AUTH-06
    session[AUTH_AT_KEY] = now
    session[SEEN_AT_KEY] = now
    _audit(actions.LOGIN, request, actor_user_id=user.pk)
    return user


def logout_user(request: HttpRequest) -> None:
    from apps.tenant.audit import actions

    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        _audit(actions.LOGOUT, request, actor_user_id=user.pk)
    logout(request)  # deletes the session row (AUTH-08)


def _reset_user(uid: str, token: str, request: HttpRequest) -> User | None:
    try:
        user = User.objects.get(public_id=uid, is_active=True)
    except (User.DoesNotExist, ValueError, DjangoValidationError):
        return None
    if not default_token_generator.check_token(user, token):
        return None  # wrong, already used (password changed since) or older than 30 min
    if not may_sign_in_here(user, request):
        return None
    return user


def request_password_reset(request: HttpRequest, email: str) -> None:
    """AUTH-03. Always succeeds from the caller's point of view (no enumeration). Sends
    the email only to an active user allowed to sign in on this host."""
    from apps.shared.identity.tasks import send_password_email
    from apps.tenant.audit import actions

    _require_login_host(request)
    user = User.objects.filter(email=normalize_email(email), is_active=True).first()
    if user is None or not may_sign_in_here(user, request):
        return
    base_url = request.build_absolute_uri("/").rstrip("/")
    _audit(actions.PASSWORD_RESET_REQUESTED, request, actor_user_id=user.pk)
    user_id = user.pk
    transaction.on_commit(lambda: send_password_email.delay(user_id, base_url, "reset"))


def _validate_new_password(user: User, new_password: str) -> None:
    try:
        validate_password(new_password, user)
    except DjangoValidationError as exc:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "Some fields are invalid.",
            details={"field_errors": {"new_password": list(exc.messages)}},
        ) from exc


@transaction.atomic
def confirm_password_reset(request: HttpRequest, uid: str, token: str, new_password: str) -> None:
    """Set a new password from an emailed link. Single use: the token is derived from the
    password hash, so it stops working the moment the password changes (T10). Ends every
    session of the user, on every tenant."""
    from apps.tenant.audit import actions

    _require_login_host(request)
    user = _reset_user(uid, token, request)
    if user is None:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "This link is invalid or has expired. Ask for a new one.",
            details={"field_errors": {"token": ["Invalid or expired link."]}},
        )
    _validate_new_password(user, new_password)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    revoke_sessions(user.pk)
    _audit(actions.PASSWORD_RESET, request, actor_user_id=user.pk)


@transaction.atomic
def change_password(request: HttpRequest, current_password: str, new_password: str) -> None:
    """Change your own password. Keeps this session; ends all others, on every tenant."""
    from apps.tenant.audit import actions

    user = request.user
    if not isinstance(user, User):
        raise ApiError(ErrorCode.NOT_AUTHENTICATED, "Please log in.")
    if not user.check_password(current_password):
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "Some fields are invalid.",
            details={"field_errors": {"current_password": ["This password is wrong."]}},
        )
    _validate_new_password(user, new_password)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    update_session_auth_hash(request, user)  # new key for this session, still logged in
    revoke_sessions(user.pk, keep_session_key=request.session.session_key)
    _audit(actions.PASSWORD_CHANGED, request, actor_user_id=user.pk)
