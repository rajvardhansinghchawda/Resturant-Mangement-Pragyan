"""Sprint 6.4: database queries per request (build plan §14: POS writes use at most 25).

The count includes everything the request does: session, membership, permission checks,
idempotency and the stock posting.
"""

from __future__ import annotations

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.shared.identity.models import Role
from tests.orders_kit import act, add, new_order, placed, ticket_to, tickets
from tests.test_billing import issue
from tests.test_payments import bill, cash, open_drawer, pay

BUDGET = 25
# Two requests don't meet the plan's 25 (ADR 0019): about 12 of their queries are the
# session, permissions, idempotency record and the full object sent back, and issuing
# works the bill out twice (for the discount check, then again under the lock). Their
# ceilings stop them getting worse.
ABOVE_BUDGET = {"place": 40, "issue bill": 43}


def counted(fn):
    with CaptureQueriesContext(connection) as ctx:
        response = fn()
    assert response.status_code < 300, response.content
    # Savepoints are transaction bookkeeping, not queries against the data.
    queries = [
        q["sql"]
        for q in ctx.captured_queries
        if not q["sql"].startswith(
            ("SAVEPOINT", "RELEASE SAVEPOINT", "ROLLBACK", "SET search_path")
        )
    ]
    return len(queries)


@pytest.fixture
def pos(kit):
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)
    return owner


def measure(pos, kit) -> dict[str, int]:
    found = {}
    order = new_order(pos, kit).json()
    lines = ({"menu_item": kit.paneer}, {"menu_item": kit.naan}, {"menu_item": kit.chai})
    found["add items"] = counted(lambda: add(pos, order, *lines))
    order = pos.get(f"/api/v1/orders/{order['public_id']}/").json()
    found["place"] = counted(lambda: act(pos, order, "place", {"version": order["version"]}))
    found["issue bill"] = counted(lambda: issue(pos, order))
    _, invoice = bill(pos, kit, table=kit.t2)
    found["payment"] = counted(lambda: pay(pos, invoice, cash(invoice["grand_total"])))
    other = placed(pos, kit, order_type="TAKEAWAY", table=None)
    ticket = tickets(pos, other)[0]
    found["ticket status"] = counted(lambda: ticket_to(pos, ticket, "PREPARING"))
    return found


def test_pos_writes_stay_within_the_query_budget(pos, kit):
    found = measure(pos, kit)
    print("queries per request:", found)
    over = {name: n for name, n in found.items() if n > ABOVE_BUDGET.get(name, BUDGET)}
    assert over == {}, f"over the ceiling: {over}"


def test_report_queries_do_not_grow_with_the_number_of_bills(pos, kit):
    """No N+1: the dashboard and daily sales cost the same for 1 bill and for 4."""

    def cost():
        from django.core.cache import cache

        cache.clear()
        client = kit.env.login(Role.OWNER)
        return [
            counted(lambda p=path: client.get(p, {"outlet": kit.outlet}))
            for path in (
                "/api/v1/dashboard",
                "/api/v1/reports/daily-sales",
                "/api/v1/reports/items",
                "/api/v1/reports/payments",
                "/api/v1/reports/stock-movements",
                "/api/v1/day-end",
            )
        ]

    bill(pos, kit, order_type="TAKEAWAY", table=None)
    one = cost()
    for _ in range(3):
        _, invoice = bill(pos, kit, order_type="TAKEAWAY", table=None)
        pay(pos, invoice, cash(invoice["grand_total"]))
    four = cost()
    assert all(b <= a + 2 for a, b in zip(one, four, strict=True)), (one, four)


@pytest.mark.parametrize("dishes", [1, 8])
def test_adding_and_placing_cost_the_same_for_any_number_of_dishes(pos, kit, dishes):
    """No N+1 over cart lines: the ceilings hold for 1 dish and for 8."""
    order = new_order(pos, kit).json()
    menu = [kit.paneer, kit.naan]  # one station
    lines = tuple({"menu_item": menu[i % 2]} for i in range(dishes))
    assert counted(lambda: add(pos, order, *lines)) <= BUDGET
    order = pos.get(f"/api/v1/orders/{order['public_id']}/").json()
    assert (
        counted(lambda: act(pos, order, "place", {"version": order["version"]}))
        <= ABOVE_BUDGET["place"]
    )
