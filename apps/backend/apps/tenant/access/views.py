"""Members (staff accounts) and approvers.

    GET    /api/v1/members/                    users.manage   list (paginated)
    POST   /api/v1/members/                    users.manage   add someone
    GET    /api/v1/members/{id}/               users.manage
    PATCH  /api/v1/members/{id}/               users.manage   change role and/or outlets
    POST   /api/v1/members/{id}/deactivate     users.manage
    POST   /api/v1/members/{id}/reactivate     users.manage
    GET    /api/v1/approvals/approvers?permission=&outlet=   any member

``{id}`` is the membership's public_id. A membership of another tenant is 404.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from apps.shared.identity.models import ALL_OUTLET_ROLES, Role, TenantMembership
from apps.tenant.access import services
from apps.tenant.access.catalog import PERMISSIONS
from apps.tenant.access.models import ManagerPin, OutletAccess, RolePermission
from apps.tenant.outlets.models import Outlet
from common.errors import ApiError, ErrorCode
from common.permissions import HasPermission, IsTenantMember, check_outlet, require_access

# --- Serializers -------------------------------------------------------------------------


class MemberUserSerializer(serializers.Serializer):
    public_id = serializers.UUIDField()
    email = serializers.EmailField()
    full_name = serializers.CharField()


class MemberOutletSerializer(serializers.Serializer):
    public_id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()


class MemberSerializer(serializers.Serializer):
    public_id = serializers.UUIDField()
    user = MemberUserSerializer()
    role = serializers.CharField()
    role_name = serializers.CharField()
    status = serializers.CharField()
    all_outlets = serializers.BooleanField()
    outlets = MemberOutletSerializer(many=True)
    joined_at = serializers.DateTimeField(allow_null=True)


class MemberCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=150)
    role = serializers.ChoiceField(choices=Role.choices)
    outlet_ids = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)


class MemberUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=Role.choices, required=False)
    outlet_ids = serializers.ListField(child=serializers.UUIDField(), required=False)


class ApproverSerializer(serializers.Serializer):
    public_id = serializers.UUIDField(help_text="Send as approval.approver_id")
    full_name = serializers.CharField()
    role = serializers.CharField()


# --- Helpers -----------------------------------------------------------------------------


def _outlet_pks(public_ids: list[UUID]) -> list[int]:
    found = dict(
        Outlet.objects.filter(public_id__in=public_ids, is_active=True).values_list(
            "public_id", "id"
        )
    )
    missing = [str(p) for p in public_ids if p not in found]
    if missing:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            "Some fields are invalid.",
            details={"field_errors": {"outlet_ids": [f"Unknown outlet: {', '.join(missing)}"]}},
        )
    return [found[p] for p in public_ids]


def _outlets_by_user(user_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    result: dict[int, list[dict[str, Any]]] = defaultdict(list)
    rows = (
        OutletAccess.objects.filter(user_id__in=user_ids, outlet__is_active=True)
        .order_by("outlet__name")
        .values("user_id", "outlet__public_id", "outlet__code", "outlet__name")
    )
    for row in rows:
        result[row["user_id"]].append(
            {
                "public_id": row["outlet__public_id"],
                "code": row["outlet__code"],
                "name": row["outlet__name"],
            }
        )
    return result


def _member_rows(memberships: list[TenantMembership]) -> list[dict[str, Any]]:
    outlets = _outlets_by_user([m.user_id for m in memberships])
    return [
        {
            "public_id": m.public_id,
            "user": {
                "public_id": m.user.public_id,
                "email": m.user.email,
                "full_name": m.user.full_name,
            },
            "role": m.role,
            "role_name": Role(m.role).label if m.role in Role.values else m.role,
            "status": m.status,
            "all_outlets": m.role in ALL_OUTLET_ROLES,
            "outlets": [] if m.role in ALL_OUTLET_ROLES else outlets.get(m.user_id, []),
            "joined_at": m.joined_at,
        }
        for m in memberships
    ]


def _memberships(request: Request) -> Any:
    return (
        TenantMembership.objects.filter(tenant=request.tenant)  # type: ignore[attr-defined]
        .exclude(status=TenantMembership.Status.REMOVED)
        .select_related("user")
        .order_by("user__full_name", "id")
    )


# --- Views -------------------------------------------------------------------------------


@extend_schema(tags=["members"])
class MemberListView(generics.ListCreateAPIView):
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "users.manage"
    serializer_class = MemberSerializer

    def get_queryset(self) -> Any:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return TenantMembership.objects.none()
        return _memberships(self.request)

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        page = self.paginate_queryset(self.get_queryset()) or []  # pagination is always on
        return self.get_paginated_response(MemberSerializer(_member_rows(page), many=True).data)

    @extend_schema(request=MemberCreateSerializer, responses={201: MemberSerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = MemberCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        membership, _ = services.add_member(
            request._request,
            require_access(request),
            email=v["email"],
            full_name=v["full_name"],
            role=v["role"],
            outlet_ids=_outlet_pks(v["outlet_ids"]),
        )
        membership = _memberships(request).get(pk=membership.pk)
        return Response(
            MemberSerializer(_member_rows([membership])[0]).data, status=status.HTTP_201_CREATED
        )


class _MemberObjectView(generics.GenericAPIView):
    """Base for views that act on one membership, found by its public_id."""

    def get_membership(self) -> TenantMembership:
        membership: TenantMembership | None = (
            _memberships(self.request).filter(public_id=self.kwargs["public_id"]).first()
        )
        if membership is None:
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
        return membership


@extend_schema(tags=["members"])
class MemberDetailView(_MemberObjectView):
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "users.manage"
    serializer_class = MemberSerializer

    def get(self, request: Request, public_id: UUID) -> Response:
        return Response(MemberSerializer(_member_rows([self.get_membership()])[0]).data)

    @extend_schema(request=MemberUpdateSerializer, responses={200: MemberSerializer})
    def patch(self, request: Request, public_id: UUID) -> Response:
        data = MemberUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        services.update_member(
            request._request,
            require_access(request),
            self.get_membership(),
            role=v.get("role"),
            outlet_ids=_outlet_pks(v["outlet_ids"]) if "outlet_ids" in v else None,
        )
        return Response(MemberSerializer(_member_rows([self.get_membership()])[0]).data)


class _MemberStatusView(_MemberObjectView):
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "users.manage"
    serializer_class = MemberSerializer
    activate = True

    @extend_schema(request=None, responses={200: MemberSerializer}, tags=["members"])
    def post(self, request: Request, public_id: UUID) -> Response:
        services.set_member_active(
            request._request, require_access(request), self.get_membership(), active=self.activate
        )
        return Response(MemberSerializer(_member_rows([self.get_membership()])[0]).data)


class MemberDeactivateView(_MemberStatusView):
    """Deactivate: the person is logged out on this tenant at once and can't log in."""

    activate = False


class MemberReactivateView(_MemberStatusView):
    activate = True


@extend_schema(
    tags=["approvals"],
    parameters=[
        OpenApiParameter("permission", str, required=True, description="e.g. billing.void"),
        OpenApiParameter("outlet", UUID, required=True, description="Outlet public_id"),
    ],
)
class ApproverListView(generics.ListAPIView):
    """People who can approve ``permission`` in ``outlet`` with their PIN (the list the
    POS shows when an action needs a manager)."""

    permission_classes = [IsTenantMember]
    serializer_class = ApproverSerializer

    def get_queryset(self) -> Any:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return TenantMembership.objects.none()
        code = self.request.query_params.get("permission", "")
        if code not in PERMISSIONS or code.endswith(".request"):
            raise ApiError(
                ErrorCode.VALIDATION_ERROR,
                "Some fields are invalid.",
                details={"field_errors": {"permission": ["Unknown permission."]}},
            )
        try:
            outlet = Outlet.objects.get(
                public_id=self.request.query_params.get("outlet", ""), is_active=True
            )
        except (Outlet.DoesNotExist, ValueError, DjangoValidationError) as exc:
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.") from exc
        check_outlet(self.request, outlet.pk)

        roles = set(RolePermission.objects.filter(code=code).values_list("role__code", flat=True))
        with_pin = set(ManagerPin.objects.values_list("user_id", flat=True))
        in_outlet = set(
            OutletAccess.objects.filter(outlet=outlet).values_list("user_id", flat=True)
        )
        members = (
            TenantMembership.objects.filter(
                tenant=self.request.tenant,  # type: ignore[attr-defined]
                status=TenantMembership.Status.ACTIVE,
                role__in=roles,
                user__is_active=True,
                user_id__in=with_pin,
            )
            .select_related("user")
            .order_by("user__full_name")
        )
        return [
            {"public_id": m.user.public_id, "full_name": m.user.full_name, "role": m.role}
            for m in members
            if m.role in ALL_OUTLET_ROLES or m.user_id in in_outlet
        ]
