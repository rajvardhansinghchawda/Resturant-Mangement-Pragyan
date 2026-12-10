"""Sprint 4.3 and 4.5: payments and the cash drawer (build plan §10.6, §11; edge cases
B3, B4, B8-B10, B21, C1, C3, C6).

The default test order is 1 Paneer Tikka (250) + 1 Masala Chai (30) at 5% GST, prices
excluding tax: 280 + 7.00 CGST + 7.00 SGST = 294.00.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from apps.shared.identity.models import Role
from apps.tenant.audit import actions
from apps.tenant.billing.models import Payment
from apps.tenant.restaurant.models import OutletSettings
from tests.conftest import in_tenant
from tests.orders_kit import err, events, get, key, placed, set_pin
from tests.test_billing import issue, serve, table_state

D = Decimal


def bill(client, kit, *lines, **fields):
    """(order, invoice) for a placed order billed by ``client``."""
    order = placed(client, kit, *lines, **fields)
    response = issue(client, order)
    assert response.status_code == 201, response.content
    return order, response.json()


def open_drawer(client, kit, opening="500.00", idem="auto"):
    return client.post(
        "/api/v1/cash-sessions/",
        {"outlet": kit.outlet, "opening_cash": opening},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key() if idem == "auto" else idem,
    )


def pay(client, invoice, *tenders, idem="auto"):
    return client.post(
        f"/api/v1/invoices/{invoice['public_id']}/payments",
        {"payments": list(tenders)},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key() if idem == "auto" else idem,
    )


def cash(amount, tendered=None):
    body = {"method": "CASH", "amount": amount}
    if tendered is not None:
        body["tendered"] = tendered
    return body


def invoice_of(client, invoice):
    return client.get(f"/api/v1/invoices/{invoice['public_id']}/").json()


def current(client, kit):
    return client.get("/api/v1/cash-sessions/current", {"outlet": kit.outlet}).json()["session"]


def close(client, session, counted, notes="", approval=None, idem="auto"):
    body = {"counted_cash": counted, "notes": notes}
    if approval:
        body["approval"] = approval
    return client.post(
        f"/api/v1/cash-sessions/{session['public_id']}/close",
        body,
        format="json",
        HTTP_IDEMPOTENCY_KEY=key() if idem == "auto" else idem,
    )


def move(client, session, kind, amount, reason="Petty cash"):
    return client.post(
        f"/api/v1/cash-sessions/{session['public_id']}/movements",
        {"kind": kind, "amount": amount, "reason": reason},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )


# --- Payments -------------------------------------------------------------------------------


def test_a_payment_needs_an_open_drawer_and_settles_the_bill(kit):
    """C3: no drawer, no money. Then a full cash payment: PAID, and a served dine-in
    order closes and frees its table (§10.6)."""
    cashier = kit.env.login(Role.CASHIER)
    kitchen = kit.env.login(Role.KITCHEN)
    order, invoice = bill(cashier, kit)
    assert invoice["grand_total"] == "294.00"

    refused = pay(cashier, invoice, cash("294.00"))
    assert refused.status_code == 409
    assert err(refused)["code"] == "session_not_open"

    assert open_drawer(cashier, kit).status_code == 201
    done = pay(cashier, invoice, cash("294.00"))
    assert done.status_code == 201, done.content
    paid = done.json()["invoice"]
    assert (paid["status"], paid["amount_paid"], paid["amount_due"]) == ("PAID", "294.00", "0.00")
    assert get(cashier, order)["status"] == "PLACED"  # not served yet: stays open
    assert table_state(cashier, kit) == "OCCUPIED"  # paid, so no longer BILL_PRINTED
    assert serve(cashier, kitchen, order)["status"] == "CLOSED"
    assert table_state(cashier, kit) == "FREE"
    assert events(kit.env, actions.PAYMENT_RECORDED)


def test_split_payment_with_cash_change(kit):
    """B9 + B10: UPI 100, card 50, and cash for the rest; the guest hands over ₹500 for
    the ₹144 left, so 356 goes back."""
    cashier = kit.env.login(Role.CASHIER)
    open_drawer(cashier, kit)
    _, invoice = bill(cashier, kit)
    response = pay(
        cashier,
        invoice,
        {"method": "UPI", "amount": "100.00", "reference": "UPI-4471"},
        {"method": "CARD", "amount": "50.00", "reference": "1234"},
        cash("500.00"),
    )
    assert response.status_code == 201, response.content
    data = response.json()
    assert data["change"] == "356.00"
    by_method = {p["method"]: p for p in data["payments"]}
    assert by_method["CASH"]["amount"] == "144.00"
    assert by_method["CASH"]["tendered"] == "500.00"
    assert by_method["CASH"]["change"] == "356.00"
    assert by_method["UPI"]["reference"] == "UPI-4471"
    assert data["invoice"]["status"] == "PAID"
    assert len(invoice_of(cashier, invoice)["payments"]) == 3


def test_partial_payment_keeps_the_bill_open(kit):
    cashier = kit.env.login(Role.CASHIER)
    open_drawer(cashier, kit)
    _, invoice = bill(cashier, kit)
    first = pay(cashier, invoice, {"method": "UPI", "amount": "100.00"}).json()["invoice"]
    assert (first["status"], first["amount_due"]) == ("PARTIALLY_PAID", "194.00")
    assert table_state(cashier, kit) == "BILL_PRINTED"
    rest = pay(cashier, invoice, cash("194.00", tendered="200.00")).json()
    assert rest["invoice"]["status"] == "PAID"
    assert rest["change"] == "6.00"


def test_only_cash_may_be_more_than_what_is_due(kit):
    cashier = kit.env.login(Role.CASHIER)
    open_drawer(cashier, kit)
    _, invoice = bill(cashier, kit)
    too_much = pay(cashier, invoice, {"method": "UPI", "amount": "300.00"})
    assert too_much.status_code == 409
    assert err(too_much)["code"] == "payment_exceeds_due"
    assert err(too_much)["details"]["amount_due"] == "294.00"
    short = pay(cashier, invoice, cash("100.00", tendered="50.00"))
    assert short.status_code == 400
    assert "payments[0].tendered" in err(short)["details"]["field_errors"]
    assert invoice_of(cashier, invoice)["payments"] == []  # nothing half-saved

    assert pay(cashier, invoice, cash("294.00")).status_code == 201
    again = pay(cashier, invoice, cash("1.00"))
    assert (again.status_code, err(again)["code"]) == (409, "payment_exceeds_due")


def test_a_retried_payment_is_recorded_once(kit):
    """B3: the same Idempotency-Key replays the first answer."""
    cashier = kit.env.login(Role.CASHIER)
    open_drawer(cashier, kit)
    _, invoice = bill(cashier, kit)
    same = key()
    first = pay(cashier, invoice, {"method": "UPI", "amount": "94.00"}, idem=same)
    second = pay(cashier, invoice, {"method": "UPI", "amount": "94.00"}, idem=same)
    assert (first.status_code, second.status_code) == (201, 201)
    assert second["Idempotent-Replayed"] == "true"
    assert len(invoice_of(cashier, invoice)["payments"]) == 1


def test_a_disabled_payment_method_is_refused(kit):
    """B21."""
    cashier = kit.env.login(Role.CASHIER)
    open_drawer(cashier, kit)
    _, invoice = bill(cashier, kit)
    in_tenant(
        kit.env,
        lambda: OutletSettings.objects.filter(outlet__public_id=kit.outlet).update(
            payment_methods=["CASH", "UPI"]
        ),
    )
    refused = pay(cashier, invoice, {"method": "CARD", "amount": "10.00"})
    assert refused.status_code == 400
    assert "payments[0].method" in err(refused)["details"]["field_errors"]


def test_a_failed_upi_payment_is_reversed_with_a_managers_pin(kit):
    """B8: the bill goes back to unpaid and the closed order reopens."""
    cashier = kit.env.login(Role.CASHIER)
    kitchen = kit.env.login(Role.KITCHEN)
    approval = set_pin(kit.env)
    open_drawer(cashier, kit)
    order, invoice = bill(cashier, kit)
    payment = pay(cashier, invoice, {"method": "UPI", "amount": "294.00"}).json()["payments"][0]
    assert serve(cashier, kitchen, order)["status"] == "CLOSED"

    url = f"/api/v1/payments/{payment['public_id']}/reverse"
    asked = cashier.post(url, {"reason": "UPI failed"}, format="json", HTTP_IDEMPOTENCY_KEY=key())
    assert (asked.status_code, err(asked)["code"]) == (403, "approval_required")
    done = cashier.post(
        url,
        {"reason": "UPI failed", "approval": approval},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert done.status_code == 200, done.content
    assert (done.json()["status"], done.json()["amount_due"]) == ("ISSUED", "294.00")
    assert done.json()["payments"][0]["status"] == "REVERSED"
    reopened = get(cashier, order)
    assert reopened["status"] == "SERVED" and reopened["closed_at"] is None
    assert table_state(cashier, kit) == "BILL_PRINTED"
    [event] = events(kit.env, actions.PAYMENT_REVERSED)
    assert event.approver_user_id == kit.env.users[Role.MANAGER].pk

    twice = cashier.post(
        url, {"reason": "again", "approval": approval}, format="json", HTTP_IDEMPOTENCY_KEY=key()
    )
    assert twice.status_code == 409


def test_only_todays_payments_can_be_reversed(kit):
    """B16: an earlier day's payment is refunded with a credit note instead."""
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)
    _, invoice = bill(owner, kit)
    payment = pay(owner, invoice, cash("294.00")).json()["payments"][0]
    in_tenant(
        kit.env,
        lambda: Payment.objects.filter(public_id=payment["public_id"]).update(
            business_date=Payment.objects.get(public_id=payment["public_id"]).business_date
            - timedelta(days=1)
        ),
    )
    old = owner.post(
        f"/api/v1/payments/{payment['public_id']}/reverse",
        {"reason": "Mistake"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert old.status_code == 409
    assert "credit note" in err(old)["message"]


# --- The cash drawer ---------------------------------------------------------------------------


def test_one_open_drawer_per_person_per_outlet(kit):
    """C1: the next drawer can't open until the old one is closed."""
    cashier = kit.env.login(Role.CASHIER)
    first = open_drawer(cashier, kit)
    assert first.status_code == 201
    second = open_drawer(cashier, kit)
    assert second.status_code == 409
    assert err(second)["details"]["session"] == first.json()["public_id"]
    assert current(cashier, kit)["public_id"] == first.json()["public_id"]
    assert close(cashier, first.json(), "500.00").status_code == 200
    assert current(cashier, kit) is None
    assert open_drawer(cashier, kit).status_code == 201


def test_expected_cash_matches_a_manual_count(kit):
    """§11 "done when": cash, UPI, card, a split payment, a refund and a pay-out.

    Opening 1,000. Bill A 294 in cash (500 handed over, 206 change). Bill B 294 split:
    UPI 100 + card 44 + cash 150. Bill A refunded in full in cash (294). Pay-out 50 for
    vegetables, pay-in 20. Expected = 1,000 + 294 + 150 - 294 - 50 + 20 = 1,120."""
    owner = kit.env.login(Role.OWNER)
    session = open_drawer(owner, kit, opening="1000.00").json()
    _, bill_a = bill(owner, kit)
    assert pay(owner, bill_a, cash("294.00", tendered="500.00")).status_code == 201
    _, bill_b = bill(owner, kit, table=kit.t2)
    split = pay(
        owner,
        bill_b,
        {"method": "UPI", "amount": "100.00"},
        {"method": "CARD", "amount": "44.00"},
        cash("150.00"),
    )
    assert split.status_code == 201, split.content
    refund = owner.post(
        f"/api/v1/invoices/{bill_a['public_id']}/credit-notes",
        {"mode": "FULL", "reason": "Wrong order", "refund_method": "CASH"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert refund.status_code == 201, refund.content
    assert move(owner, session, "PAY_OUT", "50.00", "Vegetables").status_code == 201
    assert move(owner, session, "PAY_IN", "20.00", "Change").status_code == 201

    now = current(owner, kit)["totals"]
    assert now["expected_cash"] == "1120.00"
    assert (now["cash_payments"], now["cash_refunds"]) == ("444.00", "294.00")
    assert (now["pay_ins"], now["pay_outs"], now["payment_count"]) == ("20.00", "50.00", 4)
    nets = {m["method"]: m["net"] for m in now["by_method"]}
    assert (nets["UPI"], nets["CARD"]) == ("100.00", "44.00")

    closed = close(owner, session, "1120.00")
    assert closed.status_code == 200, closed.content
    data = closed.json()
    assert (data["status"], data["expected_cash"]) == ("CLOSED", "1120.00")
    assert data["variance"] == "0.00"
    [event] = events(kit.env, actions.SESSION_CLOSED)
    assert event.data["variance"] == "0.00"


def test_a_large_difference_needs_a_note_and_a_manager(kit):
    """C6: a shortage above the limit (₹100) is recorded, never adjusted, and approved."""
    cashier = kit.env.login(Role.CASHIER)
    approval = set_pin(kit.env)
    session = open_drawer(cashier, kit, opening="500.00").json()
    no_note = close(cashier, session, "350.00")
    assert no_note.status_code == 400
    assert "notes" in err(no_note)["details"]["field_errors"]
    no_pin = close(cashier, session, "350.00", notes="Gave wrong change")
    assert (no_pin.status_code, err(no_pin)["code"]) == (403, "approval_required")
    done = close(cashier, session, "350.00", notes="Gave wrong change", approval=approval)
    assert done.status_code == 200, done.content
    assert (done.json()["variance"], done.json()["counted_cash"]) == ("-150.00", "350.00")
    [event] = events(kit.env, actions.SESSION_CLOSED)
    assert event.approver_user_id == kit.env.users[Role.MANAGER].pk

    # A small difference closes without anyone else.
    again = open_drawer(cashier, kit, opening="100.00").json()
    assert close(cashier, again, "60.00").json()["variance"] == "-40.00"


def test_a_closed_drawer_takes_no_more_money(kit):
    owner = kit.env.login(Role.OWNER)
    session = open_drawer(owner, kit, opening="0.00").json()
    assert close(owner, session, "0.00").status_code == 200
    assert move(owner, session, "PAY_IN", "10.00").status_code == 409
    assert close(owner, session, "0.00").status_code == 409
    _, invoice = bill(owner, kit)
    assert err(pay(owner, invoice, cash("294.00")))["code"] == "session_not_open"


def test_drawers_are_private_unless_you_manage_them(kit):
    cashier = kit.env.login(Role.CASHIER)
    manager = kit.env.login(Role.MANAGER)
    waiter = kit.env.login(Role.WAITER)
    mine = open_drawer(cashier, kit).json()
    open_drawer(manager, kit)
    assert [s["public_id"] for s in cashier.get("/api/v1/cash-sessions/").json()["results"]] == [
        mine["public_id"]
    ]
    assert manager.get("/api/v1/cash-sessions/").json()["count"] == 2
    seen = manager.get(f"/api/v1/cash-sessions/{mine['public_id']}/").json()
    assert (seen["is_mine"], seen["user_name"]) == (False, "Cashier Person")
    assert waiter.get("/api/v1/cash-sessions/").status_code == 403
    # C1: a manager closes a cashier's forgotten drawer with a note.
    assert close(manager, mine, "500.00", notes="Asha forgot").status_code == 200


def test_a_session_keeps_its_own_day_across_the_cutoff(kit):
    """C5: the drawer stays on the day it opened; payments carry the day they're taken."""
    owner = kit.env.login(Role.OWNER)
    session = open_drawer(owner, kit).json()
    from apps.tenant.billing.models import CashierSession

    in_tenant(
        kit.env,
        lambda: CashierSession.objects.filter(public_id=session["public_id"]).update(
            business_date=CashierSession.objects.get(public_id=session["public_id"]).business_date
            - timedelta(days=1)
        ),
    )
    _, invoice = bill(owner, kit)
    payment = pay(owner, invoice, cash("294.00")).json()["payments"][0]
    assert payment["business_date"] != current(owner, kit)["business_date"]
    assert current(owner, kit)["totals"]["cash_payments"] == "294.00"
