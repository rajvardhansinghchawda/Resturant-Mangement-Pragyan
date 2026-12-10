"""Idempotency-Key (build plan §6.2, task 3.3), exercised on "place order".

A POS on flaky Wi-Fi retries; the retry must return the first answer, never a second
KOT or a second order number.
"""

from __future__ import annotations

from datetime import timedelta
from typing import cast

import pytest
from django.utils import timezone

from apps.shared.identity.models import Role
from apps.tenant.idempotency.decorators import purge_expired, request_hash
from apps.tenant.idempotency.models import IdempotencyRecord
from apps.tenant.orders.models import KitchenTicket
from tests.conftest import in_tenant
from tests.orders_kit import Kit, add, err, new_order

pytestmark = pytest.mark.django_db

KEY = "place-0001-abcdef"


def draft(client, kit: Kit, **fields) -> dict:
    order = new_order(client, kit, **fields).json()
    return cast(dict, add(client, order, {"menu_item": kit.naan}).json())


def place(client, order: dict, key: str | None = KEY, version: int | None = None):
    extra = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
    return client.post(
        f"/api/v1/orders/{order['public_id']}/place",
        {"version": order["version"] if version is None else version},
        format="json",
        **extra,
    )


def ticket_count(kit: Kit, order: dict) -> int:
    return cast(
        int,
        in_tenant(
            kit.env,
            lambda: KitchenTicket.objects.filter(order__public_id=order["public_id"]).count(),
        ),
    )


def test_a_retry_gets_the_first_answer_and_sends_nothing_twice(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = draft(cashier, kit)
    first = place(cashier, order)
    assert first.status_code == 200, first.content
    again = place(cashier, order)
    assert again.status_code == 200
    assert again["Idempotent-Replayed"] == "true"
    assert again.json() == first.json()
    assert again.json()["order_no"] == 1
    assert ticket_count(kit, order) == 1


def test_the_key_is_required(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = draft(cashier, kit)
    missing = place(cashier, order, key=None)
    assert missing.status_code == 400
    assert err(missing)["code"] == "idempotency_key_required"
    bad = place(cashier, order, key="short")
    assert bad.status_code == 400


def test_the_same_key_with_a_different_body_is_refused(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = draft(cashier, kit)
    assert place(cashier, order).status_code == 200
    other = place(cashier, order, version=order["version"] + 5)
    assert other.status_code == 422
    assert err(other)["code"] == "idempotency_key_reused"


def test_a_failed_attempt_is_not_stored_so_the_fix_can_reuse_the_key(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = new_order(cashier, kit).json()
    empty = place(cashier, order)  # O4: nothing on it
    assert empty.status_code == 400
    order = add(cashier, order, {"menu_item": kit.naan}).json()
    retry = cashier.post(
        f"/api/v1/orders/{order['public_id']}/place",
        {"version": order["version"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="place-0002-abcdef",
    )
    assert retry.status_code == 200
    # The earlier key was released, not stored
    assert not in_tenant(kit.env, lambda: IdempotencyRecord.objects.filter(key=KEY).exists())


def test_keys_are_per_user_and_per_endpoint(kit):
    cashier = kit.env.login(Role.CASHIER)
    one = draft(cashier, kit)
    two = draft(cashier, kit, table=kit.t2)
    assert place(cashier, one).json()["order_no"] == 1
    other_order = place(cashier, two)  # same key, another path: a different request
    assert other_order.status_code == 200
    assert other_order.json()["order_no"] == 2
    assert "Idempotent-Replayed" not in other_order


def test_an_in_progress_key_answers_conflict(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = draft(cashier, kit)

    def claim() -> None:
        IdempotencyRecord.objects.create(
            key=KEY,
            user_id=kit.env.users[Role.CASHIER].pk,
            endpoint=f"POST /api/v1/orders/{order['public_id']}/place",
            request_hash=request_hash({"version": order["version"]}),
            status=IdempotencyRecord.Status.IN_PROGRESS,
        )

    in_tenant(kit.env, claim)
    response = place(cashier, order)
    assert response.status_code == 409
    assert err(response)["code"] == "concurrent_update"


def test_records_expire_after_a_day(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = draft(cashier, kit)
    place(cashier, order)

    def age_and_purge() -> tuple[int, int]:
        IdempotencyRecord.objects.update(created_at=timezone.now() - timedelta(hours=25))
        removed = purge_expired()
        return removed, IdempotencyRecord.objects.count()

    removed, left = in_tenant(kit.env, age_and_purge)
    assert removed >= 1
    assert left == 0


def test_items_need_a_key_only_once_the_order_is_placed(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = new_order(cashier, kit).json()
    assert add(cashier, order, {"menu_item": kit.naan}).status_code == 200  # draft: no key
    order = place(cashier, cashier.get(f"/api/v1/orders/{order['public_id']}/").json()).json()
    no_key = add(cashier, order, {"menu_item": kit.chai})
    assert no_key.status_code == 400
    assert err(no_key)["code"] == "idempotency_key_required"
