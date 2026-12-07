"""The single error shape (build plan §6.6) for DRF, Django and business errors."""

import pytest
from django.http import Http404
from rest_framework import exceptions as drf_exc
from rest_framework import serializers

from common.errors import ApiError, ErrorCode, api_exception_handler


def _body(response):
    assert set(response.data) == {"error"}
    error = response.data["error"]
    assert set(error) == {"code", "message", "details", "request_id"}
    return error


def test_api_error_uses_default_status_for_code():
    response = api_exception_handler(
        ApiError(ErrorCode.INVALID_TRANSITION, "Order cannot move from CLOSED to PREPARING."),
        {},
    )
    assert response.status_code == 409
    error = _body(response)
    assert error["code"] == "invalid_transition"
    assert error["message"] == "Order cannot move from CLOSED to PREPARING."


def test_api_error_details_pass_through():
    response = api_exception_handler(
        ApiError(ErrorCode.ITEM_UNAVAILABLE, "Some items ran out.", details={"items": ["abc"]}),
        {},
    )
    assert response.status_code == 409
    assert _body(response)["details"] == {"items": ["abc"]}


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (ErrorCode.IDEMPOTENCY_KEY_REQUIRED, 400),
        (ErrorCode.SESSION_TENANT_MISMATCH, 401),
        (ErrorCode.OUTLET_FORBIDDEN, 403),
        (ErrorCode.APPROVAL_REQUIRED, 403),
        (ErrorCode.IDEMPOTENCY_KEY_REUSED, 422),
        (ErrorCode.TENANT_SUSPENDED, 423),
    ],
)
def test_status_mapping(code, status):
    assert api_exception_handler(ApiError(code, "x"), {}).status_code == status


def test_validation_error_has_field_errors():
    class S(serializers.Serializer):
        price = serializers.DecimalField(max_digits=12, decimal_places=2)

    s = S(data={"price": "not-a-number"})
    assert not s.is_valid()
    response = api_exception_handler(drf_exc.ValidationError(s.errors), {})
    assert response.status_code == 400
    error = _body(response)
    assert error["code"] == "validation_error"
    assert "price" in error["details"]["field_errors"]
    assert isinstance(error["details"]["field_errors"]["price"], list)


def test_non_field_validation_error():
    response = api_exception_handler(drf_exc.ValidationError("Cart is empty."), {})
    assert _body(response)["details"]["field_errors"] == {"non_field_errors": ["Cart is empty."]}


def test_not_authenticated_is_401_not_403():
    response = api_exception_handler(drf_exc.NotAuthenticated(), {})
    assert response.status_code == 401
    assert _body(response)["code"] == "not_authenticated"


def test_permission_denied():
    response = api_exception_handler(drf_exc.PermissionDenied(), {})
    assert response.status_code == 403
    assert _body(response)["code"] == "permission_denied"


def test_django_404_becomes_not_found():
    response = api_exception_handler(Http404("secret detail"), {})
    assert response.status_code == 404
    error = _body(response)
    assert error["code"] == "not_found"
    assert "secret" not in error["message"]


def test_throttled_sets_retry_after():
    response = api_exception_handler(drf_exc.Throttled(wait=12.3), {})
    assert response.status_code == 429
    assert response["Retry-After"] == "13"
    assert _body(response)["code"] == "throttled"


def test_unexpected_exception_is_500_without_internals():
    response = api_exception_handler(RuntimeError("db password is hunter2"), {})
    assert response.status_code == 500
    error = _body(response)
    assert error["code"] == "server_error"
    assert "hunter2" not in error["message"]
