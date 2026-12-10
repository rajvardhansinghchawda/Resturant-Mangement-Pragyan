"""Minimal Superadmin API (build plan §1.2 "tenant provisioning by command + minimal
API"; PRD §9.2 SA-01/02/03/04). Routed only in ``config/urls_public.py`` and answered
only on the admin host (``admin.<BASE_DOMAIN>``): on a tenant host the route doesn't
exist (404); on another public host it is 404 too (ISO-6).

    GET   /api/v1/superadmin/tenants/                 list (?search=, ?status=)
    POST  /api/v1/superadmin/tenants/                 provision (202: runs in the background)
    GET   /api/v1/superadmin/tenants/{slug}/          detail + provisioning events
    POST  /api/v1/superadmin/tenants/{slug}/retry     resume a failed provision
    POST  /api/v1/superadmin/tenants/{slug}/suspend   {"reason": "..."}
    POST  /api/v1/superadmin/tenants/{slug}/activate  {"reason": "..."}  (from SUSPENDED)
"""

from __future__ import annotations

from typing import Any

from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework import generics, serializers, status
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.shared.tenancy import services
from apps.shared.tenancy.models import Client, ProvisioningEvent
from common.errors import ApiError, ErrorCode
from common.request_meta import is_admin_host


class IsPlatformSuperadmin(BasePermission):
    def has_permission(self, request: Request, view: APIView) -> bool:
        if not is_admin_host(request._request):
            raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
        user = request.user
        if not user or not user.is_authenticated:
            return False  # 401
        if not getattr(user, "is_platform_superadmin", False):
            raise ApiError(ErrorCode.PERMISSION_DENIED, "You don't have permission to do this.")
        return True


class ProvisioningEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProvisioningEvent
        fields = ["step", "status", "message", "task_id", "created_at"]


class TenantSerializer(serializers.ModelSerializer):
    primary_domain = serializers.SerializerMethodField()

    class Meta:
        model = Client
        fields = ["slug", "name", "schema_name", "status", "primary_domain", "created_at"]

    def get_primary_domain(self, obj: Client) -> str | None:
        domain = obj.get_primary_domain()
        return str(domain.domain) if domain else None


class TenantDetailSerializer(TenantSerializer):
    provisioning_events = ProvisioningEventSerializer(many=True, read_only=True)

    class Meta(TenantSerializer.Meta):
        fields = [*TenantSerializer.Meta.fields, "provisioning_events"]


class ProvisionSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    slug = serializers.CharField(max_length=30)
    owner_email = serializers.EmailField()
    owner_name = serializers.CharField(max_length=150, required=False, default="")
    outlet_name = serializers.CharField(max_length=120, required=False, default="Main outlet")


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500)


def _tenants() -> Any:
    return Client.objects.exclude(schema_name="public").prefetch_related("domains")


def _tenant(slug: str) -> Client:
    client: Client | None = _tenants().filter(slug=slug).first()
    if client is None:
        raise ApiError(ErrorCode.NOT_FOUND, "Not found.")
    return client


@extend_schema(tags=["superadmin"])
class TenantListView(generics.ListCreateAPIView):
    permission_classes = [IsPlatformSuperadmin]
    serializer_class = TenantSerializer

    def get_queryset(self) -> Any:
        qs = _tenants()
        params = self.request.query_params
        if params.get("search"):
            term = params["search"]
            qs = qs.filter(Q(name__icontains=term) | Q(slug__icontains=term))
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        return qs.order_by("name")

    @extend_schema(request=ProvisionSerializer, responses={202: TenantDetailSerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data = ProvisionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        client = services.request_provisioning(
            services.ProvisionRequest(**data.validated_data), request=request._request
        )
        return Response(TenantDetailSerializer(client).data, status=status.HTTP_202_ACCEPTED)


@extend_schema(tags=["superadmin"])
class TenantDetailView(APIView):
    permission_classes = [IsPlatformSuperadmin]

    @extend_schema(responses={200: TenantDetailSerializer})
    def get(self, request: Request, slug: str) -> Response:
        return Response(TenantDetailSerializer(_tenant(slug)).data)


class TenantRetryView(APIView):
    permission_classes = [IsPlatformSuperadmin]

    @extend_schema(request=None, responses={202: TenantDetailSerializer}, tags=["superadmin"])
    def post(self, request: Request, slug: str) -> Response:
        client = _tenant(slug)
        services.retry_provisioning(client, request=request._request)
        return Response(TenantDetailSerializer(client).data, status=status.HTTP_202_ACCEPTED)


class _LifecycleView(APIView):
    permission_classes = [IsPlatformSuperadmin]
    suspend = True

    @extend_schema(
        request=ReasonSerializer, responses={200: TenantDetailSerializer}, tags=["superadmin"]
    )
    def post(self, request: Request, slug: str) -> Response:
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        action = services.suspend_tenant if self.suspend else services.reactivate_tenant
        client = action(
            _tenant(slug), reason=data.validated_data["reason"], request=request._request
        )
        return Response(TenantDetailSerializer(client).data)


class TenantSuspendView(_LifecycleView):
    suspend = True


class TenantActivateView(_LifecycleView):
    suspend = False
