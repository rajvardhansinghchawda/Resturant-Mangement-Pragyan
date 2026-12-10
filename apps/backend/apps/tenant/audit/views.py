"""``GET /api/v1/audit/events/``: the audit log, newest first, cursor-paginated.

Requires ``audit.view``. Owner and Admin see everything; a Manager sees only events tied
to their outlets. Filters: ``?action=``, ``?target_type=&target_id=``. There is no
endpoint to change or delete an event.
"""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.shared.identity.selectors import users_by_id
from apps.tenant.audit.models import TenantAuditEvent
from common.pagination import LedgerCursorPagination
from common.permissions import HasPermission, IsTenantMember, filter_by_outlets


class AuditUserSerializer(serializers.Serializer):
    public_id = serializers.UUIDField()
    email = serializers.EmailField()
    full_name = serializers.CharField()


class AuditOutletSerializer(serializers.Serializer):
    public_id = serializers.UUIDField()
    name = serializers.CharField()


class AuditEventSerializer(serializers.Serializer):
    public_id = serializers.UUIDField()
    created_at = serializers.DateTimeField()
    action = serializers.CharField()
    actor = AuditUserSerializer(allow_null=True)
    actor_role = serializers.CharField()
    approver = AuditUserSerializer(allow_null=True)
    outlet = AuditOutletSerializer(allow_null=True)
    target_type = serializers.CharField()
    target_id = serializers.CharField()
    data = serializers.DictField()  # type: ignore[assignment]  # field, not Serializer.data
    ip = serializers.IPAddressField(allow_null=True)
    request_id = serializers.CharField()


def _row(event: TenantAuditEvent, users: dict[int, dict[str, Any]]) -> dict[str, Any]:
    return {
        "public_id": event.public_id,
        "created_at": event.created_at,
        "action": event.action,
        "actor": users.get(event.actor_user_id) if event.actor_user_id else None,
        "actor_role": event.actor_role,
        "approver": users.get(event.approver_user_id) if event.approver_user_id else None,
        "outlet": (
            {"public_id": event.outlet.public_id, "name": event.outlet.name}
            if event.outlet
            else None
        ),
        "target_type": event.target_type,
        "target_id": event.target_id,
        "data": event.data,
        "ip": event.ip,
        "request_id": event.request_id,
    }


@extend_schema(
    tags=["audit"],
    parameters=[
        OpenApiParameter("action", str, description="Exact action code, e.g. auth.login"),
        OpenApiParameter("target_type", str),
        OpenApiParameter("target_id", str),
    ],
)
class AuditEventListView(generics.ListAPIView):
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = "audit.view"
    serializer_class = AuditEventSerializer
    pagination_class = LedgerCursorPagination

    def get_queryset(self) -> Any:
        if getattr(self, "swagger_fake_view", False):  # OpenAPI generation: no real request
            return TenantAuditEvent.objects.none()
        qs = TenantAuditEvent.objects.select_related("outlet")
        params = self.request.query_params
        for field in ("action", "target_type", "target_id"):
            if params.get(field):
                qs = qs.filter(**{field: params[field]})
        return filter_by_outlets(qs, self.request)

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        page = self.paginate_queryset(self.get_queryset()) or []  # pagination is always on
        users = users_by_id([e.actor_user_id for e in page] + [e.approver_user_id for e in page])
        rows = [_row(e, users) for e in page]
        return self.get_paginated_response(AuditEventSerializer(rows, many=True).data)
