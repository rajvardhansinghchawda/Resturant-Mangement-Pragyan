"""Sprint 4.2: issuing bills (build plan §10.2, §10.5, §10.9, edge cases B1, B5, B11,
B17, B19, O11, and table state BILL_PRINTED).

Amounts are worked out by hand in each test, not by calling the tax engine, so a bug in
the engine or in how the service feeds it shows up here.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from apps.shared.identity.models import Role
from apps.tenant.audit import actions
from apps.tenant.billing.models import Invoice
from apps.tenant.menu.models import MenuItem
from apps.tenant.orders.models import Order
from apps.tenant.outlets.models import Outlet
from apps.tenant.restaurant import services as setup
from apps.tenant.restaurant.models import (
    InvoiceSeries,
    RestaurantProfile,
    TaxCategory,
    TaxConfiguration,
    TaxRate,
)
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

D = Decimal
NUMBER = re.compile(r"^MAIN/\d{4}/\d{5}$")


def preview(client, order, body=None):
    return client.post(
        f"/api/v1/orders/{order['public_id']}/bill-preview", body or {}, format="json"
    )


def issue(client, order, body=None, idem="auto"):
    return act(client, order, "invoice", body or {}, idem=idem)


def two_paneer_four_naan(client, kit):
    return placed(
        client,
        kit,
        {"menu_item": kit.paneer, "quantity": "2"},
        {"menu_item": kit.naan, "quantity": "4"},
    )


def ten_percent(reason="Regular guest"):
    return {"discount": {"kind": "PERCENT", "value": "10", "reason": reason}}


def serve(client, kitchen, order):
    for ticket in tickets(kitchen, order):
        if ticket["kind"] == "NEW" and ticket["status"] == "NEW":
            assert ticket_to(kitchen, ticket, "PREPARING").status_code == 200
            assert ticket_to(kitchen, ticket, "READY").status_code == 200
    if order["order_type"] == "DINE_IN":
        done = act(client, order, "transition", {"to": "SERVED"}, idem=None)
        assert done.status_code == 200, done.content
    return get(client, order)


def table_state(client, kit, code="T1"):
    floor = client.get("/api/v1/floor/", {"outlet": kit.outlet}).json()
    return next(t["state"] for a in floor["areas"] for t in a["tables"] if t["code"] == code)


def local_today():
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


# --- Issue -------------------------------------------------------------------------------


def test_cashier_previews_and_issues_a_bill_with_a_discount(kit):
    """2 paneer (250) + 4 naan (40) = 660; 10% off = 66 (50 + 16); taxable 594;
    CGST = SGST = 11.25 + 3.60 = 14.85; 623.70 rounds to 624.00 (+0.30)."""
    cashier = kit.env.login(Role.CASHIER)
    order = two_paneer_four_naan(cashier, kit)

    shown = preview(cashier, order, ten_percent())
    assert shown.status_code == 200, shown.content
    bill = shown.json()
    assert bill["subtotal"] == "660.00"
    assert bill["discount_pct"] == "10.00"
    assert bill["discount_limit_pct"] == "10.00"
    assert bill["needs_approval"] is False
    assert bill["grand_total"] == "624.00"
    assert in_tenant(kit.env, lambda: Invoice.objects.count()) == 0

    response = issue(cashier, order, ten_percent())
    assert response.status_code == 201, response.content
    invoice = response.json()
    assert NUMBER.match(invoice["invoice_no"]), invoice["invoice_no"]
    assert len(invoice["invoice_no"]) <= 16
    assert invoice["status"] == "ISSUED"
    assert invoice["bill_type"] == "TAX_INVOICE"
    assert [line["order_discount"] for line in invoice["lines"]] == ["50.00", "16.00"]
    assert [line["taxable"] for line in invoice["lines"]] == ["450.00", "144.00"]
    assert [line["cgst"] for line in invoice["lines"]] == ["11.25", "3.60"]
    assert invoice["subtotal"] == "660.00"
    assert invoice["discount_total"] == "66.00"
    assert invoice["taxable_total"] == "594.00"
    assert (invoice["cgst_total"], invoice["sgst_total"]) == ("14.85", "14.85")
    assert invoice["tax_total"] == "29.70"
    assert invoice["total_before_round"] == "623.70"
    assert invoice["round_off"] == "0.30"
    assert invoice["grand_total"] == invoice["amount_due"] == "624.00"
    assert [(t["component"], t["rate"], t["taxable"], t["amount"]) for t in invoice["taxes"]] == [
        ("CGST", "2.5000", "594.00", "14.85"),
        ("SGST", "2.5000", "594.00", "14.85"),
    ]
    assert invoice["discount_reason"] == "Regular guest"
    assert invoice["table_code"] == "T1"
    assert invoice["cashier_name"]
    assert invoice["seller"]["state_code"] or invoice["place_of_supply"] == ""

    after = get(cashier, order)
    assert after["invoice"]["invoice_no"] == invoice["invoice_no"]
    assert after["invoice"]["amount_due"] == "624.00"
    assert len(events(kit.env, actions.INVOICE_ISSUED)) == 1
    (discount,) = events(kit.env, actions.DISCOUNT_APPLIED)
    assert discount.data["amount"] == "66.00" and discount.data["reason"] == "Regular guest"


def test_numbers_follow_each_other(kit):
    cashier = kit.env.login(Role.CASHIER)
    a = issue(cashier, placed(cashier, kit, table=kit.t1)).json()["invoice_no"]
    b = issue(cashier, placed(cashier, kit, table=kit.t2)).json()["invoice_no"]
    assert int(b.rsplit("/", 1)[1]) == int(a.rsplit("/", 1)[1]) + 1


def test_generate_bill_tapped_twice_gives_one_invoice(kit):
    """B1: the same key replays the first answer; a new key is refused."""
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit)
    same = key()
    first = issue(cashier, order, idem=same)
    again = issue(cashier, order, idem=same)
    assert first.status_code == again.status_code == 201
    assert again["Idempotent-Replayed"] == "true"
    assert again.json()["invoice_no"] == first.json()["invoice_no"]
    other = issue(cashier, order)
    assert other.status_code == 409
    assert err(other)["code"] == "invoice_already_issued"
    assert err(other)["details"]["invoice_no"] == first.json()["invoice_no"]
    assert issue(cashier, order, idem=None).status_code == 400  # a key is required
    assert in_tenant(kit.env, lambda: Invoice.objects.count()) == 1


def test_only_placed_orders_with_everything_sent_can_be_billed(kit):
    cashier = kit.env.login(Role.CASHIER)
    draft = add(cashier, new_order(cashier, kit).json(), {"menu_item": kit.naan}).json()
    refused = issue(cashier, draft)
    assert refused.status_code == 409 and err(refused)["code"] == "invalid_transition"

    order = placed(cashier, kit, table=kit.t2)
    order = add(cashier, order, {"menu_item": kit.chai}, idem=key()).json()  # not sent yet
    unsent = preview(cashier, order)
    assert unsent.status_code == 409
    assert "haven't gone to the kitchen" in err(unsent)["message"]
    assert len(err(unsent)["details"]["items"]) == 1


def test_a_billed_order_cannot_change_until_the_bill_is_voided(kit):
    """O11 and B7: adding, sending, cancelling items or voiding the order all refuse."""
    cashier = kit.env.login(Role.CASHIER)
    manager = kit.env.login(Role.MANAGER)
    order = placed(cashier, kit)
    invoice_no = issue(cashier, order).json()["invoice_no"]
    order = get(cashier, order)

    added = add(cashier, order, {"menu_item": kit.chai}, idem=key())
    assert added.status_code == 409 and err(added)["code"] == "invoice_already_issued"
    assert err(added)["details"]["invoice_no"] == invoice_no
    assert act(cashier, order, "send-kot").status_code == 409
    line = order["items"][0]["public_id"]
    cancel = manager.post(
        f"/api/v1/orders/{order['public_id']}/items/{line}/cancel",
        {"reason": "changed mind"},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key(),
    )
    assert cancel.status_code == 409 and err(cancel)["code"] == "invoice_already_issued"
    kitchen = kit.env.login(Role.KITCHEN)
    for ticket in tickets(kitchen, order):
        ticket_to(kitchen, ticket, "PREPARING")
    void = act(manager, order, "void", {"reason": "walk-out", "food_made": True})
    assert void.status_code == 409 and err(void)["code"] == "invoice_already_issued"


def test_table_shows_bill_printed_until_paid(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit)
    assert table_state(cashier, kit) == "OCCUPIED"
    issue(cashier, order)
    assert table_state(cashier, kit) == "BILL_PRINTED"


# --- Tax set-up at issue time --------------------------------------------------------------


def test_the_rate_in_force_at_issue_is_used(kit):
    """B5: the rate changes after the order was placed; the bill uses the new one."""
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit, {"menu_item": kit.paneer})

    def raise_rate():
        category = TaxCategory.objects.get(name="Restaurant service 5%")
        today = local_today()
        TaxRate.objects.filter(category=category, effective_to__isnull=True).update(
            effective_to=today - timedelta(days=1)
        )
        TaxRate.objects.create(category=category, cgst=9, sgst=9, igst=18, effective_from=today)

    in_tenant(kit.env, raise_rate)
    invoice = issue(cashier, order).json()
    assert (invoice["cgst_total"], invoice["sgst_total"]) == ("22.50", "22.50")
    assert invoice["grand_total"] == "295.00"
    assert invoice["lines"][0]["cgst_rate"] == "9.0000"


def test_composition_dealer_gets_a_bill_of_supply(kit):
    in_tenant(
        kit.env,
        lambda: TaxConfiguration.objects.filter(outlet__isnull=True).update(
            registration_type="COMPOSITION"
        ),
    )
    cashier = kit.env.login(Role.CASHIER)
    invoice = issue(cashier, placed(cashier, kit, {"menu_item": kit.paneer})).json()
    assert invoice["bill_type"] == "BILL_OF_SUPPLY"
    assert invoice["tax_total"] == "0.00" and invoice["taxes"] == []
    assert invoice["grand_total"] == "250.00"


def test_tax_inclusive_prices_total_the_menu_price(kit):
    """250.00 incl. 5%: each component 250 x 2.5 / 105 = 5.952 -> 5.95; taxable 238.10."""
    in_tenant(
        kit.env,
        lambda: TaxConfiguration.objects.filter(outlet__isnull=True).update(
            prices_include_tax=True
        ),
    )
    cashier = kit.env.login(Role.CASHIER)
    invoice = issue(cashier, placed(cashier, kit, {"menu_item": kit.paneer})).json()
    assert invoice["prices_include_tax"] is True
    assert (invoice["cgst_total"], invoice["taxable_total"]) == ("5.95", "238.10")
    assert invoice["grand_total"] == "250.00" and invoice["round_off"] == "0.00"


def test_service_charge_is_added_taxed_and_removable(kit):
    """250 + 5% service charge 12.50; tax 6.25 + 6.25 on food, 0.31 + 0.31 on the charge:
    275.62 -> 276.00. Removed at the guest's request: 262.50 -> 263.00."""

    def turn_on():
        settings = setup.settings_for(Outlet.objects.get(code="MAIN"))
        settings.service_charge_enabled = True
        settings.service_charge_pct = D("5")
        settings.service_charge_tax_category = TaxCategory.objects.get(name="Restaurant service 5%")
        settings.save()

    in_tenant(kit.env, turn_on)
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit, {"menu_item": kit.paneer})
    shown = preview(cashier, order).json()
    assert (shown["service_charge"], shown["service_charge_tax"]) == ("12.50", "0.62")
    assert shown["grand_total"] == "276.00"
    removed = preview(cashier, order, {"remove_service_charge": True}).json()
    assert removed["service_charge"] == "0.00" and removed["grand_total"] == "263.00"
    invoice = issue(cashier, order).json()
    assert invoice["service_charge"] == "12.50" and invoice["service_charge_pct"] == "5.0000"
    assert invoice["taxes"][0]["taxable"] == "262.50"  # food + service charge at 2.5%
    assert invoice["grand_total"] == "276.00"


def test_rounding_off_keeps_paise(kit):
    in_tenant(
        kit.env,
        lambda: setup.settings_for(Outlet.objects.get(code="MAIN")).__class__.objects.update(
            rounding="NONE"
        ),
    )
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit, {"menu_item": kit.naan}, {"menu_item": kit.chai})
    invoice = issue(cashier, order).json()  # 70 + 1.75 + 1.75
    assert (invoice["grand_total"], invoice["round_off"]) == ("73.50", "0.00")


# --- Discounts and approval (§10.5) -------------------------------------------------------------


def test_a_discount_above_the_cashier_limit_needs_a_managers_pin(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = two_paneer_four_naan(cashier, kit)
    fifteen = {"discount": {"kind": "PERCENT", "value": "15", "reason": "Birthday"}}

    shown = preview(cashier, order, fifteen).json()
    assert shown["needs_approval"] is True and shown["discount_pct"] == "15.00"

    refused = issue(cashier, order, fifteen)
    assert refused.status_code == 403
    assert err(refused)["code"] == "approval_required"
    assert err(refused)["details"]["permission"] == "billing.discount.above_limit"
    assert err(refused)["details"]["limit_pct"] == "10.00"

    approval = set_pin(kit.env, Role.MANAGER)
    wrong = issue(cashier, order, {**fifteen, "approval": {**approval, "pin": "9999"}})
    assert wrong.status_code == 403 and err(wrong)["details"]["reason"] == "invalid_pin"

    done = issue(cashier, order, {**fifteen, "approval": approval})
    assert done.status_code == 201, done.content
    assert done.json()["discount_total"] == "99.00"
    manager_id = kit.env.users[Role.MANAGER].pk
    stored = in_tenant(kit.env, lambda: Invoice.objects.get().discount_approved_by_id)
    assert stored == manager_id
    (event,) = events(kit.env, actions.DISCOUNT_APPLIED)
    assert event.approver_user_id == manager_id


def test_a_flat_discount_is_checked_as_a_percentage(kit):
    """100 off 660 is 15.15%: above the cashier's 10%."""
    cashier = kit.env.login(Role.CASHIER)
    order = two_paneer_four_naan(cashier, kit)
    flat = {"discount": {"kind": "FLAT", "value": "100", "reason": "Complaint"}}
    refused = issue(cashier, order, flat)
    assert refused.status_code == 403
    assert err(refused)["details"]["discount_pct"] == "15.15"


def test_a_manager_cannot_approve_beyond_their_own_limit(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = two_paneer_four_naan(cashier, kit)
    forty = {"discount": {"kind": "PERCENT", "value": "40", "reason": "Staff meal"}}
    manager = issue(cashier, order, {**forty, "approval": set_pin(kit.env, Role.MANAGER)})
    assert manager.status_code == 403
    assert err(manager)["details"]["reason"] == "approver_limit"
    owner = issue(cashier, order, {**forty, "approval": set_pin(kit.env, Role.OWNER, "2468")})
    assert owner.status_code == 201, owner.content


def test_owner_has_no_limit_and_every_discount_needs_a_reason(kit):
    owner = kit.env.login(Role.OWNER)
    order = two_paneer_four_naan(owner, kit)
    no_reason = issue(owner, order, {"discount": {"kind": "PERCENT", "value": "50"}})
    assert no_reason.status_code == 400
    assert "discount.reason" in err(no_reason)["details"]["field_errors"]
    too_much = issue(owner, order, {"discount": {"kind": "FLAT", "value": "700", "reason": "x"}})
    assert too_much.status_code == 400  # V10: more than the bill
    half = issue(owner, order, {"discount": {"kind": "PERCENT", "value": "50", "reason": "VIP"}})
    assert half.status_code == 201 and half.json()["discount_total"] == "330.00"


# --- Zero bills and closing ------------------------------------------------------------------


def test_a_zero_bill_is_paid_at_once_and_the_order_closes_when_served(kit):
    """B11 plus the §9.4 rule: a paid dine-in order closes when it is served."""
    owner = kit.env.login(Role.OWNER)
    kitchen = kit.env.login(Role.KITCHEN)
    order = placed(owner, kit, {"menu_item": kit.naan})
    full = {"discount": {"kind": "PERCENT", "value": "100", "reason": "Owner's guest"}}
    invoice = issue(owner, order, full).json()
    assert (invoice["status"], invoice["grand_total"], invoice["amount_due"]) == (
        "PAID",
        "0.00",
        "0.00",
    )
    assert get(owner, order)["status"] == "PLACED"  # not served yet: stays open
    assert table_state(owner, kit) == "OCCUPIED"
    closed = serve(owner, kitchen, order)
    assert closed["status"] == "CLOSED" and closed["closed_at"]
    assert table_state(owner, kit) == "FREE"


def test_a_paid_takeaway_closes_when_ready(kit):
    owner = kit.env.login(Role.OWNER)
    kitchen = kit.env.login(Role.KITCHEN)
    order = placed(owner, kit, {"menu_item": kit.naan}, order_type="TAKEAWAY", table=None)
    full = {"discount": {"kind": "PERCENT", "value": "100", "reason": "Promo"}}
    assert issue(owner, order, full).status_code == 201
    assert serve(owner, kitchen, order)["status"] == "CLOSED"
    # A second cashier who tapped at the same moment hears about the bill, not "closed".
    again = issue(owner, order, full)
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "invoice_already_issued"


# --- Numbers --------------------------------------------------------------------------------


def test_a_full_series_refuses_and_rolls_back(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit)

    def fill():
        main = Outlet.objects.get(code="MAIN")
        setup.ensure_outlet_setup(main)
        InvoiceSeries.objects.filter(outlet=main, kind="INVOICE").update(next_number=100_000)

    in_tenant(kit.env, fill)
    refused = issue(cashier, order)
    assert refused.status_code == 409 and "99,999" in err(refused)["message"]
    assert get(cashier, order)["invoice"] is None
    numbers = in_tenant(
        kit.env,
        lambda: list(
            InvoiceSeries.objects.filter(kind="INVOICE", outlet__code="MAIN").values_list(
                "next_number", flat=True
            )
        ),
    )
    assert 100_000 in numbers


def test_two_series_cannot_share_a_prefix(kit):
    owner = kit.env.login(Role.OWNER)
    rows = owner.get("/api/v1/settings/invoice-series/").json()["results"]
    city = next(r for r in rows if r["kind"] == "INVOICE" and r["outlet"] == kit.city)
    clash = owner.patch(
        f"/api/v1/settings/invoice-series/{city['public_id']}/",
        {"version": city["version"], "prefix": "MAIN"},
        format="json",
    )
    assert clash.status_code == 400
    assert "already used" in err(clash)["details"]["field_errors"]["prefix"][0]
    too_long = owner.patch(
        f"/api/v1/settings/invoice-series/{city['public_id']}/",
        {"version": city["version"], "prefix": "CITYXX"},
        format="json",
    )
    assert too_long.status_code == 400


# --- Snapshot, print, lists, access ------------------------------------------------------------


def test_an_issued_invoice_never_changes(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit, {"menu_item": kit.paneer})
    invoice = issue(cashier, order).json()

    def change_everything():
        MenuItem.objects.filter(short_code="TPT").update(name="Renamed", base_price=999)
        RestaurantProfile.objects.update(legal_name="Someone Else Pvt Ltd")
        TaxRate.objects.update(cgst=9, sgst=9)

    in_tenant(kit.env, change_everything)
    again = cashier.get(f"/api/v1/invoices/{invoice['public_id']}/").json()
    assert again == invoice


def test_reprints_say_duplicate_and_are_audited(kit):
    """§10.9 and B17: printing never changes the invoice; the second print is a
    DUPLICATE."""
    cashier = kit.env.login(Role.CASHIER)
    invoice = issue(cashier, placed(cashier, kit)).json()
    url = f"/api/v1/invoices/{invoice['public_id']}/print"
    first = cashier.post(url)
    second = cashier.post(url)
    assert first.json()["duplicate"] is False and second.json()["duplicate"] is True
    assert second.json()["printed_count"] == 2
    assert second.json()["grand_total"] == invoice["grand_total"]
    (event,) = events(kit.env, actions.INVOICE_REPRINTED)
    assert event.data["times_printed"] == 2


def test_invoice_list_filters(kit):
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit)
    invoice = issue(cashier, order).json()
    issue(cashier, placed(cashier, kit, table=kit.t2))
    by_order = cashier.get("/api/v1/invoices/", {"order": order["public_id"]}).json()
    assert [r["invoice_no"] for r in by_order["results"]] == [invoice["invoice_no"]]
    assert cashier.get("/api/v1/invoices/", {"status": "ISSUED"}).json()["count"] == 2
    assert cashier.get("/api/v1/invoices/", {"status": "PAID"}).json()["count"] == 0
    found = cashier.get("/api/v1/invoices/", {"search": invoice["invoice_no"][-5:]}).json()
    assert invoice["invoice_no"] in [r["invoice_no"] for r in found["results"]]
    assert cashier.get("/api/v1/invoices/", {"order": "not-a-uuid"}).json()["count"] == 0


def test_another_outlet_or_tenant_cannot_see_or_bill(kit, env_b):
    owner = kit.env.login(Role.OWNER)
    city = placed(owner, kit, {"menu_item": kit.naan}, outlet=kit.city, table=kit.city_table)
    cashier = kit.env.login(Role.CASHIER)  # works at MAIN only
    assert preview(cashier, city).status_code == 403
    assert err(issue(cashier, city))["code"] == "outlet_forbidden"
    invoice = issue(owner, city).json()
    assert cashier.get(f"/api/v1/invoices/{invoice['public_id']}/").status_code == 403
    assert cashier.get("/api/v1/invoices/").json()["count"] == 0
    other = env_b.login(Role.OWNER)
    assert other.get(f"/api/v1/invoices/{invoice['public_id']}/").status_code == 404
    assert preview(other, city).status_code == 404


def test_order_lookups_by_unknown_ids(kit):
    owner = kit.env.login(Role.OWNER)
    ghost = {"public_id": "00000000-0000-0000-0000-000000000001"}
    assert preview(owner, ghost).status_code == 404
    assert owner.get(f"/api/v1/invoices/{ghost['public_id']}/").status_code == 404
    assert owner.post(f"/api/v1/invoices/{ghost['public_id']}/print").status_code == 404


@pytest.mark.parametrize("status", ["CANCELLED", "CLOSED"])
def test_finished_orders_cannot_be_billed(kit, status):
    cashier = kit.env.login(Role.CASHIER)
    order = placed(cashier, kit)
    in_tenant(
        kit.env,
        lambda: Order.objects.filter(public_id=order["public_id"]).update(status=status),
    )
    refused = preview(cashier, order)
    assert refused.status_code == 409 and err(refused)["code"] == "invalid_transition"
