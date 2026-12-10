"""DRF permission classes: the enforcement layers of PRD §8.4 / build plan §3.

    1. Tenant  - TenantMainMiddleware picked the schema from the host; IsTenantMember
                 requires an ACTIVE membership in that tenant.
    2. Role    - HasPermission checks the view's required permission code.
    3. Outlet  - filter_by_outlets() for lists, check_outlet() for writes.
    4. Object  - OutletObjectPermission on get_object().

Typical view::

    class OrderList(generics.ListAPIView):
        permission_classes = [IsTenantMember, HasPermission]
        required_permission = "orders.view"          # or {"get": "...", "post": "..."}

        def get_queryset(self):
            return filter_by_outlets(Order.objects.all(), self.request)

Hiding a button in the frontend is never security; these checks run on every request.
"""

from __future__ import annotations

from typing import Any

from django.db.models import QuerySet
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from common.errors import ApiError, ErrorCode


def _access(request: Request) -> Any:
    from apps.tenant.access.context import get_access

    return get_access(request)


def require_access(request: Request) -> Any:
    """The AccessContext for this request; 401 if the user isn't an active member."""
    access = _access(request)
    if access is None:
        raise ApiError(ErrorCode.NOT_AUTHENTICATED, "Please log in.")
    return access


class IsTenantMember(BasePermission):
    """Logged in AND an ACTIVE member of the tenant this host belongs to.

    Anonymous -> 401 not_authenticated. Logged in without an active membership (it was
    deactivated, or this is a tenant the user never joined) -> the session is ended and
    401 as well: the user must log in again, and login will refuse them (edge case T2).
    """

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not request.user or not request.user.is_authenticated:
            return False  # DRF turns this into NotAuthenticated -> 401
        if _access(request) is None:
            request.session.flush()
            raise ApiError(ErrorCode.NOT_AUTHENTICATED, "Please log in.")
        return True


def required_permission_for(view: APIView, request: Request) -> str | tuple[str, ...] | None:
    """The code a view requires: ``required_permission`` as a string, or a dict keyed by
    viewset action (``list``, ``create``...) or lowercase HTTP method (``get``...).
    A tuple means "any one of these codes" (e.g. a KOT can be printed by whoever sent it
    or by the kitchen); a refusal names the first code."""
    required = getattr(view, "required_permission", None)
    if isinstance(required, dict):
        action = getattr(view, "action", None)
        method = (request.method or "").lower()
        code = required.get(action) if action else None
        return code or required.get(method)
    return required


class HasPermission(BasePermission):
    """The member's role holds the view's required permission code. Use after
    IsTenantMember. A view without ``required_permission`` is open to any member."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        code = required_permission_for(view, request)
        if code is None:
            return True
        require_permission(request, code)
        return True


def require_permission(request: Request, code: str | tuple[str, ...]) -> None:
    """403 permission_denied unless the member holds ``code`` (or one of a tuple). For
    views whose code depends on the request body (e.g. the order transition target)."""
    access = require_access(request)
    codes = (code,) if isinstance(code, str) else code
    if not any(access.has(c) for c in codes):
        raise ApiError(
            ErrorCode.PERMISSION_DENIED,
            "You don't have permission to do this.",
            details={"permission": codes[0]},
        )


def outlet_id_of(obj: Any) -> int | None:
    """The outlet an object belongs to: ``obj.outlet_id``, or the outlet itself."""
    from apps.tenant.outlets.models import Outlet

    if isinstance(obj, Outlet):
        return int(obj.pk)
    outlet_id = getattr(obj, "outlet_id", None)
    return int(outlet_id) if outlet_id is not None else None


def check_outlet(request: Request, outlet_id: int | None) -> None:
    """Raise 403 outlet_forbidden unless the user works in this outlet. For writes, and
    for reading one object of the same tenant (other tenants' objects are already 404)."""
    if not require_access(request).can_access_outlet(outlet_id):
        raise ApiError(ErrorCode.OUTLET_FORBIDDEN, "You don't have access to this outlet.")


class OutletObjectPermission(BasePermission):
    """Object-level outlet check, run by ``get_object()``."""

    def has_object_permission(self, request: Request, view: APIView, obj: Any) -> bool:
        check_outlet(request, outlet_id_of(obj))
        return True


def filter_by_outlets(qs: QuerySet, request: Request, field: str = "outlet") -> QuerySet:
    """Keep only rows in outlets the user works in (Owner/Admin: all rows).
    Rows with no outlet are kept only for Owner/Admin."""
    access = require_access(request)
    if access.all_outlets:
        return qs
    return qs.filter(**{f"{field}_id__in": access.outlet_ids})
