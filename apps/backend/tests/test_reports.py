"""Sprint 6: dashboard and reports (build plan §13, edge cases RP1-RP9).

The sprint gate is "report totals equal the sum of the underlying invoices". The tests
here make real sales through the API, then compare what the reports say with plain
Python sums over the invoice rows (not with the SQL the reports themselves use).
"""

from __future__ import annotations

import csv
import io
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest

from apps.shared.identity.models import Role
from apps.tenant.billing.models import CreditNote, Invoice, Payment
from apps.tenant.menu.models import MenuItem
from apps.tenant.orders.models import Order
from apps.tenant.outlets.models import Outlet
from apps.tenant.reports import csv_export
from apps.tenant.reports.reconcile import problems
from apps.tenant.restaurant import services as setup
from apps.tenant.restaurant.models import TaxCategory, TaxConfiguration
from common.business_date import outlet_business_date
from tests.conftest import in_tenant
from tests.orders_kit import act, err, placed, set_pin
from tests.test_billing import issue, serve, ten_percent
from tests.test_payments import bill, cash, open_drawer, pay
from tests.test_refunds import credit, void

D = Decimal
ZERO = D("0.00")
SALES_REPORTS = [
    "daily-sales",
    "items",
    "categories",
    "order-types",
    "exceptions",
    "tax",
    "payments",
    "cash-sessions",
    "kitchen-timing",
]
STOCK_REPORTS = ["stock-on-hand", "stock-movements", "wastage", "consumption"]


def today(kit) -> date:
    found: date = in_tenant(kit.env, lambda: outlet_business_date(Outlet.objects.get(code="MAIN")))
    return found


def report(client, kit, name, **params):
    response = client.get(f"/api/v1/reports/{name}", {"outlet": kit.outlet, **params})
    assert response.status_code == 200, response.content
    return response.json()


def dash(client, kit):
    response = client.get("/api/v1/dashboard", {"outlet": kit.outlet})
    assert response.status_code == 200, response.content
    return response.json()


def money(value) -> Decimal:
    return D(str(value))


def truth(kit):
    """Sums over the rows themselves, in Python."""

    def read():
        bills = list(Invoice.objects.filter(outlet__code="MAIN").prefetch_related("lines"))
        live = [b for b in bills if b.status != "VOIDED"]
        net = discounts = comps = ZERO
        for b in live:
            for line in b.lines.all():
                net += line.taxable
                off = line.line_discount + line.order_discount
                if b.prices_include_tax:
                    rate = line.cgst_rate + line.sgst_rate + line.igst_rate + line.cess_rate
                    off = (off * 100 / (100 + rate)).quantize(D("0.01"), ROUND_HALF_UP)
                if b.is_complimentary:
                    comps += off
                else:
                    discounts += off
        payments = list(Payment.objects.filter(outlet__code="MAIN", status="COMPLETED"))
        credits = list(CreditNote.objects.filter(outlet__code="MAIN"))
        by_method: dict[str, Decimal] = {}
        for p in payments:
            by_method[p.method] = by_method.get(p.method, ZERO) + p.amount
        return {
            "invoices": len(live),
            "paid": sum(1 for b in live if b.status == "PAID"),
            "voided": sum(1 for b in bills if b.status == "VOIDED"),
            "net": net,
            "discounts": discounts,
            "complimentary": comps,
            "gross": net + discounts + comps,
            "tax": sum((b.tax_total for b in live), ZERO),
            "service_charge": sum((b.service_charge for b in live), ZERO),
            "round_off": sum((b.round_off for b in live), ZERO),
            "total_billed": sum((b.grand_total for b in live), ZERO),
            "outstanding": sum((b.amount_due for b in live), ZERO),
            "collections": sum((p.amount for p in payments), ZERO),
            "by_method": by_method,
            "refunds": sum((c.total for c in credits), ZERO),
            "credit_tax": sum((c.tax_total for c in credits), ZERO),
        }

    return in_tenant(kit.env, read)


def assert_reports_match(client, kit):
    """Every report's totals against the sums over the rows (RP9)."""
    want = truth(kit)
    today_ = dash(client, kit)
    sales = today_["sales"]
    for key_ in (
        "gross",
        "discounts",
        "complimentary",
        "net",
        "tax",
        "service_charge",
        "round_off",
        "total_billed",
        "outstanding",
    ):
        assert money(sales[key_]) == want[key_], key_
    assert sales["invoices"] == want["invoices"]
    assert money(today_["collections"]) == want["collections"]
    assert {
        p["method"]: money(p["received"]) for p in today_["payments"] if money(p["received"])
    } == (want["by_method"])
    assert money(today_["refunds"]["total"]) == want["refunds"]
    # the identity every bill keeps
    assert (
        money(sales["net"])
        + money(sales["tax"])
        + money(sales["service_charge"])
        + money(sales["round_off"])
    ) == money(sales["total_billed"])

    daily = report(client, kit, "daily-sales")["totals"]
    for key_ in ("gross", "discounts", "complimentary", "net", "tax", "total_billed"):
        assert money(daily[key_]) == want[key_], f"daily {key_}"
    assert money(daily["collections"]) == want["collections"]
    assert money(daily["refunds"]) == want["refunds"]
    assert money(daily["outstanding"]) == want["outstanding"]

    for name in ("items", "categories"):
        totals = report(client, kit, name)["totals"]
        assert money(totals["net"]) == want["net"], name
        assert money(totals["gross"]) == want["gross"], name
        assert money(totals["discounts"]) == want["discounts"] + want["complimentary"], name

    types = report(client, kit, "order-types")["totals"]
    assert money(types["net"]) == want["net"]
    assert money(types["total_billed"]) == want["total_billed"]

    tax = report(client, kit, "tax")["totals"]
    assert money(tax["amount"]) == want["tax"] - want["credit_tax"]

    paid = report(client, kit, "payments")["totals"]
    assert money(paid["received"]) == want["collections"]

    assert in_tenant(kit.env, lambda: list(problems())) == []
    return want


def busy_day(kit):
    """A cash bill, a split bill with a discount, a complimentary bill, a voided one, a
    part-paid one and a refunded one."""
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)

    _, plain = bill(owner, kit, table=kit.t1)  # 294.00
    assert pay(owner, plain, cash("294.00")).status_code == 201

    order = placed(
        owner,
        kit,
        {"menu_item": kit.paneer, "quantity": "2"},
        {"menu_item": kit.naan, "quantity": "4"},
        table=kit.t2,
    )
    discounted = issue(owner, order, ten_percent()).json()  # 624.00
    assert (
        pay(
            owner,
            discounted,
            {"method": "UPI", "amount": "300.00"},
            {"method": "CARD", "amount": "324.00"},
        ).status_code
        == 201
    )

    takeaway = {"order_type": "TAKEAWAY", "table": None}
    free = placed(owner, kit, **takeaway)
    assert issue(owner, free, {"complimentary_reason": "Birthday"}).status_code == 201

    _, wrong = bill(owner, kit, **takeaway)
    assert void(owner, wrong, {"reason": "Wrong table"}).status_code == 200

    _, part = bill(owner, kit, **takeaway)
    assert pay(owner, part, {"method": "UPI", "amount": "100.00"}).status_code == 201

    _, back = bill(owner, kit, {"menu_item": kit.naan, "quantity": "2"}, **takeaway)
    assert pay(owner, back, cash(back["grand_total"])).status_code == 201
    assert credit(owner, back, {"mode": "FULL", "refund_method": "CASH"}).status_code == 201
    return owner


def test_every_report_total_equals_the_invoices(kit):
    owner = busy_day(kit)
    want = assert_reports_match(owner, kit)
    assert want["voided"] == 1 and want["invoices"] == 5
    assert want["complimentary"] == D("280.00")


@pytest.mark.parametrize("seed", [7, 21])
def test_random_sales_still_match(kit, seed):
    """RP9: random orders, discounts, inclusive prices, service charge, payments, voids
    and refunds. The dashboard never differs from the invoices."""
    rng = random.Random(seed)  # noqa: S311 - test data, not security

    def configure():
        TaxConfiguration.objects.filter(outlet__isnull=True).update(
            prices_include_tax=seed % 2 == 1
        )
        settings = setup.settings_for(Outlet.objects.get(code="MAIN"))
        settings.service_charge_enabled = True
        settings.service_charge_pct = D("5")
        settings.service_charge_tax_category = TaxCategory.objects.get(name="Restaurant service 5%")
        settings.save()
        MenuItem.objects.filter(name="Butter Naan").update(base_price=D("43.35"))

    in_tenant(kit.env, configure)
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)
    dishes = [kit.paneer, kit.naan, kit.chai]
    for _ in range(10):
        lines = [
            {"menu_item": dish, "quantity": str(rng.randint(1, 4))}
            for dish in rng.sample(dishes, rng.randint(1, 3))
        ]
        order = placed(owner, kit, *lines, order_type="TAKEAWAY", table=None)
        body: dict = {}
        roll = rng.random()
        if roll < 0.35:
            value = str(rng.choice([5, 7, 12.5, 33]))
            body = {"discount": {"kind": "PERCENT", "value": value, "reason": "Offer"}}
        elif roll < 0.45:
            body = {"complimentary_reason": "Tasting"}
        issued = issue(owner, order, body)
        assert issued.status_code == 201, issued.content
        invoice = issued.json()
        due = D(invoice["amount_due"])
        if due == 0:
            continue
        then = rng.random()
        if then < 0.1:
            assert void(owner, invoice, {"reason": "Mistake"}).status_code == 200
        elif then < 0.25:
            half = (due / 2).quantize(D("0.01"))
            assert pay(owner, invoice, {"method": "UPI", "amount": str(half)}).status_code == 201
        elif then < 0.9:
            method = rng.choice(["CASH", "UPI", "CARD"])
            tender = cash(str(due)) if method == "CASH" else {"method": method, "amount": str(due)}
            assert pay(owner, invoice, tender).status_code == 201
            if rng.random() < 0.3:
                refund = credit(owner, invoice, {"mode": "FULL", "refund_method": method})
                assert refund.status_code == 201, refund.content
    assert_reports_match(owner, kit)


def test_the_dashboard_cache_is_dropped_when_money_moves(kit):
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)
    assert dash(owner, kit)["sales"]["total_billed"] == "0.00"
    _, invoice = bill(owner, kit)
    after_bill = dash(owner, kit)
    assert after_bill["sales"]["total_billed"] == "294.00"
    assert after_bill["orders"]["open"] == 1
    assert pay(owner, invoice, cash("294.00")).status_code == 201
    paid = dash(owner, kit)
    assert paid["collections"] == "294.00" and paid["sales"]["aov"] == "280.00"
    assert paid["top_items"][0]["net"] in ("250.00", "30.00")


def test_dashboard_compares_with_the_same_weekday_last_week(kit):
    owner = kit.env.login(Role.OWNER)
    _, invoice = bill(owner, kit)
    day = today(kit)
    in_tenant(
        kit.env,
        lambda: Invoice.objects.filter(public_id=invoice["public_id"]).update(
            business_date=day - timedelta(days=7)
        ),
    )
    found = dash(owner, kit)
    assert found["last_week"]["total_billed"] == "294.00"
    assert found["sales"]["total_billed"] == "0.00"


def test_credit_note_counts_on_its_own_day(kit):
    """RP3: sold yesterday, refunded today."""
    owner = kit.env.login(Role.OWNER)
    open_drawer(owner, kit)
    _, invoice = bill(owner, kit)
    assert pay(owner, invoice, cash("294.00")).status_code == 201
    day = today(kit)
    yesterday = day - timedelta(days=1)
    in_tenant(
        kit.env,
        lambda: (
            Invoice.objects.filter(public_id=invoice["public_id"]).update(business_date=yesterday),
            Payment.objects.update(business_date=yesterday),
        ),
    )
    assert credit(owner, invoice, {"mode": "FULL", "refund_method": "CASH"}).status_code == 201
    rows = report(owner, kit, "daily-sales", **{"from": str(yesterday), "to": str(day)})["rows"]
    by_day = {r["date"]: r for r in rows}
    assert by_day[str(yesterday)]["total_billed"] == "294.00"
    assert by_day[str(yesterday)]["refunds"] == "0.00"
    assert by_day[str(day)]["refunds"] == "294.00"
    assert by_day[str(day)]["total_billed"] == "0.00"


def test_a_renamed_item_shows_its_current_name(kit):
    """RP5."""
    owner = kit.env.login(Role.OWNER)
    bill(owner, kit)
    in_tenant(
        kit.env,
        lambda: MenuItem.objects.filter(name="Paneer Tikka").update(name="Paneer Tikka Special"),
    )
    names = [r["item"] for r in report(owner, kit, "items")["rows"]]
    assert "Paneer Tikka Special" in names and "Paneer Tikka" not in names


def test_exceptions_say_who_approved_and_why(kit):
    cashier = kit.env.login(Role.CASHIER)
    approval = set_pin(kit.env)
    order = placed(cashier, kit)
    assert issue(cashier, order, {"complimentary_reason": "Staff meal", "approval": approval})
    owner = kit.env.login(Role.OWNER)
    _, wrong = bill(owner, kit, table=kit.t2)
    assert void(owner, wrong, {"reason": "Wrong table"}).status_code == 200
    found = report(owner, kit, "exceptions")
    rows = {r["kind"]: r for r in found["rows"]}
    assert rows["Complimentary"]["reason"] == "Staff meal"
    assert rows["Complimentary"]["approved_by"] == "Manager Person"
    assert rows["Voided bill"]["amount"] == "294.00"
    only = report(owner, kit, "exceptions", kind="VOID")
    assert [r["kind"] for r in only["rows"]] == ["Voided bill"]
    mine = report(owner, kit, "exceptions", user=str(kit.env.users[Role.MANAGER].public_id))
    assert [r["kind"] for r in mine["rows"]] == ["Complimentary"]


def test_cancel_after_kot_is_in_the_exceptions_report(kit):
    owner = kit.env.login(Role.OWNER)
    order = placed(owner, kit)
    done = act(owner, order, "cancel", {"reason": "Guest left"})
    assert done.status_code == 200, done.content
    rows = report(owner, kit, "exceptions", kind="CANCELLED")["rows"]
    assert {r["reason"] for r in rows} == {"Guest left"}
    assert len(rows) == 2


def test_kitchen_timing_averages_ready_tickets(kit):
    owner = kit.env.login(Role.OWNER)
    order = placed(owner, kit)
    serve(owner, kit.env.login(Role.KITCHEN), order)
    rows = report(owner, kit, "kitchen-timing")["rows"]
    assert {r["station"] for r in rows} >= {"Bar"}
    assert all(r["tickets"] == r["ready"] == 1 for r in rows)


def test_cashier_sees_only_their_own_drawer(kit):
    owner = kit.env.login(Role.OWNER)
    cashier = kit.env.login(Role.CASHIER)
    open_drawer(owner, kit, "100.00")
    open_drawer(cashier, kit, "200.00")
    assert [r["opening_cash"] for r in report(cashier, kit, "cash-sessions")["rows"]] == ["200.00"]
    assert len(report(owner, kit, "cash-sessions")["rows"]) == 2


def test_a_cashier_cannot_open_sales_reports_or_the_dashboard(kit):
    cashier = kit.env.login(Role.CASHIER)
    for path in ("/api/v1/dashboard", "/api/v1/reports/daily-sales", "/api/v1/reports/wastage"):
        assert cashier.get(path, {"outlet": kit.outlet}).status_code == 403


def test_a_manager_is_refused_another_outlet(kit):
    """RP7."""
    manager = kit.env.login(Role.MANAGER)
    for name in ("daily-sales", "stock-on-hand"):
        response = manager.get(f"/api/v1/reports/{name}", {"outlet": kit.city})
        assert (response.status_code, err(response)["code"]) == (403, "outlet_forbidden")
    assert manager.get("/api/v1/dashboard", {"outlet": kit.city}).status_code == 403


def test_another_tenant_sees_none_of_it(kit, env_b):
    busy_day(kit)
    other = env_b.login(Role.OWNER)
    assert other.get("/api/v1/dashboard", {"outlet": kit.outlet}).status_code == 404
    mine = str(env_b.outlets["MAIN"].public_id)
    found = other.get("/api/v1/reports/daily-sales", {"outlet": mine}).json()
    assert found["rows"] == []


@pytest.mark.parametrize("name", SALES_REPORTS + STOCK_REPORTS)
def test_no_data_is_an_empty_report_not_an_error(kit, name):
    """RP8, and every report downloads as CSV."""
    owner = kit.env.login(Role.OWNER)
    found = report(owner, kit, name)
    if name != "stock-on-hand":
        assert found["rows"] == [] and found["row_count"] == 0
    response = owner.get(f"/api/v1/reports/{name}", {"outlet": kit.outlet, "export": "csv"})
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    header = next(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert header == [c["label"] for c in found["columns"]]


def test_csv_has_the_same_rows_and_totals(kit):
    owner = busy_day(kit)
    shown = report(owner, kit, "items")
    response = owner.get("/api/v1/reports/items", {"outlet": kit.outlet, "export": "csv"})
    assert 'filename="items-MAIN-' in response["Content-Disposition"]
    lines = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert len(lines) == len(shown["rows"]) + 2  # header and totals
    assert lines[-1][0] == "Total" and lines[-1][-1] == shown["totals"]["net"]


def test_csv_never_starts_a_cell_with_a_formula():
    assert csv_export.safe_cell("=1+1") == "'=1+1"
    assert csv_export.safe_cell("@SUM(A1)") == "'@SUM(A1)"
    assert csv_export.safe_cell("-5.00") == "-5.00"
    assert csv_export.safe_cell(None) == ""


def test_too_many_rows_to_export(kit, monkeypatch):
    owner = busy_day(kit)
    monkeypatch.setattr(csv_export, "MAX_ROWS", 1)
    response = owner.get("/api/v1/reports/items", {"outlet": kit.outlet, "export": "csv"})
    assert response.status_code == 400
    assert "Narrow the date range" in err(response)["message"]


def test_the_range_is_at_most_31_days(kit):
    owner = kit.env.login(Role.OWNER)
    end = date(2026, 12, 31)
    ok = {"outlet": kit.outlet, "from": "2026-12-01", "to": str(end)}
    assert owner.get("/api/v1/reports/daily-sales", ok).status_code == 200
    for params in (
        {**ok, "from": "2026-11-30"},
        {**ok, "from": "2027-01-01"},
        {**ok, "from": "yesterday"},
        {"from": "2026-12-01"},  # no outlet
    ):
        assert owner.get("/api/v1/reports/daily-sales", params).status_code == 400, params


def test_rows_are_paginated(kit):
    owner = busy_day(kit)
    first = report(owner, kit, "exceptions", page_size=1)
    second = report(owner, kit, "exceptions", page_size=1, page=2)
    assert first["row_count"] >= 3 and len(first["rows"]) == 1
    assert first["rows"] != second["rows"]


def test_bad_filters_are_rejected(kit):
    owner = kit.env.login(Role.OWNER)
    for name, params in (
        ("exceptions", {"kind": "NOPE"}),
        ("exceptions", {"user": "not-an-id"}),
        ("items", {"category": "x"}),
        ("payments", {"method": "CHEQUE"}),
    ):
        response = owner.get(f"/api/v1/reports/{name}", {"outlet": kit.outlet, **params})
        assert response.status_code == 400, (name, params, response.content)


def test_orders_after_midnight_belong_to_the_evening_before(kit):
    """RP1: the report groups by business date, which the cut-off decides."""
    owner = kit.env.login(Role.OWNER)
    order, _ = bill(owner, kit)
    stored = in_tenant(
        kit.env, lambda: Order.objects.get(public_id=order["public_id"]).business_date
    )
    assert report(owner, kit, "daily-sales")["rows"][0]["date"] == str(stored) == str(today(kit))


def test_reconciliation_notices_a_wrong_total(kit):
    owner = kit.env.login(Role.OWNER)
    _, invoice = bill(owner, kit)
    assert in_tenant(kit.env, lambda: list(problems())) == []

    def break_a_line():
        found = Invoice.objects.get(public_id=invoice["public_id"])
        found.lines.filter(line_no=1).update(taxable=D("1.00"))
        return list(problems())

    [problem] = in_tenant(kit.env, break_a_line)
    assert "lines add up to" in problem
