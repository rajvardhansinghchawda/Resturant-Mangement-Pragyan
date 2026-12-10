"""Orders and KOT (build plan Sprint 3, tasks 3.1-3.5 and 3.8; §9 edge cases O1-O23).

Everything goes through the API as the real roles would use it. The kitchen side
(tickets) is in test_kitchen.py, the Idempotency-Key rules in test_idempotency.py, and
true parallel requests in tools/concurrency_check.py (pytest runs each test inside one
transaction, so it can't race two connections).
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from apps.shared.identity.models import Role
from apps.tenant.menu.models import MenuItem, OutletMenuItem
from apps.tenant.orders.models import KitchenTicket, Order, OrderItem, OrderStatusEvent
from apps.tenant.outlets import guards
from apps.tenant.outlets.models import RestaurantTable
from apps.tenant.restaurant.services import settings_for
from common.business_date import outlet_business_date
from tests.conftest import in_tenant
from tests.orders_kit import (
    act,
    add,
    err,
    events,
    get,
    key,
    new_order,
    placed,
    set_pin,
    ticket_to,
    tickets,
)

pytestmark = pytest.mark.django_db

# --- Create, edit, place ------------------------------------------------------------------


def test_waiter_takes_an_order_and_places_it(kit):
    waiter = kit.env.login(Role.WAITER)
    order = new_order(waiter, kit, guests=3).json()
    assert order["status"] == "DRAFT"
    assert order["order_no"] is None  # numbered when placed
    assert order["table_code"] == "T1"
    order = add(
        waiter,
        order,
        {
            "menu_item": kit.paneer,
            "quantity": "2",
            "modifiers": [kit.extra_spicy],
            "notes": "less oil",
        },
        {"menu_item": kit.lassi, "variant": kit.large},
        {"menu_item": kit.chai},
    ).json()
    lines = {line["name"]: line for line in order["items"]}
    assert lines["Paneer Tikka"]["unit_price"] == "260.00"  # 250 + 10 extra spicy
    assert lines["Paneer Tikka"]["amount"] == "520.00"
    assert lines["Paneer Tikka"]["modifiers"][0]["name"] == "Extra spicy"
    assert lines["Lassi"]["variant_name"] == "Large"
    assert lines["Lassi"]["unit_price"] == "90.00"
    assert order["subtotal"] == "640.00"
    assert not any(line["sent"] for line in order["items"])

    done = act(waiter, order, "place", {"version": order["version"]})
    assert done.status_code == 200, done.content
    order = done.json()
    assert order["status"] == "PLACED"
    assert order["order_no"] == 1
    assert order["placed_at"]
    # One KOT per station: Kitchen (paneer, lassi) and Bar (chai)
    kots = {t["station_name"]: t for t in order["tickets"]}
    assert set(kots) == {"Kitchen", "Bar"}
    assert {t["kot_no"] for t in order["tickets"]} == {1, 2}
    assert all(line["sent"] for line in order["items"])
    bar_ticket = next(t for t in tickets(waiter, order) if t["station_name"] == "Bar")
    assert [line["name"] for line in bar_ticket["lines"]] == ["Masala Chai"]


def test_order_numbers_run_per_outlet_per_business_date(kit):
    owner = kit.env.login(Role.OWNER)
    first = placed(owner, kit)
    second = placed(owner, kit, table=kit.t2)
    city = placed(owner, kit, outlet=kit.city, table=kit.city_table)
    assert (first["order_no"], second["order_no"], city["order_no"]) == (1, 2, 1)
    expected = in_tenant(kit.env, lambda: outlet_business_date(kit.env.outlets["MAIN"]))
    assert first["business_date"] == expected.isoformat()


def test_the_pos_id_makes_a_retried_create_harmless(kit):
    """§6.9: the POS makes the order id; the same create twice gives one order."""
    waiter = kit.env.login(Role.WAITER)
    public_id = str(uuid.uuid4())
    first = new_order(waiter, kit, public_id=public_id)
    again = new_order(waiter, kit, public_id=public_id)
    assert first.status_code == 201
    assert again.status_code == 200
    assert again.json()["public_id"] == public_id
    assert in_tenant(kit.env, lambda: Order.objects.filter(public_id=public_id).count()) == 1


def test_a_table_takes_one_open_order(kit):
    """O1: the second waiter is told which order to open instead."""
    first = new_order(kit.env.login(Role.WAITER), kit).json()
    second = new_order(kit.env.login(Role.CASHIER), kit)
    assert second.status_code == 409
    assert err(second)["code"] == "invalid_transition"
    assert err(second)["details"]["existing_order"] == first["public_id"]


def test_dine_in_needs_a_table_and_delivery_needs_the_customer(kit):
    """O21"""
    cashier = kit.env.login(Role.CASHIER)
    no_table = new_order(cashier, kit, table=None)
    assert no_table.status_code == 400
    assert "table" in err(no_table)["details"]["field_errors"]
    delivery = new_order(cashier, kit, table=None, order_type="DELIVERY", customer_name="Asha")
    assert delivery.status_code == 400
    fields = err(delivery)["details"]["field_errors"]
    assert set(fields) == {"customer_phone", "delivery_address"}
    ok = new_order(
        cashier,
        kit,
        table=None,
        order_type="DELIVERY",
        customer_name="Asha",
        customer_phone="9800000000",
        delivery_address="12 MG Road",
    )
    assert ok.status_code == 201
    takeaway_with_table = new_order(cashier, kit, order_type="TAKEAWAY")
    assert takeaway_with_table.status_code == 400


def test_an_empty_order_cannot_be_placed(kit):
    """O4"""
    cashier = kit.env.login(Role.CASHIER)
    order = new_order(cashier, kit).json()
    response = act(cashier, order, "place", {"version": order["version"]})
    assert response.status_code == 400
    assert "items" in err(response)["details"]["field_errors"]


def test_draft_edits_need_the_current_version(kit):
    """O2: two devices editing one draft; the second save is refused, not merged."""
    waiter = kit.env.login(Role.WAITER)
    order = new_order(waiter, kit).json()
    assert add(waiter, order, {"menu_item": kit.naan}).status_code == 200
    stale = add(waiter, order, {"menu_item": kit.chai})  # still the old version
    assert stale.status_code == 409
    assert err(stale)["code"] == "concurrent_update"


def test_unsent_lines_can_change_sent_lines_cannot(kit):
    """O7, O18"""
    waiter = kit.env.login(Role.WAITER)
    order = placed(waiter, kit)
    sent = order["items"][0]["public_id"]
    edit = waiter.post(
        f"/api/v1/orders/{order['public_id']}/items/",
        {"update": [{"id": sent, "quantity": "3"}]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert edit.status_code == 409
    assert "Cancel it instead" in err(edit)["message"]

    order = add(waiter, order, {"menu_item": kit.naan, "quantity": "2"}, idem=key()).json()
    naan = next(line for line in order["items"] if not line["sent"])
    changed = waiter.post(
        f"/api/v1/orders/{order['public_id']}/items/",
        {"update": [{"id": naan["public_id"], "quantity": "4"}], "version": order["version"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    ).json()
    assert (
        next(i for i in changed["items"] if i["public_id"] == naan["public_id"])["quantity"]
        == "4.000"
    )
    removed = waiter.post(
        f"/api/v1/orders/{order['public_id']}/items/",
        {"remove": [naan["public_id"]]},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert removed.status_code == 200
    assert naan["public_id"] not in {i["public_id"] for i in removed.json()["items"]}


def test_items_need_a_variant_and_valid_modifiers(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = new_order(cashier, kit).json()
    no_variant = add(cashier, order, {"menu_item": kit.lassi})
    assert no_variant.status_code == 400
    assert "variant" in err(no_variant)["details"]["field_errors"]
    wrong_modifier = add(cashier, order, {"menu_item": kit.naan, "modifiers": [kit.extra_spicy]})
    assert wrong_modifier.status_code == 400
    half_naan = add(cashier, order, {"menu_item": kit.naan, "quantity": "0.5"})
    assert half_naan.status_code == 400  # M12: whole units only


def test_a_sold_out_item_cannot_be_added_or_sent(kit):
    """O5: 86'd between adding and placing, the place is refused and names the item."""
    cashier = kit.env.login(Role.CASHIER)
    order = add(cashier, new_order(cashier, kit).json(), {"menu_item": kit.naan}).json()

    def eighty_six() -> None:
        row, _ = OutletMenuItem.objects.get_or_create(
            outlet=kit.env.outlets["MAIN"], item=MenuItem.objects.get(public_id=kit.naan)
        )
        row.is_available = False
        row.save()

    in_tenant(kit.env, eighty_six)
    refused = act(cashier, order, "place", {"version": order["version"]})
    assert refused.status_code == 409
    assert err(refused)["code"] == "item_unavailable"
    assert err(refused)["details"]["items"][0]["name"] == "Butter Naan"
    again = add(cashier, order, {"menu_item": kit.naan})
    assert again.status_code == 409


def test_a_hundred_line_order(kit):
    """Large orders: 100 lines in one call, two stations, one place."""
    cashier = kit.env.login(Role.CASHIER)
    order = new_order(cashier, kit).json()
    lines = [
        {"menu_item": kit.naan if i % 2 else kit.chai, "notes": f"seat {i}"} for i in range(100)
    ]
    order = add(cashier, order, *lines)
    assert order.status_code == 200, order.content
    done = act(cashier, order.json(), "place", {"version": order.json()["version"]}).json()
    assert len(done["items"]) == 100
    assert done["subtotal"] == "3500.00"  # 50 x 40 + 50 x 30
    assert len(done["tickets"]) == 2


def test_details_change_with_patch_but_the_type_only_while_draft(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = new_order(cashier, kit).json()
    url = f"/api/v1/orders/{order['public_id']}/"
    changed = cashier.patch(
        url, {"version": order["version"], "guests": 4, "notes": "birthday"}, format="json"
    )
    assert changed.status_code == 200
    assert changed.json()["guests"] == 4
    takeaway = cashier.patch(
        url, {"version": changed.json()["version"], "order_type": "TAKEAWAY"}, format="json"
    ).json()
    assert takeaway["order_type"] == "TAKEAWAY"
    assert takeaway["table"] is None  # the table is freed
    order = placed(cashier, kit)
    refused = cashier.patch(
        f"/api/v1/orders/{order['public_id']}/",
        {"version": order["version"], "order_type": "TAKEAWAY"},
        format="json",
    )
    assert refused.status_code == 409


# --- Add-on KOTs and status ----------------------------------------------------------------


def test_add_on_kot_after_serving_sends_the_order_back_to_preparing(kit):
    """§9.4 clarification: new items after SERVED -> PREPARING; served_at keeps the first."""
    waiter = kit.env.login(Role.WAITER)
    kitchen = kit.env.login(Role.KITCHEN)
    order = placed(waiter, kit)
    for ticket in tickets(kitchen, order):
        assert ticket_to(kitchen, ticket, "READY").status_code == 200
    assert get(waiter, order)["status"] == "READY"
    served = act(waiter, order, "transition", {"to": "SERVED"}, idem=None).json()
    assert served["status"] == "SERVED"
    first_served = served["served_at"]

    order = add(waiter, served, {"menu_item": kit.naan, "quantity": "2"}, idem=key()).json()
    assert order["status"] == "SERVED"  # not sent yet
    sent = act(waiter, order, "send-kot")
    assert sent.status_code == 200, sent.content
    order = sent.json()
    assert order["status"] == "PREPARING"
    assert order["served_at"] == first_served
    add_on = [t for t in order["tickets"] if t["kot_no"] == 3]
    assert add_on and add_on[0]["station_name"] == "Kitchen"
    nothing = act(waiter, order, "send-kot")
    assert nothing.status_code == 400  # nothing new to send


def test_send_kot_needs_a_placed_order(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = add(cashier, new_order(cashier, kit).json(), {"menu_item": kit.naan}).json()
    response = act(cashier, order, "send-kot")
    assert response.status_code == 409


def test_serving_waits_for_the_kitchen_and_is_for_dine_in(kit):
    waiter = kit.env.login(Role.WAITER)
    order = placed(waiter, kit)
    early = act(waiter, order, "transition", {"to": "SERVED"}, idem=None)
    assert early.status_code == 409
    assert err(early)["details"]["current_status"] == "PLACED"
    ready_by_hand = act(waiter, order, "transition", {"to": "READY"}, idem=None)
    assert ready_by_hand.status_code == 409  # READY comes from the tickets

    takeaway = placed(waiter, kit, order_type="TAKEAWAY", table=None)
    kitchen = kit.env.login(Role.KITCHEN)
    for ticket in tickets(kitchen, takeaway):
        ticket_to(kitchen, ticket, "READY")
    refused = act(waiter, takeaway, "transition", {"to": "SERVED"}, idem=None)
    assert refused.status_code == 409


def test_kitchen_can_accept_and_start_front_of_house_cannot(kit):
    waiter = kit.env.login(Role.WAITER)
    order = placed(waiter, kit)
    denied = act(waiter, order, "transition", {"to": "ACCEPTED"}, idem=None)
    assert denied.status_code == 403
    assert err(denied)["details"]["permission"] == "kitchen.update_status"
    kitchen = kit.env.login(Role.KITCHEN)
    accepted = act(kitchen, order, "transition", {"to": "ACCEPTED"}, idem=None)
    assert accepted.status_code == 200
    started = act(kitchen, order, "transition", {"to": "PREPARING"}, idem=None)
    assert started.json()["status"] == "PREPARING"
    again = act(kitchen, order, "transition", {"to": "ACCEPTED"}, idem=None)
    assert again.status_code == 409


def test_outlets_without_a_kitchen_display_mark_ready_and_serve_by_hand(kit):
    """O17: paper KOTs only."""

    def no_display() -> None:
        settings = settings_for(kit.env.outlets["MAIN"])
        settings.kitchen_display_enabled = False
        settings.save()

    in_tenant(kit.env, no_display)
    waiter = kit.env.login(Role.WAITER)
    order = placed(waiter, kit)
    ready = act(waiter, order, "transition", {"to": "READY"}, idem=None)
    assert ready.status_code == 200, ready.content
    assert {t["status"] for t in ready.json()["tickets"]} == {"READY"}
    served = act(waiter, ready.json(), "transition", {"to": "SERVED"}, idem=None)
    assert served.json()["status"] == "SERVED"
    assert {t["status"] for t in served.json()["tickets"]} == {"DONE"}
    straight = placed(waiter, kit, table=kit.t2)
    assert act(waiter, straight, "transition", {"to": "SERVED"}, idem=None).status_code == 200


def test_every_status_change_is_recorded(kit):
    waiter = kit.env.login(Role.WAITER)
    order = placed(waiter, kit)
    kitchen = kit.env.login(Role.KITCHEN)
    for ticket in tickets(kitchen, order):
        ticket_to(kitchen, ticket, "READY")
    act(waiter, order, "transition", {"to": "SERVED"}, idem=None)
    moves = in_tenant(
        kit.env,
        lambda: [
            (e.from_status, e.to_status)
            for e in OrderStatusEvent.objects.filter(order__public_id=order["public_id"]).order_by(
                "id"
            )
        ],
    )
    assert moves == [
        ("DRAFT", "PLACED"),
        ("PLACED", "PREPARING"),
        ("PREPARING", "READY"),
        ("READY", "SERVED"),
    ]


# --- Cancel and void -------------------------------------------------------------------------


def test_a_draft_is_cancelled_by_its_creator_or_a_manager(kit):
    waiter = kit.env.login(Role.WAITER)
    order = new_order(waiter, kit).json()
    other = act(kit.env.login(Role.CASHIER), order, "cancel")
    assert other.status_code == 403
    own = act(waiter, order, "cancel")
    assert own.status_code == 200
    assert own.json()["status"] == "CANCELLED"
    reopened = new_order(waiter, kit)  # the table is free again
    assert reopened.status_code == 201


def test_cashier_cancels_a_placed_order_within_the_window(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit)
    no_reason = act(cashier, order, "cancel")
    assert no_reason.status_code == 400
    done = act(cashier, order, "cancel", {"reason": "Customer left"})
    assert done.status_code == 200, done.content
    order = done.json()
    assert order["status"] == "CANCELLED"
    assert order["cancel_reason"] == "Customer left"
    kinds = {(t["kind"], t["status"]) for t in order["tickets"]}
    assert ("CANCEL", "NEW") in kinds  # the kitchen is told
    assert ("NEW", "DONE") in kinds  # and the original slips leave the screen
    assert events(kit.env, "order.cancelled")


def test_after_the_window_a_cashier_needs_a_manager_pin(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit)

    def no_window() -> None:
        settings = settings_for(kit.env.outlets["MAIN"])
        settings.cashier_cancel_window_min = 0
        settings.save()
        placed_at = Order.objects.get(public_id=order["public_id"]).placed_at
        assert placed_at is not None
        Order.objects.filter(public_id=order["public_id"]).update(
            placed_at=placed_at - timedelta(minutes=1)
        )

    in_tenant(kit.env, no_window)
    asked = act(cashier, order, "cancel", {"reason": "Wrong table"})
    assert asked.status_code == 403
    assert err(asked)["code"] == "approval_required"
    approval = set_pin(kit.env)
    wrong = act(
        cashier, order, "cancel", {"reason": "Wrong table", "approval": {**approval, "pin": "0000"}}
    )
    assert wrong.status_code == 403
    ok = act(cashier, order, "cancel", {"reason": "Wrong table", "approval": approval})
    assert ok.status_code == 200, ok.content
    [event] = events(kit.env, "order.cancelled")
    assert event.approver_user_id == kit.env.users[Role.MANAGER].pk


def test_once_cooking_starts_the_order_is_voided_not_cancelled(kit):
    """O14: a walk-out after the kitchen started."""
    cashier = kit.env.login(Role.CASHIER)
    kitchen = kit.env.login(Role.KITCHEN)
    order = placed(cashier, kit)
    kitchen_ticket, bar_ticket = sorted(tickets(kitchen, order), key=lambda t: t["kot_no"])
    ticket_to(kitchen, kitchen_ticket, "PREPARING")
    ticket_to(kitchen, bar_ticket, "READY")
    assert act(cashier, order, "cancel", {"reason": "left"}).status_code == 409

    asked = act(cashier, order, "void", {"reason": "Walk-out", "food_made": True})
    assert asked.status_code == 403
    assert err(asked)["code"] == "approval_required"
    manager = kit.env.login(Role.MANAGER)
    done = act(manager, order, "void", {"reason": "Walk-out", "food_made": True})
    assert done.status_code == 200, done.content
    order = done.json()
    assert order["status"] == "VOIDED"
    assert all(line["status"] == "CANCELLED" and line["food_made"] for line in order["items"])
    cancel_slips = [t for t in order["tickets"] if t["kind"] == "CANCEL"]
    # Only the Kitchen was still working; the Bar had finished.
    assert [t["station_name"] for t in cancel_slips] == ["Kitchen"]
    [event] = events(kit.env, "order.voided")
    assert event.data["subtotal"] == "280.00"
    assert event.data["food_made"] is True
    assert act(manager, order, "void", {"reason": "again", "food_made": False}).status_code == 409


def test_kitchen_staff_cannot_cancel_or_void(kit):
    order = placed(kit.env.login(Role.CASHIER), kit)
    kitchen = kit.env.login(Role.KITCHEN)
    assert act(kitchen, order, "cancel", {"reason": "x"}).status_code == 403
    assert act(kitchen, order, "void", {"reason": "x", "food_made": False}).status_code == 403


def item_cancel(client, order: dict, line: dict, body: dict):
    return client.post(
        f"/api/v1/orders/{order['public_id']}/items/{line['public_id']}/cancel",
        body,
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )


def test_cancelling_a_sent_item_needs_a_pin_and_tells_the_kitchen(kit):
    """O8, O9, O18: 3 naan -> cancel 1 -> a CANCEL KOT for 1; the sent line is split."""
    waiter = kit.env.login(Role.WAITER)
    order = placed(waiter, kit, {"menu_item": kit.naan, "quantity": "3"}, {"menu_item": kit.chai})
    naan = next(line for line in order["items"] if line["name"] == "Butter Naan")
    asked = item_cancel(waiter, order, naan, {"quantity": "1", "reason": "Too many"})
    assert asked.status_code == 403
    assert err(asked)["code"] == "approval_required"
    approval = set_pin(kit.env)
    done = item_cancel(
        waiter, order, naan, {"quantity": "1", "reason": "Too many", "approval": approval}
    )
    assert done.status_code == 200, done.content
    order = done.json()
    naans = sorted(
        (line["status"], line["quantity"])
        for line in order["items"]
        if line["name"] == "Butter Naan"
    )
    assert naans == [("ACTIVE", "2.000"), ("CANCELLED", "1.000")]
    assert order["subtotal"] == "110.00"  # 2 x 40 + 30
    cancel_slip = [t for t in tickets(waiter, order) if t["kind"] == "CANCEL"]
    assert len(cancel_slip) == 1
    assert cancel_slip[0]["lines"][0]["quantity"] == "1.000"
    [event] = events(kit.env, "order.item_cancelled")
    assert event.data["amount"] == "40.00"
    assert event.approver_user_id == kit.env.users[Role.MANAGER].pk


def test_a_manager_cancels_a_sent_item_without_a_pin_and_can_not_exceed_the_quantity(kit):
    manager = kit.env.login(Role.MANAGER)
    order = placed(manager, kit, {"menu_item": kit.naan, "quantity": "2"}, {"menu_item": kit.chai})
    naan = next(line for line in order["items"] if line["name"] == "Butter Naan")
    too_many = item_cancel(manager, order, naan, {"quantity": "3", "reason": "x"})
    assert too_many.status_code == 400
    no_reason = item_cancel(manager, order, naan, {})
    assert no_reason.status_code == 400
    assert (
        item_cancel(manager, order, naan, {"reason": "Burnt", "food_made": True}).status_code == 200
    )


def test_an_unsent_item_is_simply_removed(kit):
    """O7"""
    waiter = kit.env.login(Role.WAITER)
    order = placed(waiter, kit)
    order = add(waiter, order, {"menu_item": kit.naan}, idem=key()).json()
    naan = next(line for line in order["items"] if not line["sent"])
    done = item_cancel(waiter, order, naan, {})
    assert done.status_code == 200
    assert naan["public_id"] not in {line["public_id"] for line in done.json()["items"]}
    assert not [t for t in done.json()["tickets"] if t["kind"] == "CANCEL"]


def test_cancelling_every_item_ends_the_order(kit):
    """O10: before cooking -> CANCELLED; after -> VOIDED."""
    manager = kit.env.login(Role.MANAGER)
    order = placed(manager, kit, {"menu_item": kit.naan})
    [line] = order["items"]
    done = item_cancel(manager, order, line, {"reason": "Changed mind"}).json()
    assert done["status"] == "CANCELLED"

    order = placed(manager, kit, {"menu_item": kit.naan}, table=kit.t2)
    kitchen = kit.env.login(Role.KITCHEN)
    [ticket] = tickets(kitchen, order)
    ticket_to(kitchen, ticket, "PREPARING")
    [line] = order["items"]
    done = item_cancel(manager, order, line, {"reason": "Burnt", "food_made": True}).json()
    assert done["status"] == "VOIDED"


# --- Hold, move table, floor ---------------------------------------------------------------


def test_hold_and_resume(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = new_order(cashier, kit, table=None, order_type="TAKEAWAY").json()
    held = act(cashier, order, "hold", idem=None).json()
    assert held["is_on_hold"] is True
    listed = cashier.get("/api/v1/orders/", {"on_hold": "true", "outlet": kit.outlet}).json()
    assert [o["public_id"] for o in listed["results"]] == [order["public_id"]]
    resumed = act(cashier, order, "resume", idem=None).json()
    assert resumed["is_on_hold"] is False


def test_moving_to_a_table(kit):
    """O13: the target must be free; the move is audited."""
    waiter = kit.env.login(Role.WAITER)
    first = placed(waiter, kit)
    second = placed(waiter, kit, table=kit.t2)
    taken = act(waiter, first, "move-table", {"table": kit.t2}, idem=None)
    assert taken.status_code == 409
    act(waiter, second, "cancel", {"reason": "duplicate"})
    moved = act(waiter, first, "move-table", {"table": kit.t2}, idem=None)
    assert moved.status_code == 200, moved.content
    assert moved.json()["table_code"] == "T2"
    [event] = events(kit.env, "order.table_moved")
    assert (event.data["before"], event.data["after"]) == ({"table": "T1"}, {"table": "T2"})


def test_the_floor_shows_each_table_state(kit):
    waiter = kit.env.login(Role.WAITER)
    order = placed(waiter, kit, guests=2)
    floor = waiter.get("/api/v1/floor/", {"outlet": kit.outlet})
    assert floor.status_code == 200, floor.content
    tables = {t["code"]: t for area in floor.json()["areas"] for t in area["tables"]}
    assert tables["T1"]["state"] == "OCCUPIED"
    assert tables["T1"]["order"]["public_id"] == order["public_id"]
    assert tables["T1"]["order"]["subtotal"] == "280.00"
    assert tables["T2"]["state"] == "FREE"
    assert tables["T2"]["order"] is None
    assert waiter.get("/api/v1/floor/").status_code == 400


def test_orders_list_filters(kit):
    cashier = kit.env.login(Role.CASHIER)
    first = placed(cashier, kit)
    draft = new_order(cashier, kit, table=kit.t2).json()
    listed = cashier.get("/api/v1/orders/", {"status": "open"}).json()["results"]
    assert {o["public_id"] for o in listed} >= {first["public_id"], draft["public_id"]}
    placed_only = cashier.get("/api/v1/orders/", {"status": "PLACED"}).json()["results"]
    assert [o["public_id"] for o in placed_only] == [first["public_id"]]
    by_number = cashier.get("/api/v1/orders/", {"search": "#1"}).json()["results"]
    assert [o["order_no"] for o in by_number] == [1]
    assert listed[0]["created_by_name"] == "Cashier Person"


# --- Outlet scoping and guards -------------------------------------------------------------


def test_staff_only_see_orders_of_their_outlets(kit):
    """O23: MAIN staff can't read or change a CITY order."""
    owner = kit.env.login(Role.OWNER)
    city = placed(owner, kit, outlet=kit.city, table=kit.city_table)
    waiter = kit.env.login(Role.WAITER)
    assert waiter.get(f"/api/v1/orders/{city['public_id']}/").status_code == 403
    assert act(waiter, city, "cancel", {"reason": "x"}).status_code == 403
    listed = waiter.get("/api/v1/orders/").json()["results"]
    assert city["public_id"] not in {o["public_id"] for o in listed}
    assert new_order(waiter, kit, outlet=kit.city, table=kit.city_table).status_code == 403
    city_tickets = waiter.get("/api/v1/kitchen/tickets/").json()["results"]
    assert not [t for t in city_tickets if t["order"] == city["public_id"]]


def test_a_table_or_outlet_with_an_open_order_cannot_be_retired(kit):
    """S5, S6: deactivation guards."""
    owner = kit.env.login(Role.OWNER)
    placed(owner, kit)

    def reasons() -> tuple[list[str], list[str]]:
        return (
            guards.reasons_blocking("table", RestaurantTable.objects.get(public_id=kit.t1)),
            guards.reasons_blocking("outlet", kit.env.outlets["MAIN"]),
        )

    table_reasons, outlet_reasons = in_tenant(kit.env, reasons)
    assert any("open order" in r for r in table_reasons)
    assert any("still open" in r for r in outlet_reasons)
    free = in_tenant(
        kit.env,
        lambda: guards.reasons_blocking("table", RestaurantTable.objects.get(public_id=kit.t2)),
    )
    assert not [r for r in free if "order" in r]


def test_lines_snapshot_the_menu(kit):
    """A later price or name change never alters an order already taken."""
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit, {"menu_item": kit.naan})

    def rename() -> None:
        MenuItem.objects.filter(public_id=kit.naan).update(name="Garlic Naan", base_price="55")

    in_tenant(kit.env, rename)
    again = get(cashier, order)
    assert again["items"][0]["name"] == "Butter Naan"
    assert again["items"][0]["unit_price"] == "40.00"
    line = in_tenant(
        kit.env, lambda: OrderItem.objects.get(public_id=again["items"][0]["public_id"])
    )
    assert line.unit_price == Decimal("40.00")
    assert line.hsn_sac_snapshot


def test_kot_numbers_and_station_routing_follow_the_outlet_setup(kit):
    """An item with no outlet station goes to the default station (ADR 0011)."""
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit, {"menu_item": kit.naan}, {"menu_item": kit.chai})
    stations = {line["name"]: line["station"] for line in order["items"]}
    assert stations == {"Butter Naan": kit.kitchen, "Masala Chai": kit.bar}
    count = in_tenant(
        kit.env, lambda: KitchenTicket.objects.filter(order__public_id=order["public_id"]).count()
    )
    assert count == 2
