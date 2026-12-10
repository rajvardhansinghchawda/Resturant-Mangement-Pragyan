"""Kitchen display and KOT printing (build plan Sprint 3 tasks 3.4, 3.6, 3.7; §9.5).

The parallel "two cooks tap Ready at once" race runs for real in
tools/concurrency_check.py; here the second tap is simply sequential and must get 409.
"""

from __future__ import annotations

from typing import cast

import pytest

from apps.shared.identity.models import Role
from tests.orders_kit import (
    Kit,
    act,
    add,
    err,
    events,
    get,
    key,
    placed,
    ticket_to,
    tickets,
)

pytestmark = pytest.mark.django_db


def screen(client, kit: Kit, **params) -> list[dict]:
    response = client.get("/api/v1/kitchen/tickets/", {"outlet": kit.outlet, **params})
    assert response.status_code == 200, response.content
    return cast(list[dict], response.json()["results"])


def test_the_kitchen_screen_lists_live_tickets_oldest_first(kit):
    waiter = kit.env.login(Role.WAITER)
    first = placed(waiter, kit)
    second = placed(waiter, kit, {"menu_item": kit.naan}, table=kit.t2)
    kitchen = kit.env.login(Role.KITCHEN)
    shown = screen(kitchen, kit)
    assert [t["order_no"] for t in shown] == [first["order_no"]] * 2 + [second["order_no"]]
    kitchen_only = screen(kitchen, kit, station=kit.kitchen)
    assert {t["station_name"] for t in kitchen_only} == {"Kitchen"}
    ticket = kitchen_only[0]
    assert ticket["table_code"] == "T1"
    assert ticket["sent_by"] == "Waiter Person"
    assert ticket["lines"][0]["name"] == "Paneer Tikka"


def test_a_ticket_moves_new_preparing_ready_done(kit):
    waiter = kit.env.login(Role.WAITER)
    order = placed(waiter, kit, {"menu_item": kit.naan})
    kitchen = kit.env.login(Role.KITCHEN)
    [ticket] = screen(kitchen, kit)
    started = ticket_to(kitchen, ticket, "PREPARING")
    assert started.status_code == 200
    assert started.json()["preparing_at"]
    assert get(waiter, order)["status"] == "PREPARING"
    ready = ticket_to(kitchen, ticket, "READY").json()
    assert ready["status"] == "READY"
    assert get(waiter, order)["status"] == "READY"  # its only ticket is ready
    bumped = ticket_to(kitchen, ticket, "DONE").json()
    assert bumped["done_at"]
    assert screen(kitchen, kit) == []  # off the screen
    assert len(screen(kitchen, kit, status="all")) == 1


def test_the_second_ready_tap_gets_a_conflict(kit):
    """O6: two cooks tap Ready; one wins, the other is told it is already ready."""
    order = placed(kit.env.login(Role.CASHIER), kit, {"menu_item": kit.naan})
    cook_one = kit.env.login(Role.KITCHEN)
    cook_two = kit.env.login(Role.MANAGER)
    [ticket] = tickets(cook_one, order)
    assert ticket_to(cook_one, ticket, "READY").status_code == 200
    second = ticket_to(cook_two, ticket, "READY")
    assert second.status_code == 409
    assert err(second)["code"] == "invalid_transition"
    assert err(second)["details"]["current_status"] == "READY"
    backwards = ticket_to(cook_one, ticket, "PREPARING")
    assert backwards.status_code == 409


def test_an_order_is_ready_only_when_every_station_is(kit):
    """READY is derived from the tickets (build plan §9.4)."""
    waiter = kit.env.login(Role.WAITER)
    order = placed(waiter, kit)  # Kitchen + Bar
    kitchen = kit.env.login(Role.KITCHEN)
    kitchen_ticket, bar_ticket = sorted(tickets(kitchen, order), key=lambda t: t["kot_no"])
    ticket_to(kitchen, bar_ticket, "READY")
    assert get(waiter, order)["status"] == "PREPARING"
    ticket_to(kitchen, kitchen_ticket, "READY")
    assert get(waiter, order)["status"] == "READY"


def test_a_ticket_whose_items_were_all_cancelled_is_not_waited_for(kit):
    manager = kit.env.login(Role.MANAGER)
    order = placed(manager, kit)
    chai = next(line for line in order["items"] if line["name"] == "Masala Chai")
    manager.post(
        f"/api/v1/orders/{order['public_id']}/items/{chai['public_id']}/cancel",
        {"reason": "Out of milk"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    kitchen = kit.env.login(Role.KITCHEN)
    kitchen_ticket = next(
        t for t in tickets(kitchen, order) if t["station_name"] == "Kitchen" and t["kind"] == "NEW"
    )
    ticket_to(kitchen, kitchen_ticket, "READY")
    assert get(manager, order)["status"] == "READY"
    bar_new = next(
        t for t in tickets(kitchen, order) if t["station_name"] == "Bar" and t["kind"] == "NEW"
    )
    assert bar_new["lines"][0]["cancelled"] is True  # struck through on the screen


def test_cancel_tickets_are_acknowledged_with_done_only(kit):
    manager = kit.env.login(Role.MANAGER)
    order = placed(manager, kit, {"menu_item": kit.naan})
    act(manager, order, "cancel", {"reason": "Wrong order"})
    kitchen = kit.env.login(Role.KITCHEN)
    [slip] = [t for t in tickets(kitchen, order) if t["kind"] == "CANCEL"]
    assert ticket_to(kitchen, slip, "PREPARING").status_code == 409
    assert ticket_to(kitchen, slip, "DONE").status_code == 200


def test_a_cancelled_orders_tickets_can_only_be_cleared(kit):
    manager = kit.env.login(Role.MANAGER)
    kitchen = kit.env.login(Role.KITCHEN)
    order = placed(manager, kit, {"menu_item": kit.naan})
    [ticket] = tickets(kitchen, order)
    ticket_to(kitchen, ticket, "PREPARING")
    act(manager, order, "void", {"reason": "Walk-out", "food_made": False})
    # The void already cleared the working ticket
    assert [t["status"] for t in tickets(kitchen, order) if t["kind"] == "NEW"] == ["DONE"]


def test_waiters_see_the_screen_but_cannot_change_it(kit):
    order = placed(kit.env.login(Role.CASHIER), kit, {"menu_item": kit.naan})
    waiter = kit.env.login(Role.WAITER)
    [ticket] = screen(waiter, kit)
    denied = ticket_to(waiter, ticket, "READY")
    assert denied.status_code == 403
    assert err(denied)["details"]["permission"] == "kitchen.update_status"
    cashier = kit.env.login(Role.CASHIER)
    assert cashier.get("/api/v1/kitchen/tickets/").status_code == 403
    assert order["status"] == "PLACED"


def test_add_on_kot_adds_a_new_ticket_numbered_after_the_rest(kit):
    waiter = kit.env.login(Role.WAITER)
    order = placed(waiter, kit)
    order = add(waiter, order, {"menu_item": kit.chai, "notes": "no sugar"}, idem=key()).json()
    order = act(waiter, order, "send-kot").json()
    add_on = [t for t in tickets(waiter, order) if t["kot_no"] == 3]
    assert add_on[0]["station_name"] == "Bar"
    assert add_on[0]["lines"][0]["notes"] == "no sugar"


def print_kot(client, ticket):
    return client.post(f"/api/v1/kitchen/tickets/{ticket['public_id']}/print")


def test_printing_a_kot_counts_and_reprints_are_audited(kit):
    """§9.5: the first print is the KOT; any later one says REPRINT and is logged."""
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit, {"menu_item": kit.naan})
    [ticket] = tickets(kit.env.login(Role.KITCHEN), order)
    first = print_kot(cashier, ticket)
    assert first.status_code == 200, first.content
    assert first.json()["reprint"] is False
    assert first.json()["printed_count"] == 1
    assert first.json()["outlet_name"] == "Main outlet"
    assert not events(kit.env, "kot.reprinted")
    again = print_kot(kit.env.login(Role.KITCHEN), ticket).json()
    assert again["reprint"] is True
    [event] = events(kit.env, "kot.reprinted")
    assert event.data["kot_no"] == ticket["kot_no"]
    assert event.data["times_printed"] == 2
