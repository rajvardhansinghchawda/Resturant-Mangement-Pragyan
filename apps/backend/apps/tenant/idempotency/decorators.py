"""``@idempotent``: make a DRF view method safe to retry (build plan §6.2).

    class PlaceOrderView(APIView):
        @idempotent()
        def post(self, request, public_id): ...

The client sends ``Idempotency-Key: <uuid>``, created when the person STARTS the action
and reused for every retry of it (``lib/idempotency.ts``).

| Situation                                        | Answer                                  |
| ------------------------------------------------ | --------------------------------------- |
| No key on an endpoint that needs one             | 400 idempotency_key_required            |
| New key                                          | the action runs; a 2xx answer is stored |
| Same key, same body, within 24 h                 | the stored answer, same status code,    |
|                                                  | header ``Idempotent-Replayed: true``    |
| Same key, different body                         | 422 idempotency_key_reused              |
| Same key while the first request is still running| 409 concurrent_update                   |

Only successful (2xx) answers are kept. If the action fails (an unavailable item, a
wrong PIN...), the claim is released, so the person can fix the problem and retry with
the same key. Keys are per user and per endpoint (method + path), so the same key on
another order or by another user is a different request.

The claim is committed in its own short transaction BEFORE the action runs. A second
request with the key then sees IN_PROGRESS at once instead of waiting on a lock.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from datetime import timedelta
from functools import wraps
from typing import Any

from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.request import Request
from rest_framework.response import Response

from apps.tenant.idempotency.models import IdempotencyRecord
from common.errors import ApiError, ErrorCode
from common.permissions import require_access

HEADER = "Idempotency-Key"
TTL = timedelta(hours=24)
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

Required = bool | Callable[..., bool]


def request_hash(data: Any) -> str:
    try:
        body = json.dumps(data, sort_keys=True, cls=DjangoJSONEncoder, default=str)
    except TypeError:  # pragma: no cover - multipart bodies aren't used here
        body = repr(data)
    return hashlib.sha256(body.encode()).hexdigest()


def idempotent(required: Required = True) -> Callable[..., Any]:
    """``required`` may be a callable ``(request, *args, **kwargs) -> bool`` when only some
    calls need a key (adding items needs one only after the order was placed)."""

    def decorator(method: Callable[..., Response]) -> Callable[..., Response]:
        @wraps(method)
        def wrapper(view: Any, request: Request, *args: Any, **kwargs: Any) -> Response:
            key = request.headers.get(HEADER, "").strip()
            if not key:
                need = required(request, *args, **kwargs) if callable(required) else required
                if need:
                    raise ApiError(
                        ErrorCode.IDEMPOTENCY_KEY_REQUIRED,
                        "This action needs an Idempotency-Key header.",
                    )
                return method(view, request, *args, **kwargs)
            if not KEY_PATTERN.match(key):
                raise ApiError(
                    ErrorCode.VALIDATION_ERROR,
                    "The Idempotency-Key must be 8-64 letters, digits, '-' or '_'.",
                )
            user_id = require_access(request).user_id
            endpoint = f"{request.method} {request.path}"[:255]
            digest = request_hash(request.data)
            replay = _claim(key, user_id, endpoint, digest)
            if replay is not None:
                return replay
            try:
                response = method(view, request, *args, **kwargs)
            except BaseException:
                _release(key, user_id, endpoint)
                raise
            if 200 <= response.status_code < 300:
                IdempotencyRecord.objects.filter(
                    key=key, user_id=user_id, endpoint=endpoint
                ).update(
                    status=IdempotencyRecord.Status.DONE,
                    response_status=response.status_code,
                    response_body=json.loads(json.dumps(response.data, cls=DjangoJSONEncoder)),
                )
            else:
                _release(key, user_id, endpoint)
            return response

        return wrapper

    return decorator


def _claim(key: str, user_id: int, endpoint: str, digest: str) -> Response | None:
    """Claim the key, or return what an earlier request with it should answer."""
    now = timezone.now()
    for _ in range(2):  # a second pass after clearing an expired row
        try:
            with transaction.atomic():
                IdempotencyRecord.objects.create(
                    key=key, user_id=user_id, endpoint=endpoint, request_hash=digest
                )
            return None
        except IntegrityError:
            record = IdempotencyRecord.objects.filter(
                key=key, user_id=user_id, endpoint=endpoint
            ).first()
            if record is None:
                continue  # released between our insert and our read
            if record.created_at < now - TTL:
                record.delete()
                continue
            if record.request_hash != digest:
                raise ApiError(
                    ErrorCode.IDEMPOTENCY_KEY_REUSED,
                    "This Idempotency-Key was already used for a different request.",
                ) from None
            if record.status == IdempotencyRecord.Status.IN_PROGRESS:
                raise ApiError(
                    ErrorCode.CONCURRENT_UPDATE,
                    "This request is still being processed. Try again in a moment.",
                ) from None
            return Response(
                record.response_body,
                status=record.response_status or 200,
                headers={"Idempotent-Replayed": "true"},
            )
    raise ApiError(ErrorCode.CONCURRENT_UPDATE, "Try again in a moment.")


def _release(key: str, user_id: int, endpoint: str) -> None:
    IdempotencyRecord.objects.filter(
        key=key,
        user_id=user_id,
        endpoint=endpoint,
        status=IdempotencyRecord.Status.IN_PROGRESS,
    ).delete()


def purge_expired() -> int:
    deleted, _ = IdempotencyRecord.objects.filter(created_at__lt=timezone.now() - TTL).delete()
    return deleted
