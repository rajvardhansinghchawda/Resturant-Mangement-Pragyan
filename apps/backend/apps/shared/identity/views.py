"""Auth endpoints, ``/api/v1/auth/*``, on tenant hosts and on the admin host.

Thin views: validation in serializers, everything else in ``services.py``.
"""

from __future__ import annotations

from typing import Any

from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.shared.identity import services
from apps.shared.identity.serializers import (
    CsrfSerializer,
    LoginSerializer,
    MeSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    PinSetSerializer,
    TenantContextSerializer,
)
from common.csrf import enforce_csrf
from common.errors import ApiError, ErrorCode
from common.permissions import IsTenantMember, require_access

ERRORS = {
    400: OpenApiResponse(description="Error envelope (ErrorResponse)"),
    401: OpenApiResponse(description="Error envelope (ErrorResponse)"),
    403: OpenApiResponse(description="Error envelope (ErrorResponse)"),
    429: OpenApiResponse(description="Error envelope (ErrorResponse)"),
}


def build_me(request: Request) -> dict[str, Any]:
    """The /auth/me payload for the logged-in user on this host."""
    from apps.tenant.access.context import accessible_outlets, get_access
    from apps.tenant.access.models import ManagerPin

    user = request.user
    base = {
        "user": {
            "public_id": user.public_id,  # type: ignore[union-attr]
            "email": user.email,  # type: ignore[union-attr]
            "full_name": user.full_name,  # type: ignore[union-attr]
        }
    }
    if services.on_public_schema():
        return {
            **base,
            "role": "PLATFORM_SUPERADMIN",
            "role_name": "Platform superadmin",
            "permissions": [],
            "all_outlets": False,
            "outlets": [],
            "has_pin": False,
        }
    access = get_access(request)
    if access is None:
        raise ApiError(ErrorCode.NOT_AUTHENTICATED, "Please log in.")
    return {
        **base,
        "role": access.role,
        "role_name": access.role_name,
        "permissions": sorted(access.permissions),
        "all_outlets": access.all_outlets,
        "outlets": list(accessible_outlets(access).values("public_id", "code", "name")),
        "has_pin": ManagerPin.objects.filter(user_id=access.user_id).exists(),
    }


def _require_signed_in_here(request: Request) -> None:
    """For /me and other self-service endpoints on either kind of host."""
    if not request.user or not request.user.is_authenticated:
        raise ApiError(ErrorCode.NOT_AUTHENTICATED, "Please log in.")
    if not services.may_sign_in_here(request.user, request._request):
        request.session.flush()
        raise ApiError(ErrorCode.NOT_AUTHENTICATED, "Please log in.")


@method_decorator(ensure_csrf_cookie, name="get")
class CsrfView(APIView):
    """Sets the ``csrftoken`` cookie. Call once before the login form posts."""

    permission_classes = [AllowAny]
    authentication_classes: list[type] = []

    @extend_schema(responses={200: CsrfSerializer}, tags=["auth"])
    def get(self, request: Request) -> Response:
        return Response({"csrf_token": get_token(request._request)})


class LoginView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=LoginSerializer, responses={200: MeSerializer, **ERRORS}, tags=["auth"])
    def post(self, request: Request) -> Response:
        enforce_csrf(request)
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = services.login_user(
            request._request, data.validated_data["email"], data.validated_data["password"]
        )
        request.user = user  # DRF cached the anonymous user before login; replace it
        return Response(MeSerializer(build_me(request)).data)


class LogoutView(APIView):
    """Ends this session. Safe to call when already logged out."""

    permission_classes = [AllowAny]

    @extend_schema(request=None, responses={204: None}, tags=["auth"])
    def post(self, request: Request) -> Response:
        services.logout_user(request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [AllowAny]  # checked inside: works on tenant and admin hosts

    @extend_schema(responses={200: MeSerializer, **ERRORS}, tags=["auth"])
    def get(self, request: Request) -> Response:
        _require_signed_in_here(request)
        return Response(MeSerializer(build_me(request)).data)


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    @extend_schema(
        request=PasswordResetRequestSerializer, responses={202: None, **ERRORS}, tags=["auth"]
    )
    def post(self, request: Request) -> Response:
        enforce_csrf(request)
        data = PasswordResetRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.request_password_reset(request._request, data.validated_data["email"])
        return Response(status=status.HTTP_202_ACCEPTED)  # same answer for every email


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    @extend_schema(
        request=PasswordResetConfirmSerializer, responses={204: None, **ERRORS}, tags=["auth"]
    )
    def post(self, request: Request) -> Response:
        enforce_csrf(request)
        data = PasswordResetConfirmSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.confirm_password_reset(request._request, **data.validated_data)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(request=PasswordChangeSerializer, responses={204: None, **ERRORS}, tags=["auth"])
    def post(self, request: Request) -> Response:
        _require_signed_in_here(request)
        data = PasswordChangeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.change_password(request._request, **data.validated_data)
        return Response(status=status.HTTP_204_NO_CONTENT)


class PinView(APIView):
    """Set or replace your own manager PIN. Asks for your password again."""

    permission_classes = [IsTenantMember]  # tenant hosts only (see urls.py)

    @extend_schema(request=PinSetSerializer, responses={204: None, **ERRORS}, tags=["auth"])
    def put(self, request: Request) -> Response:
        from apps.tenant.access.services import set_pin

        access = require_access(request)
        data = PinSetSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if not request.user.check_password(data.validated_data["current_password"]):
            raise ApiError(
                ErrorCode.VALIDATION_ERROR,
                "Some fields are invalid.",
                details={"field_errors": {"current_password": ["This password is wrong."]}},
            )
        set_pin(request._request, access.user_id, data.validated_data["pin"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class TenantContextView(APIView):
    """Name and branding of the restaurant this host belongs to. Public: the login page
    shows it before anyone signs in. Branding comes from the RestaurantProfile; the
    subtitle is "<outlet> · <city>" when there is one outlet, else the city."""

    permission_classes = [AllowAny]
    authentication_classes: list[type] = []

    @extend_schema(responses={200: TenantContextSerializer}, tags=["tenant"])
    def get(self, request: Request) -> Response:
        from apps.tenant.outlets.models import Outlet
        from apps.tenant.restaurant.services import get_profile

        tenant = request.tenant  # type: ignore[attr-defined]
        profile = get_profile()
        name = profile.brand_name or str(tenant.name)
        outlets = list(Outlet.objects.filter(is_active=True).values_list("name", flat=True)[:2])
        parts = [outlets[0]] if len(outlets) == 1 else []
        subtitle = " · ".join([*parts, profile.city] if profile.city else parts)
        return Response(
            TenantContextSerializer(
                {
                    "tenant": {"name": str(tenant.name), "slug": tenant.slug},
                    "branding": {
                        "name": name,
                        "initial": (name[:1] or "R").upper(),
                        "subtitle": subtitle,
                        "accent_color": profile.brand_color or None,
                        "time_zone": profile.timezone,
                    },
                }
            ).data
        )
