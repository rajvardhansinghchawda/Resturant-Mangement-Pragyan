"""Small helpers for raising the standard 400 validation error from services."""

from __future__ import annotations

from common.errors import ApiError, ErrorCode


def field_error(field: str, message: str) -> ApiError:
    return field_errors({field: [message]})


def field_errors(errors: dict[str, list[str]]) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_ERROR, "Some fields are invalid.", details={"field_errors": errors}
    )
