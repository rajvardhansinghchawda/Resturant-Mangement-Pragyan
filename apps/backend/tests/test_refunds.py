"""Sprint 4.4: complimentary bills, voids and credit notes (build plan §10.7, §10.8,
§10.11; edge cases B7, B11, B13-B16), and the amount_due invariant.

Amounts are worked out by hand. The default order is 1 Paneer Tikka (250) + 1 Masala
Chai (30) at 5% GST excluding tax = 294.00. The discounted order is 2 Paneer + 4 Naan
with 10% off: paneer 500 - 50 = 450 + 11.25 + 11.25 = 472.50; naan 160 - 16 = 144 +
3.60 + 3.60 = 151.20; 623.70 rounds to 624.00 (+0.30).
"""

from __future__ import annotations

import random
from decimal import Decimal

from apps.shared.identity.models import Role
from apps.tenant.audit import actions
from apps.tenant.billing.models import Invoice
from tests.conftest import in_tenant
from tests.orders_kit import add, err, events, get, key, placed, set_pin
from tests.test_billing import issue, serve, table_state, ten_percent, two_paneer_four_naan
from tests.test_payments import bill, cash, open_drawer, pay

D = Decimal


def void(client, invoice, body, approval=None):
    if approval:
        body = {**body, "approval": approval}
    return client.post(
        f"/api/v1/invoices/{invoice['public_id']}/void",
        body,
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )


def credit(client, invoice, body, approval=None, preview=False):
    body = {"reason": "Guest complaint", **body}
    if approval:
        body["approval"] = approval
    if preview:
        return client.post(
            f"/api/v1/invoices/{invoice['public_id']}/credit-note-preview", body, format="json"
        )
    return client.post(
        f"/api/v1/invoices/{invoice['public_id']}/credit-notes",
        body,
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )


def invoice_of(client, invoice):
    return client.get(f"/api/v1/invoices/{invoice['public_id']}/").json()


def paid_discounted_bill(client, kit):
    order = two_paneer_four_naan(client, kit)
    invoice = issue(client, order, ten_percent()).json()
    assert invoice["grand_total"] == "624.00"
    assert pay(client, invoice, cash("624.00")).status_code == 201
    return order, invoice


# --- Complimentary --------------------------------------------------------------------------


def test_a_complimentary_bill_needs_approval_and_is_paid_at_once(kit):
    """§10.8: 100% off, total 0.00, PAID with no payments; the cashier asks a manager."""
    cashier = kit.env.login(Role.CASHIER)
    approval = set_pin(kit.env)
    order = placed(cashier, kit)
    body = {"complimentary_reason": "Owner's family"}
    asked = issue(cashier, order, body)
    assert (asked.status_code, err(asked)["code"]) == (403, "approval_required")
    assert err(asked)["details"]["permission"] == "billing.complimentary"
    done = issue(cashier, order, {**body, "approval": approval})
    assert done.status_code == 201, done.content
    invoice = done.json()
    assert (invoice["status"], invoice["grand_total"], invoice["is_complimentary"]) == (
        "PAID",
        "0.00",
        True,
    )
    assert (invoice["comp_reason"], invoice["discount_total"]) == ("Owner's family", "280.00")
    assert invoice["payments"] == []
    [event] = events(kit.env, actions.INVOICE_COMPLIMENTARY)
    assert event.approver_user_id == kit.env.users[Role.MANAGER].pk
    assert event.data["value"] == "280.00"
    assert not events(kit.env, actions.DISCOUNT_APPLIED)


# --- Void ------------------------------------------------------------------------------------


def test_void_an_unpaid_bill_and_bill_again(kit):
    """B7: void (manager PIN), change the order, re-issue: a new number, the old one stays
    VOIDED."""
    cashier = kit.env.login(Role.CASHIER)
    approval = set_pin(kit.env)
    order, invoice = bill(cashier, kit)
    asked = void(cashier, invoice, {"reason": "Guest wants one more chai"})
    assert (asked.status_code, err(asked)["code"]) == (403, "approval_required")
    done = void(cashier, invoice, {"reason": "Guest wants one more chai"}, approval)
    assert done.status_code == 200, done.content
    assert (done.json()["status"], done.json()["void_reason"]) == (
        "VOIDED",
        "Guest wants one more chai",
    )
    assert table_state(cashier, kit) == "OCCUPIED"
    fresh = get(cashier, order)
    assert add(cashier, fresh, {"menu_item": kit.chai}, idem=key()).status_code == 200
    assert (
        cashier.post(
            f"/api/v1/orders/{order['public_id']}/send-kot",
            {},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key(),
        ).status_code
        == 200
    )
    again = issue(cashier, order).json()
    assert again["grand_total"] == "326.00"  # 310 + 15.50 = 325.50, rounded to the rupee
    assert again["invoice_no"] != invoice["invoice_no"]
    numbers = in_tenant(kit.env, lambda: dict(Invoice.objects.values_list("invoice_no", "status")))
    assert numbers == {invoice["invoice_no"]: "VOIDED", again["invoice_no"]: "ISSUED"}
    [event] = events(kit.env, actions.INVOICE_VOIDED)
    assert event.approver_user_id == kit.env.users[Role.MANAGER].pk


def test_void_can_end_the_order_too(kit):
    owner = kit.env.login(Role.OWNER)
    kitchen = kit.env.login(Role.KITCHEN)
    order, invoice = bill(owner, kit)
    assert void(owner, invoice, {"reason": "Walked out", "then": "END"}).status_code == 200
    assert get(owner, order)["status"] == "CANCELLED"  # the kitchen hadn't started
    assert table_state(owner, kit) == "FREE"

    served, second = bill(owner, kit, table=kit.t2)
    serve(owner, kitchen, served)
    body = {"reason": "Walked out", "then": "END", "food_made": True}
    assert void(owner, second, body).status_code == 200
    ended = get(owner, served)
    assert ended["status"] == "VOIDED"
    assert all(line["food_made"] for line in ended["items"])


def test_a_bill_with_money_on_it_cannot_be_voided(kit):
    """B16: reverse today's payments first, or refund with a credit note."""
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)
    _, invoice = bill(owner, kit)
    payment = pay(owner, invoice, {"method": "UPI", "amount": "100.00"}).json()["payments"][0]
    refused = void(owner, invoice, {"reason": "Mistake"})
    assert refused.status_code == 409
    assert "Reverse" in err(refused)["message"]
    owner.post(
        f"/api/v1/payments/{payment['public_id']}/reverse",
        {"reason": "UPI failed"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert void(owner, invoice, {"reason": "Mistake"}).status_code == 200
    assert void(owner, invoice, {"reason": "Again"}).status_code == 409


def test_voiding_a_complimentary_bill_reopens_its_closed_order(kit):
    owner = kit.env.login(Role.OWNER)
    kitchen = kit.env.login(Role.KITCHEN)
    order = placed(owner, kit)
    serve(owner, kitchen, order)
    invoice = issue(owner, order, {"complimentary_reason": "Birthday"}).json()
    assert get(owner, order)["status"] == "CLOSED"
    assert void(owner, invoice, {"reason": "Not the owner's guest after all"}).status_code == 200
    reopened = get(owner, order)
    assert (reopened["status"], reopened["invoice"]) == ("SERVED", None)
    assert table_state(owner, kit) == "OCCUPIED"


# --- Credit notes ----------------------------------------------------------------------------


def test_a_full_refund_in_cash(kit):
    """Own number series (MAINC), tax reversed per component, the bill stays PAID (§10.6:
    1,000 - 1,000 - 100 + 100)."""
    cashier = kit.env.login(Role.CASHIER)
    approval = set_pin(kit.env)
    open_drawer(cashier, kit)
    _, invoice = bill(cashier, kit)
    pay(cashier, invoice, cash("294.00"))
    asked = credit(cashier, invoice, {"mode": "FULL", "refund_method": "CASH"})
    assert (asked.status_code, err(asked)["code"]) == (403, "approval_required")
    done = credit(cashier, invoice, {"mode": "FULL", "refund_method": "CASH"}, approval)
    assert done.status_code == 201, done.content
    note = done.json()
    assert note["credit_note_no"].startswith("MAINC/")
    assert note["invoice_no"] == invoice["invoice_no"]
    assert (note["total"], note["refund_paid"], note["tax_total"]) == ("294.00", "294.00", "14.00")
    assert (note["cgst_total"], note["sgst_total"], note["taxable_total"]) == (
        "7.00",
        "7.00",
        "280.00",
    )
    after = invoice_of(cashier, invoice)
    assert (after["status"], after["amount_due"]) == ("PAID", "0.00")
    assert (after["amount_credited"], after["amount_refunded"]) == ("294.00", "294.00")
    assert after["credit_notes"][0]["credit_note_no"] == note["credit_note_no"]
    again = credit(cashier, invoice, {"mode": "FULL", "refund_method": "CASH"}, approval)
    assert again.status_code == 409
    [event] = events(kit.env, actions.CREDIT_NOTE_ISSUED)
    assert event.approver_user_id == kit.env.users[Role.MANAGER].pk


def test_refund_by_line_gives_back_the_discounted_price_with_its_tax(kit):
    """B14 + B15: one paneer of two = half of 472.50: 225.00 + 5.63 + 5.63 = 236.26
    (rounded half up). The second paneer takes exactly what is left (236.24), so the two
    add up to the line. Refunding everything else adds the naan and the round-off."""
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)
    _, invoice = paid_discounted_bill(owner, kit)
    lines = {line["name"]: line["line_no"] for line in invoice["lines"]}
    paneer, naan = lines["Paneer Tikka"], lines["Butter Naan"]

    one = credit(
        owner,
        invoice,
        {"mode": "LINES", "lines": [{"line_no": paneer, "quantity": "1"}], "refund_method": "UPI"},
    ).json()
    assert (one["taxable_total"], one["cgst_total"], one["total"]) == ("225.00", "5.63", "236.26")

    too_many = credit(
        owner,
        invoice,
        {"mode": "LINES", "refund_method": "UPI", "lines": [{"line_no": paneer, "quantity": "2"}]},
    )
    assert too_many.status_code == 409
    assert err(too_many)["details"]["refundable_quantity"] == "1.000"

    rest = credit(
        owner,
        invoice,
        {
            "mode": "LINES",
            "refund_method": "CASH",
            "lines": [{"line_no": paneer, "quantity": "1"}, {"line_no": naan, "quantity": "4"}],
        },
    ).json()
    assert rest["cgst_total"] == "9.22"  # 5.62 + 3.60
    assert rest["round_off"] == "0.30"
    assert rest["total"] == "387.74"  # 236.24 + 151.20 + 0.30
    assert D(one["total"]) + D(rest["total"]) == D("624.00")
    after = invoice_of(owner, invoice)
    assert (after["amount_credited"], after["amount_refunded"]) == ("624.00", "624.00")
    nothing = credit(owner, invoice, {"mode": "AMOUNT", "amount": "1.00", "refund_method": "CASH"})
    assert nothing.status_code == 409


def test_an_amount_refund_spreads_over_the_bill(kit):
    """₹100 of 294: every part gives back 100/294 of itself; paneer 85.03 + 2.13 + 2.13,
    chai 10.20 + 0.26 + 0.26 = 100.01, so -0.01 goes in the round-off."""
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)
    _, invoice = bill(owner, kit)
    pay(owner, invoice, cash("294.00"))
    preview = credit(
        owner,
        invoice,
        {"mode": "AMOUNT", "amount": "100.00", "refund_method": "CARD"},
        preview=True,
    )
    assert preview.status_code == 200, preview.content
    shown = preview.json()
    assert (shown["total"], shown["tax_total"], shown["round_off"]) == ("100.00", "4.78", "-0.01")
    assert (shown["refundable"], shown["refund_paid"]) == ("294.00", "100.00")
    assert in_tenant(kit.env, lambda: Invoice.objects.get().amount_credited) == 0  # nothing saved

    note = credit(
        owner, invoice, {"mode": "AMOUNT", "amount": "100.00", "refund_method": "CARD"}
    ).json()
    assert note["total"] == "100.00"
    more = credit(owner, invoice, {"mode": "AMOUNT", "amount": "195.00", "refund_method": "CARD"})
    assert (more.status_code, err(more)["code"]) == (409, "validation_error")
    assert err(more)["details"]["refundable"] == "194.00"


def test_a_credit_without_payout_lowers_what_is_still_owed(kit):
    """§10.6: total 294, paid 200, credit 50 with no money back: 44 still due."""
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)
    _, invoice = bill(owner, kit)
    pay(owner, invoice, {"method": "UPI", "amount": "200.00"})
    note = credit(owner, invoice, {"mode": "AMOUNT", "amount": "50.00"})
    assert note.status_code == 201, note.content
    assert note.json()["refund_paid"] == "0.00"
    after = invoice_of(owner, invoice)
    assert (after["status"], after["amount_due"]) == ("PARTIALLY_PAID", "44.00")
    too_much = credit(owner, invoice, {"mode": "AMOUNT", "amount": "60.00"})
    assert too_much.status_code == 409  # more than is owed: choose how the money goes back
    over_paid = credit(
        owner, invoice, {"mode": "AMOUNT", "amount": "201.00", "refund_method": "UPI"}
    )
    assert (over_paid.status_code, err(over_paid)["code"]) == (409, "validation_error")
    assert err(over_paid)["details"]["refundable_money"] == "200.00"


def test_an_unpaid_bill_is_voided_not_refunded(kit):
    owner = kit.env.login(Role.OWNER)
    _, invoice = bill(owner, kit)
    refused = credit(owner, invoice, {"mode": "FULL"})
    assert refused.status_code == 409
    assert "Void" in err(refused)["message"]


def test_credit_notes_list_and_print(kit):
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)
    _, invoice = bill(owner, kit)
    pay(owner, invoice, cash("294.00"))
    note = credit(owner, invoice, {"mode": "FULL", "refund_method": "CASH"}).json()
    listed = owner.get("/api/v1/credit-notes/", {"invoice": invoice["public_id"]}).json()
    assert [n["credit_note_no"] for n in listed["results"]] == [note["credit_note_no"]]
    url = f"/api/v1/credit-notes/{note['public_id']}/print"
    first, second = owner.post(url).json(), owner.post(url).json()
    assert (first["duplicate"], second["duplicate"]) == (False, True)
    assert (first["invoice_no"], first["outlet_name"]) == (invoice["invoice_no"], "Main outlet")
    assert {line["part"] for line in first["lines"]} == {"LINE"}
    assert events(kit.env, actions.CREDIT_NOTE_REPRINTED)


def test_amount_due_always_follows_the_formula(kit):
    """§10.11: for random sequences of payments, reversals and credit notes, amount_due
    is never negative and always equals total - paid - credited + refunded."""
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit, opening="10000.00")
    rng = random.Random(4207)  # noqa: S311 (a repeatable test sequence)
    for _ in range(8):
        _, invoice = bill(owner, kit, order_type="TAKEAWAY", table=None)
        payments: list[str] = []
        for _ in range(6):
            choice = rng.choice(["pay", "pay", "reverse", "credit", "credit_back"])
            due = D(invoice_of(owner, invoice)["amount_due"])
            amount = f"{D(rng.randint(1, 20000)) / 100:.2f}"
            if choice == "pay":
                method = rng.choice(["CASH", "UPI", "CARD"])
                result = pay(owner, invoice, {"method": method, "amount": amount})
                if result.status_code == 201:
                    payments += [p["public_id"] for p in result.json()["payments"]]
                else:
                    assert err(result)["code"] == "payment_exceeds_due" or due == 0
            elif choice == "reverse" and payments:
                owner.post(
                    f"/api/v1/payments/{payments.pop(rng.randrange(len(payments)))}/reverse",
                    {"reason": "test"},
                    format="json",
                    HTTP_IDEMPOTENCY_KEY=key(),
                )
            elif choice in ("credit", "credit_back"):
                body = {"mode": "AMOUNT", "amount": amount}
                if choice == "credit_back":
                    body["refund_method"] = rng.choice(["CASH", "UPI"])
                result = credit(owner, invoice, body)
                assert result.status_code in (201, 409), result.content
            now = invoice_of(owner, invoice)
            total, paid = D(now["grand_total"]), D(now["amount_paid"])
            credited, refunded = D(now["amount_credited"]), D(now["amount_refunded"])
            assert D(now["amount_due"]) == total - paid - credited + refunded
            assert D(now["amount_due"]) >= 0
            assert refunded <= credited and refunded <= paid and credited <= total
            live = [p for p in now["payments"] if p["status"] == "COMPLETED"]
            assert sum((D(p["amount"]) for p in live), D(0)) == paid
            if now["amount_due"] == "0.00":
                assert now["status"] == "PAID"
