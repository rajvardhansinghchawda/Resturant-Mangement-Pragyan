"""Sprint 6.3: day-end and the Z-report (build plan §11; O12, O24, C5, RP2, RP4)."""

from __future__ import annotations

from datetime import timedelta

from apps.shared.identity.models import Role
from apps.tenant.audit import actions
from apps.tenant.billing.models import CashierSession
from tests.conftest import in_tenant
from tests.orders_kit import act, err, events, key, new_order, placed
from tests.test_payments import bill, cash, close, open_drawer, pay
from tests.test_refunds import void
from tests.test_reports import today

URL = "/api/v1/day-end"


def day_end(client, kit, day=None):
    params = {"outlet": kit.outlet, **({"date": str(day)} if day else {})}
    response = client.get(URL, params)
    assert response.status_code == 200, response.content
    return response.json()


def close_day(client, kit, day=None, idem=None, **body):
    return client.post(
        f"{URL}/close",
        {"outlet": kit.outlet, "business_date": str(day or today(kit)), **body},
        format="json",
        HTTP_IDEMPOTENCY_KEY=idem or key(),
    )


def settled_day(kit):
    """One bill paid in cash, one part-paid by UPI and then written off by voiding its
    order, drawer closed with ₹10 short."""
    owner = kit.env.login(Role.OWNER)
    drawer = open_drawer(owner, kit, "500.00").json()
    _, invoice = bill(owner, kit, order_type="TAKEAWAY", table=None)
    assert pay(owner, invoice, cash("294.00")).status_code == 201
    return owner, drawer, invoice


def test_open_drawers_and_orders_block_the_close(kit):
    owner = kit.env.login(Role.OWNER)
    drawer = open_drawer(owner, kit).json()
    order = placed(owner, kit)
    found = day_end(owner, kit)
    assert found["status"] == "OPEN"
    assert [s["session"] for s in found["blockers"]["open_sessions"]] == [drawer["public_id"]]
    assert [o["order"] for o in found["blockers"]["open_orders"]] == [order["public_id"]]

    refused = close_day(owner, kit)
    assert refused.status_code == 409 and "cash drawer" in err(refused)["message"]
    assert close(owner, drawer, "500.00").status_code == 200
    refused = close_day(owner, kit)
    assert refused.status_code == 409 and "still open" in err(refused)["message"]


def test_an_empty_draft_does_not_block(kit):
    owner = kit.env.login(Role.OWNER)
    assert new_order(owner, kit).status_code == 201
    assert day_end(owner, kit)["blockers"]["open_orders"] == []
    assert close_day(owner, kit).status_code == 201


def test_an_open_order_can_be_carried_over_with_a_reason(kit):
    """O12 / O24: a held order blocks unless a manager says why it stays."""
    manager = kit.env.login(Role.MANAGER)
    order = placed(manager, kit)
    done = close_day(
        manager,
        kit,
        carry_over=[{"order": order["public_id"], "reason": "Table still eating"}],
        note="Busy night",
    )
    assert done.status_code == 201, done.content
    body = done.json()
    assert body["status"] == "CLOSED" and body["blockers"] is None
    assert body["close"]["carried_orders"][0]["reason"] == "Table still eating"
    assert body["close"]["closed_by"] == "Manager Person"
    [event] = events(kit.env, actions.DAY_CLOSED)
    assert event.data["note"] == "Busy night"


def test_carrying_over_an_unknown_order_is_refused(kit):
    owner = kit.env.login(Role.OWNER)
    refused = close_day(
        owner, kit, carry_over=[{"order": "11111111-1111-1111-1111-111111111111", "reason": "x"}]
    )
    assert refused.status_code == 400


def test_the_z_report_figures(kit):
    owner, drawer, _ = settled_day(kit)
    assert close(owner, drawer, "784.00", notes="Short").status_code == 200
    found = day_end(owner, kit)["summary"]
    assert found["sales"]["total_billed"] == "294.00"
    assert found["sales"]["net"] == "280.00" and found["sales"]["tax"] == "14.00"
    assert [(t["component"], t["rate"], t["amount"]) for t in found["tax"]] == [
        ("CGST", "2.5", "7.00"),
        ("SGST", "2.5", "7.00"),
    ]
    assert found["payments"] == [
        {"method": "CASH", "received": "294.00", "refunded": "0.00", "net": "294.00"}
    ]
    assert found["cash_sessions"][0]["variance"] == "-10.00"
    assert found["cash_variance"] == "-10.00"
    assert found["first_invoice_no"] == found["last_invoice_no"]
    assert found["kitchen"]["tickets"] == 2


def test_an_unpaid_bill_shows_as_outstanding(kit):
    """RP4."""
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)
    _, invoice = bill(owner, kit)
    assert pay(owner, invoice, {"method": "UPI", "amount": "100.00"}).status_code == 201
    sales = day_end(owner, kit)["summary"]["sales"]
    assert (sales["outstanding"], sales["outstanding_count"]) == ("194.00", 1)


def test_a_void_after_the_close_is_shown_as_revised(kit):
    """RP2."""
    owner = kit.env.login(Role.OWNER)
    _, invoice = bill(owner, kit, order_type="TAKEAWAY", table=None)
    order = day_end(owner, kit)["blockers"]["open_orders"][0]
    assert close_day(owner, kit, carry_over=[{"order": order["order"], "reason": "Unpaid"}])
    assert day_end(owner, kit)["changes"] == []

    assert void(owner, invoice, {"reason": "Billed twice"}).status_code == 200
    changed = {c["label"]: (c["at_close"], c["now"]) for c in day_end(owner, kit)["changes"]}
    assert changed["Total billed"] == ("294.00", "0.00")
    assert changed["Voided bills"] == ("0.00", "294.00")
    assert changed["Bills"] == ("1", "0")


def test_a_day_is_closed_once(kit):
    owner = kit.env.login(Role.OWNER)
    same = key()
    first = close_day(owner, kit, idem=same)
    replay = close_day(owner, kit, idem=same)
    assert first.status_code == replay.status_code == 201
    again = close_day(owner, kit)
    assert again.status_code == 409 and "already closed" in err(again)["message"]


def test_a_future_day_cannot_be_closed(kit):
    owner = kit.env.login(Role.OWNER)
    assert close_day(owner, kit, today(kit) + timedelta(days=1)).status_code == 400


def test_printing_needs_a_closed_day_and_marks_reprints(kit):
    owner = kit.env.login(Role.OWNER)
    body = {"outlet": kit.outlet, "business_date": str(today(kit))}
    assert owner.post(f"{URL}/print", body, format="json").status_code == 409
    assert close_day(owner, kit).status_code == 201
    first = owner.post(f"{URL}/print", body, format="json").json()
    second = owner.post(f"{URL}/print", body, format="json").json()
    assert (first["duplicate"], second["duplicate"]) == (False, True)
    assert second["close"]["printed_count"] == 2
    assert len(events(kit.env, actions.DAY_REPORT_PRINTED)) == 2


def test_money_taken_in_an_older_drawer_is_listed_apart(kit):
    """C5: yesterday's drawer, today's payment. It blocks yesterday's close only."""
    owner = kit.env.login(Role.OWNER)
    drawer = open_drawer(owner, kit).json()
    yesterday = today(kit) - timedelta(days=1)
    in_tenant(
        kit.env,
        lambda: CashierSession.objects.filter(public_id=drawer["public_id"]).update(
            business_date=yesterday
        ),
    )
    order, invoice = bill(owner, kit, order_type="TAKEAWAY", table=None)
    assert pay(owner, invoice, cash("294.00")).status_code == 201
    assert act(owner, order, "cancel", {"reason": "x"}).status_code in (200, 409)
    found = day_end(owner, kit)
    assert found["summary"]["from_other_sessions"] == [
        {"session_date": str(yesterday), "method": "CASH", "amount": "294.00"}
    ]
    assert found["blockers"]["open_sessions"] == []
    assert len(day_end(owner, kit, yesterday)["blockers"]["open_sessions"]) == 1


def test_only_managers_close_the_day(kit):
    cashier = kit.env.login(Role.CASHIER)
    assert close_day(cashier, kit).status_code == 403
    assert cashier.get(URL, {"outlet": kit.outlet}).status_code == 403
    manager = kit.env.login(Role.MANAGER)
    assert manager.get(URL, {"outlet": kit.city}).status_code == 403
