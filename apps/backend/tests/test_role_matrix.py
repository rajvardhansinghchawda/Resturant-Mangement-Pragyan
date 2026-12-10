"""Role matrix (build plan §3 and §5 "Tests"; PRD §8.3).

1. ``PLAN_TABLE`` re-types build plan §3 independently of ``access/catalog.py``: if
   someone edits the catalogue by mistake, this disagrees.
2. Every protected endpoint is called by every role: 403 exactly when the role lacks the
   endpoint's permission, otherwise anything but 403.
3. A guard fails when a tenant route exists that isn't listed in ``ENDPOINTS`` or
   ``PUBLIC_ROUTES``, so new endpoints can't skip this test.
"""

from decimal import Decimal
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.urls import URLPattern, URLResolver, get_resolver
from django_tenants.utils import tenant_context

from apps.shared.identity.models import Role, TenantMembership, User
from apps.tenant.access.catalog import DEFAULT_ROLES, PERMISSIONS
from apps.tenant.access.models import RolePermission
from tests.conftest import PASSWORD, make_member

# One letter per role keeps the table below readable as a grid.
O, A, M, C, K, W, I = "OWNER", "ADMIN", "MANAGER", "CASHIER", "KITCHEN", "WAITER", "INVENTORY"  # noqa: E741
ALL = {O, A, M, C, K, W, I}

# Build plan §3, one line per row of its table (plus audit/dashboard from PRD §8.3).
# "approve" cells are the plain code; "request" cells are "<code>.request".
PLAN_TABLE: dict[str, set[str]] = {
    "orders.view": {O, A, M, C, W},
    "orders.create": {O, A, M, C, W},
    "orders.send_kot": {O, A, M, C, W},
    "kitchen.update_status": {O, A, M, K},
    "kitchen.view": {O, A, M, K, W},
    "orders.mark_served": {O, A, M, C, W},
    "billing.discount.apply": {O, A, M, C},
    "billing.discount.above_limit": {O, A, M},
    "billing.settle": {O, A, M, C},
    "orders.cancel_before_kot": {O, A, M, C, W},
    "orders.cancel_after_kot": {O, A, M},
    "orders.cancel_after_kot.request": {C, W},
    "billing.void": {O, A, M},
    "billing.void.request": {C},
    "billing.complimentary": {O, A, M},
    "billing.complimentary.request": {C},
    "menu.availability": {O, A, M, K},
    "menu.edit": {O, A},
    "menu.view": ALL,
    "inventory.manage": {O, A, I},
    "inventory.view": {O, A, M, K, I},
    "inventory.receive": {O, A, M, I},
    "inventory.wastage.record": {O, A, K, I},
    "inventory.wastage.approve": {O, A, M},
    "inventory.adjust": {O, A, I},
    "inventory.adjust.approve": {O, A, M},
    "cash_session.own": {O, A, M, C},
    "cash_session.manage": {O, A, M},
    "reports.view": {O, A, M},
    "reports.own_session": {O, A, C},
    "reports.inventory": {O, A, M, I},
    "settings.manage": {O, A},
    "users.manage": {O, A},
    "audit.view": {O, A, M},
    "dashboard.view": {O, A, M},
}


def test_catalog_matches_the_plan_table():
    assert set(PLAN_TABLE) == set(PERMISSIONS)
    for code, roles in PLAN_TABLE.items():
        holders = {role for role, perms in DEFAULT_ROLES.items() if code in perms}
        assert holders == roles, (
            f"{code}: catalog gives {sorted(holders)}, plan says {sorted(roles)}"
        )


@pytest.mark.django_db
def test_provisioned_tenant_stores_the_catalog(tenants):
    with tenant_context(tenants["desirasoi"]):
        for role, perms in DEFAULT_ROLES.items():
            stored = set(
                RolePermission.objects.filter(role__code=role).values_list("code", flat=True)
            )
            assert stored == perms, role


@pytest.mark.django_db
def test_sync_roles_repairs_drift(tenants):
    from django.core.management import call_command

    with tenant_context(tenants["desirasoi"]):
        RolePermission.objects.filter(role__code="CASHIER", code="billing.settle").delete()
        RolePermission.objects.create(
            role_id=RolePermission.objects.order_by("id")[0].role_id, code="bogus.x"
        )
    call_command("sync_roles", "--slug", "desirasoi", stdout=open("/dev/null", "w"))  # noqa: SIM115
    with tenant_context(tenants["desirasoi"]):
        assert RolePermission.objects.filter(role__code="CASHIER", code="billing.settle").exists()
        assert not RolePermission.objects.filter(code="bogus.x").exists()


# --- Every endpoint x every role ------------------------------------------------------------


TARGET_EMAIL = "target@desirasoi.test"


def _member_id(env):
    """The person the member endpoints act on: never the one making the request, so
    deactivating them can't log the caller out."""
    user = User.objects.filter(email=TARGET_EMAIL).first() or make_member(
        env.tenant, Role.KITCHEN, TARGET_EMAIL, [env.outlets["MAIN"]]
    )
    return TenantMembership.objects.get(user=user, tenant=env.tenant).public_id


def _main(env):
    return env.outlets["MAIN"].public_id


# --- Sprint 2: set-up and menu ------------------------------------------------------------
# Objects these endpoints act on are created inside the test's transaction (rolled back).


def _t(env, fn):
    """Run fn() in the tenant's schema and come back to public."""
    with tenant_context(env.tenant):
        result = fn()
    connection.set_schema_to_public()  # type: ignore[attr-defined]
    return result


def _area(env):
    from apps.tenant.outlets.models import Area

    return _t(
        env,
        lambda: Area.objects.get_or_create(outlet_id=env.outlets["MAIN"].pk, name="Matrix area")[0],
    )


def _table(env):
    from apps.tenant.outlets.models import RestaurantTable

    return _t(
        env,
        lambda: RestaurantTable.objects.get_or_create(outlet_id=env.outlets["MAIN"].pk, code="MX1")[
            0
        ],
    )


def _station(env):
    from apps.tenant.outlets.models import KitchenStation

    return _t(
        env,
        lambda: KitchenStation.objects.get_or_create(
            outlet_id=env.outlets["MAIN"].pk, name="Matrix bar"
        )[0],
    )


def _settings(env):
    from apps.tenant.restaurant.services import settings_for

    return _t(env, lambda: settings_for(env.outlets["MAIN"]))


def _profile(env):
    from apps.tenant.restaurant.services import get_profile

    return _t(env, get_profile)


def _tax_category(env):
    from apps.tenant.restaurant.models import TaxCategory

    return _t(env, lambda: TaxCategory.objects.get(name="Restaurant service 5%"))


def _tax_rate(env):
    from apps.tenant.restaurant.models import TaxRate

    return _t(env, lambda: TaxRate.objects.filter(category__name="Restaurant service 5%").first())


def _tax_config(env):
    from apps.tenant.restaurant.models import TaxConfiguration

    return _t(env, lambda: TaxConfiguration.objects.get(outlet__isnull=True))


def _series(env):
    from apps.tenant.restaurant.models import InvoiceSeries
    from apps.tenant.restaurant.services import ensure_outlet_setup

    def get():
        ensure_outlet_setup(env.outlets["MAIN"])
        return InvoiceSeries.objects.filter(
            outlet_id=env.outlets["MAIN"].pk, kind="INVOICE"
        ).first()

    return _t(env, get)


def _category(env):
    from apps.tenant.menu.models import MenuCategory

    return _t(env, lambda: MenuCategory.objects.get_or_create(name="Matrix")[0])


def _item(env):
    from apps.tenant.menu.models import MenuCategory, MenuItem
    from apps.tenant.restaurant.models import TaxCategory

    def get():
        category = MenuCategory.objects.get_or_create(name="Matrix")[0]
        return MenuItem.objects.get_or_create(
            short_code="MXI",
            defaults={
                "name": "Matrix item",
                "category": category,
                "base_price": "100.00",
                "tax_category": TaxCategory.objects.get(name="Restaurant service 5%"),
            },
        )[0]

    return _t(env, get)


def _group(env):
    from apps.tenant.menu.models import ModifierGroup, ModifierOption

    def get():
        group, created = ModifierGroup.objects.get_or_create(name="Matrix group")
        if created:
            ModifierOption.objects.create(group=group, name="Plain")
        return group

    return _t(env, get)


S = "settings.manage"
SPRINT2_ENDPOINTS = [
    ("outlets_all", "get", lambda e: "/api/v1/outlets/?include_inactive=true", None, S),
    (
        "outlet_create",
        "post",
        lambda e: "/api/v1/outlets/",
        lambda e: {"code": "MX", "name": "Matrix outlet"},
        S,
    ),
    (
        "outlet_edit",
        "patch",
        lambda e: f"/api/v1/outlets/{_main(e)}/",
        lambda e: {"version": e.outlets["MAIN"].version, "phone": "0761 400 0000"},
        S,
    ),
    ("outlet_settings", "get", lambda e: f"/api/v1/outlets/{_main(e)}/settings/", None, None),
    (
        "outlet_settings_edit",
        "patch",
        lambda e: f"/api/v1/outlets/{_main(e)}/settings/",
        lambda e: {"version": _settings(e).version, "kot_age_amber_min": 9},
        S,
    ),
    ("areas", "get", lambda e: f"/api/v1/areas/?outlet={_main(e)}", None, None),
    (
        "area_create",
        "post",
        lambda e: "/api/v1/areas/",
        lambda e: {"outlet": str(_main(e)), "name": "Rooftop"},
        S,
    ),
    (
        "area_edit",
        "patch",
        lambda e: f"/api/v1/areas/{_area(e).public_id}/",
        lambda e: {"version": _area(e).version, "sort_order": 3},
        S,
    ),
    ("tables", "get", lambda e: f"/api/v1/tables/?outlet={_main(e)}", None, None),
    (
        "table_create",
        "post",
        lambda e: "/api/v1/tables/",
        lambda e: {"outlet": str(_main(e)), "code": "T99"},
        S,
    ),
    (
        "table_edit",
        "patch",
        lambda e: f"/api/v1/tables/{_table(e).public_id}/",
        lambda e: {"version": _table(e).version, "seats": 6},
        S,
    ),
    ("stations", "get", lambda e: f"/api/v1/stations/?outlet={_main(e)}", None, None),
    (
        "station_create",
        "post",
        lambda e: "/api/v1/stations/",
        lambda e: {"outlet": str(_main(e)), "name": "Chaat counter"},
        S,
    ),
    (
        "station_edit",
        "patch",
        lambda e: f"/api/v1/stations/{_station(e).public_id}/",
        lambda e: {"version": _station(e).version, "sort_order": 4},
        S,
    ),
    ("profile", "get", lambda e: "/api/v1/settings/profile/", None, None),
    (
        "profile_edit",
        "patch",
        lambda e: "/api/v1/settings/profile/",
        lambda e: {"version": _profile(e).version, "city": "Jabalpur"},
        S,
    ),
    (
        "tax_verification",
        "post",
        lambda e: "/api/v1/settings/tax-verification",
        lambda e: {"verified": True},
        S,
    ),
    ("tax_configs", "get", lambda e: "/api/v1/settings/tax-configurations/", None, None),
    (
        "tax_config_create",
        "post",
        lambda e: "/api/v1/settings/tax-configurations/",
        lambda e: {
            "outlet": str(_main(e)),
            "registration_type": "REGULAR",
            "effective_from": "2030-04-01",
        },
        S,
    ),
    (
        "tax_config_edit",
        "patch",
        lambda e: f"/api/v1/settings/tax-configurations/{_tax_config(e).public_id}/",
        lambda e: {"prices_include_tax": False},
        S,
    ),
    ("tax_categories", "get", lambda e: "/api/v1/settings/tax-categories/", None, None),
    (
        "tax_category_create",
        "post",
        lambda e: "/api/v1/settings/tax-categories/",
        lambda e: {"name": "Matrix tax"},
        S,
    ),
    (
        "tax_category",
        "get",
        lambda e: f"/api/v1/settings/tax-categories/{_tax_category(e).public_id}/",
        None,
        None,
    ),
    (
        "tax_category_edit",
        "patch",
        lambda e: f"/api/v1/settings/tax-categories/{_tax_category(e).public_id}/",
        lambda e: {"version": _tax_category(e).version, "description": "Checked"},
        S,
    ),
    (
        "tax_rate_create",
        "post",
        lambda e: f"/api/v1/settings/tax-categories/{_tax_category(e).public_id}/rates/",
        lambda e: {
            "cgst": "2.5",
            "sgst": "2.5",
            "igst": "5",
            "effective_from": "2031-04-01",
            "close_previous": True,
        },
        S,
    ),
    (
        "tax_rate_edit",
        "patch",
        lambda e: f"/api/v1/settings/tax-rates/{_tax_rate(e).public_id}/",
        lambda e: {"cess": "0"},
        S,
    ),
    ("invoice_series", "get", lambda e: "/api/v1/settings/invoice-series/", None, S),
    (
        "invoice_series_edit",
        "patch",
        lambda e: f"/api/v1/settings/invoice-series/{_series(e).public_id}/",
        lambda e: {"version": _series(e).version, "prefix": "MXP"},
        S,
    ),
    ("go_live", "get", lambda e: "/api/v1/settings/go-live/", None, S),
    ("menu_categories", "get", lambda e: "/api/v1/menu/categories/", None, "menu.view"),
    (
        "menu_category_create",
        "post",
        lambda e: "/api/v1/menu/categories/",
        lambda e: {"name": "Chaat"},
        "menu.edit",
    ),
    (
        "menu_category",
        "get",
        lambda e: f"/api/v1/menu/categories/{_category(e).public_id}/",
        None,
        "menu.view",
    ),
    (
        "menu_category_edit",
        "patch",
        lambda e: f"/api/v1/menu/categories/{_category(e).public_id}/",
        lambda e: {"version": _category(e).version, "sort_order": 2},
        "menu.edit",
    ),
    ("menu_items", "get", lambda e: "/api/v1/menu/items/", None, "menu.view"),
    (
        "menu_item_create",
        "post",
        lambda e: "/api/v1/menu/items/",
        lambda e: {
            "category": str(_category(e).public_id),
            "name": "Pani Puri",
            "short_code": "PP",
            "base_price": "60.00",
            "tax_category": str(_tax_category(e).public_id),
        },
        "menu.edit",
    ),
    ("menu_item", "get", lambda e: f"/api/v1/menu/items/{_item(e).public_id}/", None, "menu.view"),
    (
        "menu_item_edit",
        "patch",
        lambda e: f"/api/v1/menu/items/{_item(e).public_id}/",
        lambda e: {"version": _item(e).version, "base_price": "110.00"},
        "menu.edit",
    ),
    (
        "menu_item_86",
        "patch",
        lambda e: f"/api/v1/menu/items/{_item(e).public_id}/availability",
        lambda e: {"outlet": str(_main(e)), "is_available": False},
        "menu.availability",
    ),
    (
        "menu_item_outlet",
        "patch",
        lambda e: f"/api/v1/menu/items/{_item(e).public_id}/outlets/{_main(e)}/",
        lambda e: {"price_override": "95.00"},
        "menu.edit",
    ),
    ("menu_groups", "get", lambda e: "/api/v1/menu/modifier-groups/", None, "menu.view"),
    (
        "menu_group_create",
        "post",
        lambda e: "/api/v1/menu/modifier-groups/",
        lambda e: {"name": "Size", "options": [{"name": "Regular"}]},
        "menu.edit",
    ),
    (
        "menu_group",
        "get",
        lambda e: f"/api/v1/menu/modifier-groups/{_group(e).public_id}/",
        None,
        "menu.view",
    ),
    (
        "menu_group_edit",
        "patch",
        lambda e: f"/api/v1/menu/modifier-groups/{_group(e).public_id}/",
        lambda e: {"version": _group(e).version, "sort_order": 1},
        "menu.edit",
    ),
    (
        "menu_import",
        "post",
        lambda e: "/api/v1/menu/import",
        lambda e: {
            "file": SimpleUploadedFile(
                "menu.csv",
                b"category,name,short_code,base_price,tax_category\n"
                b"Chaat,Bhel Puri,BP,70,Restaurant service 5%\n",
                content_type="text/csv",
            ),
            "dry_run": "true",
        },
        "menu.edit",
    ),
    ("pos_menu", "get", lambda e: f"/api/v1/menu/pos-menu/?outlet={_main(e)}", None, "menu.view"),
]
MULTIPART = {"menu_import"}


# --- Sprint 3: orders and kitchen ---------------------------------------------------------


def _matrix_order(env, status="DRAFT", *, table="", hold=False, sent=False):
    """An order in MAIN with one line of the matrix item (made straight in the database:
    the matrix checks who may call an endpoint, not how orders get into a state)."""
    from django.utils import timezone

    from apps.tenant.menu.models import MenuItem
    from apps.tenant.orders.models import KitchenTicket, KitchenTicketLine, Order, OrderItem
    from apps.tenant.outlets.models import KitchenStation, RestaurantTable
    from common.business_date import outlet_business_date

    item_id = _item(env).pk

    def make():
        main = env.outlets["MAIN"]
        item = MenuItem.objects.select_related("tax_category").get(pk=item_id)
        station = KitchenStation.objects.get(outlet_id=main.pk, is_default=True)
        spot = (
            RestaurantTable.objects.get_or_create(outlet_id=main.pk, code=table)[0]
            if table
            else None
        )
        order = Order.objects.create(
            outlet_id=main.pk,
            business_date=outlet_business_date(main),
            order_type="DINE_IN" if spot else "TAKEAWAY",
            table=spot,
            status=status,
            order_no=None if status == "DRAFT" else 901,
            placed_at=None if status == "DRAFT" else timezone.now(),
            is_on_hold=hold,
        )
        ticket = None
        if sent:
            ticket = KitchenTicket.objects.create(
                order=order, outlet_id=main.pk, station=station, kot_no=1
            )
        line = OrderItem.objects.create(
            order=order,
            menu_item=item,
            name_snapshot=item.name,
            short_code_snapshot=item.short_code,
            food_type_snapshot=item.food_type,
            unit_price=item.base_price,
            quantity=1,
            tax_category=item.tax_category,
            station=station,
            kot=ticket,
        )
        if ticket:
            KitchenTicketLine.objects.create(
                ticket=ticket, order_item=line, quantity=1, name_snapshot=item.name
            )
        return order, line, ticket

    return _t(env, make)


def _o(env, *args, **kwargs):
    return _matrix_order(env, *args, **kwargs)[0].public_id


OV = "orders.view"
OC = "orders.create"
SEND = "orders.send_kot"
CANCEL_GATE = ("orders.cancel_before_kot", "orders.cancel_after_kot")
SPRINT3_ENDPOINTS = [
    ("orders", "get", lambda e: "/api/v1/orders/?status=open", None, OV),
    (
        "order_create",
        "post",
        lambda e: "/api/v1/orders/",
        lambda e: {"outlet": str(_main(e)), "order_type": "TAKEAWAY"},
        OC,
    ),
    ("order", "get", lambda e: f"/api/v1/orders/{_o(e)}/", None, OV),
    (
        "order_edit",
        "patch",
        lambda e: f"/api/v1/orders/{_o(e)}/",
        lambda e: {"version": 1, "notes": "matrix"},
        OC,
    ),
    (
        "order_items",
        "post",
        lambda e: f"/api/v1/orders/{_o(e)}/items/",
        lambda e: {"version": 1, "add": [{"menu_item": str(_item(e).public_id)}]},
        OC,
    ),
    (
        "order_item_cancel",
        "post",
        lambda e: "/api/v1/orders/{}/items/{}/cancel".format(
            *(lambda o: (o[0].public_id, o[1].public_id))(_matrix_order(e))
        ),
        lambda e: {},
        CANCEL_GATE,
    ),
    (
        "order_place",
        "post",
        lambda e: f"/api/v1/orders/{_o(e)}/place",
        lambda e: {"version": 1},
        SEND,
    ),
    ("order_send_kot", "post", lambda e: f"/api/v1/orders/{_o(e, 'PLACED')}/send-kot", None, SEND),
    (
        "order_transition",
        "post",
        lambda e: f"/api/v1/orders/{_o(e, 'PLACED')}/transition",
        lambda e: {"to": "ACCEPTED"},
        "kitchen.update_status",
    ),
    (
        "order_cancel",
        "post",
        lambda e: f"/api/v1/orders/{_o(e, 'PLACED')}/cancel",
        lambda e: {"reason": "matrix"},
        CANCEL_GATE,
    ),
    (
        "order_void",
        "post",
        lambda e: f"/api/v1/orders/{_o(e, 'PREPARING', sent=True)}/void",
        lambda e: {"reason": "matrix", "food_made": False},
        "orders.cancel_after_kot",
    ),
    ("order_hold", "post", lambda e: f"/api/v1/orders/{_o(e)}/hold", None, OC),
    ("order_resume", "post", lambda e: f"/api/v1/orders/{_o(e, hold=True)}/resume", None, OC),
    (
        "order_move_table",
        "post",
        lambda e: f"/api/v1/orders/{_o(e, 'PLACED', table='MX1')}/move-table",
        lambda e: {"table": str(_table_code(e, "MX2").public_id)},
        OC,
    ),
    ("floor", "get", lambda e: f"/api/v1/floor/?outlet={_main(e)}", None, OV),
    ("kitchen_tickets", "get", lambda e: "/api/v1/kitchen/tickets/", None, "kitchen.view"),
    (
        "kitchen_ticket_status",
        "post",
        lambda e: (
            f"/api/v1/kitchen/tickets/{_matrix_order(e, 'PLACED', sent=True)[2].public_id}/status"
        ),
        lambda e: {"status": "PREPARING"},
        "kitchen.update_status",
    ),
    (
        "kitchen_ticket_print",
        "post",
        lambda e: (
            f"/api/v1/kitchen/tickets/{_matrix_order(e, 'PLACED', sent=True)[2].public_id}/print"
        ),
        None,
        (SEND, "kitchen.view"),
    ),
]


# --- Sprint 4: billing ---------------------------------------------------------------------


def _invoice(env, drawers=False):
    """An issued invoice for a sent order (through the real service: the snapshot and the
    number are part of what makes an invoice)."""
    from apps.tenant.billing.services import BillOptions, issue_invoice

    if drawers:
        _drawers(env)

    order = _matrix_order(env, "PLACED", sent=True)[0]
    return _t(
        env,
        lambda: issue_invoice(None, order.public_id, BillOptions(), discount_limit_pct=None),
    ).public_id


def _drawers(env):
    """An open cash drawer at MAIN for every role's user, so each role can take money."""
    from django.utils import timezone

    from apps.tenant.billing.models import CashierSession

    def make():
        for user in env.users.values():
            CashierSession.objects.get_or_create(
                outlet_id=env.outlets["MAIN"].pk,
                user_id=user.pk,
                status="OPEN",
                defaults={"opened_at": timezone.now(), "business_date": timezone.localdate()},
            )

    _t(env, make)


def _drawer(env):
    """The cashier's open drawer: the cashier owns it, managers and owners manage it."""
    from apps.tenant.billing.models import CashierSession

    _drawers(env)
    return _t(
        env,
        lambda: CashierSession.objects.get(user_id=env.users[Role.CASHIER].pk, status="OPEN"),
    ).public_id


def _payment(env, drawers=False):
    """(invoice id, payment id): an invoice paid in full in cash in the owner's drawer."""
    from apps.tenant.billing.cash import apply_amounts
    from apps.tenant.billing.models import CashierSession, Invoice, Payment, PaymentAllocation

    invoice_id = _invoice(env)
    _drawers(env)

    def pay():
        invoice = Invoice.objects.get(public_id=invoice_id)
        session = CashierSession.objects.get(user_id=env.users[Role.OWNER].pk, status="OPEN")
        payment = Payment.objects.create(
            outlet=invoice.outlet,
            session=session,
            method="CASH",
            amount=invoice.amount_due,
            business_date=session.business_date,
            received_at=session.opened_at,
        )
        PaymentAllocation.objects.create(payment=payment, invoice=invoice, amount=payment.amount)
        invoice.amount_paid = payment.amount
        apply_amounts(invoice)
        invoice.save()
        return payment.public_id

    return invoice_id, _t(env, pay)


def _credit_note(env):
    from apps.tenant.access.approvals import Approval
    from apps.tenant.billing.corrections import CreditRequest, issue_credit_note

    invoice_id = _invoice(env)
    _drawers(env)

    def credit():
        from apps.tenant.billing.cash import apply_amounts
        from apps.tenant.billing.models import Invoice

        invoice = Invoice.objects.get(public_id=invoice_id)
        invoice.amount_paid = Decimal("1.00")  # partly paid: a credit with no payout
        apply_amounts(invoice)
        invoice.save()
        return issue_credit_note(
            None,
            invoice_id,
            CreditRequest(mode="AMOUNT", amount=Decimal("5.00"), reason="Late"),
            approval=Approval(actor_user_id=0, approver_user_id=None),
        ).public_id

    return _t(env, credit)


BILL = "billing.settle"
VOID = "billing.void"
DRAWER = ("cash_session.own", "cash_session.manage")
SPRINT4_ENDPOINTS: list[tuple[Any, ...]] = [
    (
        "bill_preview",
        "post",
        lambda e: f"/api/v1/orders/{_o(e, 'PLACED', sent=True)}/bill-preview",
        lambda e: {},
        BILL,
    ),
    (
        "invoice_issue",
        "post",
        lambda e: f"/api/v1/orders/{_o(e, 'PLACED', sent=True)}/invoice",
        lambda e: {},
        BILL,
    ),
    ("invoices", "get", lambda e: "/api/v1/invoices/", None, BILL),
    ("invoice", "get", lambda e: f"/api/v1/invoices/{_invoice(e)}/", None, BILL),
    ("invoice_print", "post", lambda e: f"/api/v1/invoices/{_invoice(e)}/print", None, BILL),
    # Sprint 4.3-4.5
    (
        "invoice_payments",
        "post",
        lambda e: f"/api/v1/invoices/{_invoice(e, drawers=True)}/payments",
        lambda e: {"payments": [{"method": "CASH", "amount": "1.00"}]},
        BILL,
    ),
    (
        "payment_reverse",
        "post",
        lambda e: f"/api/v1/payments/{_payment(e)[1]}/reverse",
        lambda e: {"reason": "UPI failed"},
        VOID,
    ),
    (
        "invoice_void",
        "post",
        lambda e: f"/api/v1/invoices/{_invoice(e)}/void",
        lambda e: {"reason": "Wrong table"},
        VOID,
    ),
    (
        "credit_note_preview",
        "post",
        lambda e: f"/api/v1/invoices/{_payment(e)[0]}/credit-note-preview",
        lambda e: {"mode": "FULL", "refund_method": "CASH"},
        BILL,
    ),
    (
        "credit_note_issue",
        "post",
        lambda e: f"/api/v1/invoices/{_payment(e, drawers=True)[0]}/credit-notes",
        lambda e: {"mode": "FULL", "reason": "Cold food", "refund_method": "CASH"},
        VOID,
    ),
    ("credit_notes", "get", lambda e: "/api/v1/credit-notes/", None, BILL),
    ("credit_note", "get", lambda e: f"/api/v1/credit-notes/{_credit_note(e)}/", None, BILL),
    (
        "credit_note_print",
        "post",
        lambda e: f"/api/v1/credit-notes/{_credit_note(e)}/print",
        None,
        BILL,
    ),
    ("cash_sessions", "get", lambda e: "/api/v1/cash-sessions/", None, DRAWER),
    (
        "cash_session_open",
        "post",
        lambda e: "/api/v1/cash-sessions/",
        lambda e: {"outlet": str(_main(e)), "opening_cash": "500.00"},
        DRAWER,
    ),
    (
        "cash_session_current",
        "get",
        lambda e: f"/api/v1/cash-sessions/current?outlet={_main(e)}",
        None,
        DRAWER,
    ),
    ("cash_session", "get", lambda e: f"/api/v1/cash-sessions/{_drawer(e)}/", None, DRAWER),
    (
        "cash_session_movement",
        "post",
        lambda e: f"/api/v1/cash-sessions/{_drawer(e)}/movements",
        lambda e: {"kind": "PAY_IN", "amount": "100.00", "reason": "Change for the day"},
        DRAWER,
    ),
    (
        "cash_session_close",
        "post",
        lambda e: f"/api/v1/cash-sessions/{_drawer(e)}/close",
        lambda e: {"counted_cash": "0.00"},
        DRAWER,
    ),
]


# --- Sprint 5: inventory -------------------------------------------------------------------


def _unit(code):
    from apps.tenant.inventory.models import UnitOfMeasure

    return UnitOfMeasure.objects.get(code=code)


def _ing(env, name="Matrix rice", stocked=True):
    """An ingredient in grams; "Matrix rice" has 1 kg at MAIN at ₹0.10/g (₹100 in all),
    so the small quantities below stay far under the approval limits."""
    from apps.tenant.inventory import services
    from apps.tenant.inventory.models import Ingredient

    def get():
        ingredient, created = Ingredient.objects.get_or_create(
            name=name, defaults={"base_uom": _unit("g"), "category": "Matrix"}
        )
        if created and stocked:
            services.post_opening_stock(
                None,
                env.outlets["MAIN"],
                [services.StockLineInput(ingredient, Decimal("1000"), _unit("g"), Decimal("0.1"))],
            )
        return ingredient

    return _t(env, get)


def _ing_id(env):
    return str(_ing(env).public_id)


def _recipe(env):
    from apps.tenant.inventory.models import Recipe, RecipeIngredient

    ingredient, item = _ing(env), _item(env)

    def get():
        recipe, created = Recipe.objects.get_or_create(
            menu_item_id=item.pk, variant=None, is_active=True
        )
        if created:
            RecipeIngredient.objects.create(
                recipe=recipe, ingredient=ingredient, quantity=10, uom=_unit("g")
            )
        return recipe

    return _t(env, get).public_id


def _unrecipied_item(env):
    from apps.tenant.menu.models import MenuItem

    item = _item(env)
    return _t(
        env,
        lambda: MenuItem.objects.get_or_create(
            short_code="MXR",
            defaults={
                "name": "Matrix rice bowl",
                "category_id": item.category_id,
                "base_price": "90.00",
                "tax_category_id": item.tax_category_id,
            },
        )[0],
    ).public_id


def _option(env):
    group = _group(env)
    return _t(env, lambda: group.options.first()).public_id


def _receipt(env):
    from apps.tenant.inventory import services
    from apps.tenant.inventory.models import GoodsReceipt

    ingredient = _ing(env)

    def get():
        found = GoodsReceipt.objects.filter(supplier_name="Matrix supplier").first()
        return found or services.create_receipt(
            None,
            env.outlets["MAIN"],
            {"supplier_name": "Matrix supplier"},
            [services.StockLineInput(ingredient, Decimal("100"), _unit("g"), Decimal("0.1"))],
        )

    return _t(env, get).public_id


def _count(env, counted=False):
    """The open count at MAIN (rice only); ``counted`` enters 990 g (₹1 short)."""
    from apps.tenant.inventory import services
    from apps.tenant.inventory.models import StockCount

    ingredient = _ing(env)

    def get():
        count = StockCount.objects.filter(
            outlet_id=env.outlets["MAIN"].pk, status="OPEN"
        ).first() or services.start_count(None, env.outlets["MAIN"], ingredients=[ingredient])
        if counted:
            count.lines.update(counted_qty=Decimal("990"))
        return count

    return _t(env, get).public_id


def _stock_line(env, quantity="5"):
    return {"ingredient": _ing_id(env), "quantity": quantity, "uom": "g"}


IV = "inventory.view"
IM = "inventory.manage"
IR = "inventory.receive"
IWASTE = ("inventory.wastage.record", "inventory.wastage.approve")
IADJ = ("inventory.adjust", "inventory.adjust.approve")
INV = "/api/v1/inventory"
SPRINT5_ENDPOINTS: list[tuple[Any, ...]] = [
    ("inv_units", "get", lambda e: f"{INV}/units/", None, IV),
    (
        "inv_unit_add",
        "post",
        lambda e: f"{INV}/units/",
        lambda e: {"code": "sack", "dimension": "MASS", "factor": "25000"},
        IM,
    ),
    ("inv_ingredients", "get", lambda e: f"{INV}/ingredients/", None, IV),
    (
        "inv_ingredient_add",
        "post",
        lambda e: f"{INV}/ingredients/",
        lambda e: {"name": "Matrix salt", "base_uom": "g"},
        IM,
    ),
    ("inv_ingredient", "get", lambda e: f"{INV}/ingredients/{_ing_id(e)}/", None, IV),
    (
        "inv_ingredient_edit",
        "patch",
        lambda e: f"{INV}/ingredients/{_ing_id(e)}/",
        lambda e: {"version": 1, "category": "Grains"},
        IM,
    ),
    (
        "inv_ingredient_levels",
        "put",
        lambda e: f"{INV}/ingredients/{_ing_id(e)}/levels",
        lambda e: {"outlet": str(_main(e)), "reorder_level": "500", "critical_level": "100"},
        IM,
    ),
    ("inv_recipes", "get", lambda e: f"{INV}/recipes/", None, IV),
    (
        "inv_recipe_add",
        "post",
        lambda e: f"{INV}/recipes/",
        lambda e: {"menu_item": str(_unrecipied_item(e)), "lines": [_stock_line(e, "50")]},
        IM,
    ),
    ("inv_recipe", "get", lambda e: f"{INV}/recipes/{_recipe(e)}/", None, IV),
    (
        "inv_recipe_edit",
        "patch",
        lambda e: f"{INV}/recipes/{_recipe(e)}/",
        lambda e: {"version": 1, "notes": "Rinse twice"},
        IM,
    ),
    ("inv_modifier_recipes", "get", lambda e: f"{INV}/modifier-recipes/", None, IV),
    (
        "inv_modifier_recipe",
        "put",
        lambda e: f"{INV}/modifier-recipes/{_option(e)}/",
        lambda e: {"lines": [_stock_line(e, "3")]},
        IM,
    ),
    (
        "inv_recipe_coverage",
        "get",
        lambda e: f"{INV}/recipe-coverage?outlet={_main(e)}",
        None,
        IV,
    ),
    ("inv_stock", "get", lambda e: f"{INV}/stock/?outlet={_main(e)}", None, IV),
    ("inv_stock_summary", "get", lambda e: f"{INV}/stock/summary?outlet={_main(e)}", None, IV),
    ("inv_movements", "get", lambda e: f"{INV}/movements/?outlet={_main(e)}", None, IV),
    (
        "inv_preview",
        "post",
        lambda e: f"{INV}/preview",
        lambda e: {"outlet": str(_main(e)), **_stock_line(e)},
        IV,
    ),
    (
        "inv_opening",
        "post",
        lambda e: f"{INV}/opening-stock",
        lambda e: {
            "outlet": str(_main(e)),
            "lines": [
                {
                    "ingredient": str(_ing(e, "Matrix salt", stocked=False).public_id),
                    "quantity": "2",
                    "uom": "kg",
                    "rate": "20",
                }
            ],
        },
        IR,
    ),
    ("inv_receipts", "get", lambda e: f"{INV}/receipts/", None, IV),
    (
        "inv_receipt_add",
        "post",
        lambda e: f"{INV}/receipts/",
        lambda e: {
            "outlet": str(_main(e)),
            "supplier_name": "Matrix mandi",
            "lines": [{**_stock_line(e, "1"), "uom": "kg", "rate": "90", "gst_pct": "5"}],
        },
        IR,
    ),
    ("inv_receipt", "get", lambda e: f"{INV}/receipts/{_receipt(e)}/", None, IV),
    ("inv_wastage", "get", lambda e: f"{INV}/wastage/", None, IV),
    (
        "inv_wastage_add",
        "post",
        lambda e: f"{INV}/wastage/",
        lambda e: {"outlet": str(_main(e)), **_stock_line(e), "reason": "SPOILED"},
        IWASTE,
    ),
    ("inv_adjustments", "get", lambda e: f"{INV}/adjustments/", None, IV),
    (
        "inv_adjustment_add",
        "post",
        lambda e: f"{INV}/adjustments/",
        lambda e: {
            "outlet": str(_main(e)),
            **_stock_line(e),
            "direction": "OUT",
            "reason": "Spilt",
        },
        IADJ,
    ),
    ("inv_counts", "get", lambda e: f"{INV}/counts/", None, IV),
    (
        "inv_count_start",
        "post",
        lambda e: f"{INV}/counts/",
        lambda e: {"outlet": str(_main(e)), "ingredients": [_ing_id(e)]},
        IADJ,
    ),
    ("inv_count", "get", lambda e: f"{INV}/counts/{_count(e)}/", None, IV),
    (
        "inv_count_entries",
        "post",
        lambda e: f"{INV}/counts/{_count(e)}/entries",
        lambda e: {"entries": [{"ingredient": _ing_id(e), "quantity": "995"}]},
        IADJ,
    ),
    (
        "inv_count_post",
        "post",
        lambda e: f"{INV}/counts/{_count(e, counted=True)}/post",
        lambda e: {},
        IADJ,
    ),
    ("inv_count_cancel", "post", lambda e: f"{INV}/counts/{_count(e)}/cancel", None, IADJ),
]

# --- Sprint 6: dashboard, reports, day-end ----------------------------------------------------

REPORT_PERMISSIONS = {
    "daily-sales": "reports.view",
    "items": "reports.view",
    "categories": "reports.view",
    "order-types": "reports.view",
    "exceptions": "reports.view",
    "tax": "reports.view",
    "payments": "reports.view",
    "cash-sessions": ("reports.view", "reports.own_session"),
    "stock-on-hand": "reports.inventory",
    "stock-movements": "reports.inventory",
    "wastage": "reports.inventory",
    "consumption": "reports.inventory",
    "kitchen-timing": "reports.view",
}


def _today(env):
    from apps.tenant.outlets.models import Outlet
    from common.business_date import outlet_business_date

    return str(_t(env, lambda: outlet_business_date(Outlet.objects.get(code="MAIN"))))


def _closed_day(env):
    """Today, already closed (so it can be printed)."""
    from django.utils import timezone

    from apps.tenant.reports.dayend import summary
    from apps.tenant.reports.models import DayClose

    day = _today(env)
    outlet = env.outlets["MAIN"]
    _t(
        env,
        lambda: DayClose.objects.create(
            outlet=outlet,
            business_date=day,
            closed_at=timezone.now(),
            summary=summary(outlet, day),
        ),
    )
    return day


SPRINT6_ENDPOINTS = [
    (
        "dashboard",
        "get",
        lambda e: f"/api/v1/dashboard?outlet={_main(e)}",
        None,
        "dashboard.view",
    ),
    *(
        (
            f"report_{slug}",
            "get",
            lambda e, slug=slug: f"/api/v1/reports/{slug}?outlet={_main(e)}",
            None,
            permission,
        )
        for slug, permission in REPORT_PERMISSIONS.items()
    ),
    ("day_end", "get", lambda e: f"/api/v1/day-end?outlet={_main(e)}", None, "reports.view"),
    (
        "day_end_close",
        "post",
        lambda e: "/api/v1/day-end/close",
        lambda e: {"outlet": str(_main(e)), "business_date": _today(e)},
        "cash_session.manage",
    ),
    (
        "day_end_print",
        "post",
        lambda e: "/api/v1/day-end/print",
        lambda e: {"outlet": str(_main(e)), "business_date": _closed_day(e)},
        "reports.view",
    ),
]

# Endpoints that need an Idempotency-Key header (build plan §6.2).
IDEMPOTENT = {
    "day_end_close",
    "order_item_cancel",
    "order_place",
    "order_send_kot",
    "order_cancel",
    "order_void",
    "invoice_issue",
    "invoice_payments",
    "payment_reverse",
    "invoice_void",
    "credit_note_issue",
    "cash_session_open",
    "cash_session_movement",
    "cash_session_close",
    "inv_opening",
    "inv_receipt_add",
    "inv_wastage_add",
    "inv_adjustment_add",
    "inv_count_post",
}
# Roles holding "<code>.request" pass the permission check and are then asked for a PIN.
APPROVAL = {"order_void", "payment_reverse", "invoice_void", "credit_note_issue"}


def _table_code(env, code):
    from apps.tenant.outlets.models import RestaurantTable

    return _t(
        env,
        lambda: RestaurantTable.objects.get_or_create(outlet_id=env.outlets["MAIN"].pk, code=code)[
            0
        ],
    )


# (name, method, path(env), body(env), permission or None = any active member)
ENDPOINTS = [
    ("me", "get", lambda e: "/api/v1/auth/me", None, None),
    ("outlets", "get", lambda e: "/api/v1/outlets/", None, None),
    ("outlet", "get", lambda e: f"/api/v1/outlets/{_main(e)}/", None, None),
    (
        "approvers",
        "get",
        lambda e: f"/api/v1/approvals/approvers?permission=billing.void&outlet={_main(e)}",
        None,
        None,
    ),
    (
        "pin",
        "put",
        lambda e: "/api/v1/auth/pin",
        lambda e: {"current_password": PASSWORD, "pin": "4321"},
        None,
    ),
    ("members", "get", lambda e: "/api/v1/members/", None, "users.manage"),
    (
        "member_add",
        "post",
        lambda e: "/api/v1/members/",
        lambda e: {
            "email": "new.person@desirasoi.test",
            "full_name": "New Person",
            "role": "CASHIER",
            "outlet_ids": [str(_main(e))],
        },
        "users.manage",
    ),
    ("member", "get", lambda e: f"/api/v1/members/{_member_id(e)}/", None, "users.manage"),
    (
        "member_edit",
        "patch",
        lambda e: f"/api/v1/members/{_member_id(e)}/",
        lambda e: {"role": "WAITER"},
        "users.manage",
    ),
    (
        "member_deactivate",
        "post",
        lambda e: f"/api/v1/members/{_member_id(e)}/deactivate",
        None,
        "users.manage",
    ),
    (
        "member_reactivate",
        "post",
        lambda e: f"/api/v1/members/{_member_id(e)}/reactivate",
        None,
        "users.manage",
    ),
    ("audit", "get", lambda e: "/api/v1/audit/events/", None, "audit.view"),
    *SPRINT2_ENDPOINTS,
    *SPRINT3_ENDPOINTS,
    *SPRINT4_ENDPOINTS,
    *SPRINT5_ENDPOINTS,
    *SPRINT6_ENDPOINTS,
]

# Tenant routes that are open without a membership, or tested elsewhere (test_auth.py).
PUBLIC_ROUTES = {
    "api/v1/auth/csrf",
    "api/v1/auth/login",
    "api/v1/auth/logout",
    "api/v1/auth/password/reset",
    "api/v1/auth/password/reset/confirm",
    "api/v1/auth/password/change",
    "api/v1/tenant/context",
    "api/v1/schema/",
    "api/v1/docs/",
    "^api/",
}
COVERED_ROUTES = {
    "api/v1/auth/me",
    "api/v1/dashboard",
    "api/v1/day-end",
    "api/v1/day-end/close",
    "api/v1/day-end/print",
    *(f"api/v1/reports/{slug}" for slug in REPORT_PERMISSIONS),
    "api/v1/outlets/",
    "api/v1/outlets/<uuid:public_id>/",
    "api/v1/approvals/approvers",
    "api/v1/auth/pin",
    "api/v1/members/",
    "api/v1/members/<uuid:public_id>/",
    "api/v1/members/<uuid:public_id>/deactivate",
    "api/v1/members/<uuid:public_id>/reactivate",
    "api/v1/audit/events/",
    *(
        f"api/v1/{r}"
        for r in [
            "outlets/<uuid:public_id>/settings/",
            "areas/",
            "areas/<uuid:public_id>/",
            "tables/",
            "tables/<uuid:public_id>/",
            "stations/",
            "stations/<uuid:public_id>/",
            "settings/profile/",
            "settings/tax-verification",
            "settings/tax-configurations/",
            "settings/tax-configurations/<uuid:public_id>/",
            "settings/tax-categories/",
            "settings/tax-categories/<uuid:public_id>/",
            "settings/tax-categories/<uuid:public_id>/rates/",
            "settings/tax-rates/<uuid:public_id>/",
            "settings/invoice-series/",
            "settings/invoice-series/<uuid:public_id>/",
            "settings/go-live/",
            "menu/categories/",
            "menu/categories/<uuid:public_id>/",
            "menu/items/",
            "menu/items/<uuid:public_id>/",
            "menu/items/<uuid:public_id>/availability",
            "menu/items/<uuid:public_id>/outlets/<uuid:outlet_id>/",
            "menu/modifier-groups/",
            "menu/modifier-groups/<uuid:public_id>/",
            "menu/import",
            "menu/pos-menu/",
            "orders/",
            "orders/<uuid:public_id>/",
            "orders/<uuid:public_id>/items/",
            "orders/<uuid:public_id>/items/<uuid:item_id>/cancel",
            "orders/<uuid:public_id>/place",
            "orders/<uuid:public_id>/send-kot",
            "orders/<uuid:public_id>/transition",
            "orders/<uuid:public_id>/cancel",
            "orders/<uuid:public_id>/void",
            "orders/<uuid:public_id>/hold",
            "orders/<uuid:public_id>/resume",
            "orders/<uuid:public_id>/move-table",
            "floor/",
            "kitchen/tickets/",
            "kitchen/tickets/<uuid:public_id>/status",
            "kitchen/tickets/<uuid:public_id>/print",
            "orders/<uuid:public_id>/bill-preview",
            "orders/<uuid:public_id>/invoice",
            "invoices/",
            "invoices/<uuid:public_id>/",
            "invoices/<uuid:public_id>/print",
            "invoices/<uuid:public_id>/payments",
            "payments/<uuid:public_id>/reverse",
            "invoices/<uuid:public_id>/void",
            "invoices/<uuid:public_id>/credit-note-preview",
            "invoices/<uuid:public_id>/credit-notes",
            "credit-notes/",
            "credit-notes/<uuid:public_id>/",
            "credit-notes/<uuid:public_id>/print",
            "cash-sessions/",
            "cash-sessions/current",
            "cash-sessions/<uuid:public_id>/",
            "cash-sessions/<uuid:public_id>/movements",
            "cash-sessions/<uuid:public_id>/close",
        ]
    ),
    *(
        f"api/v1/inventory/{r}"
        for r in [
            "units/",
            "ingredients/",
            "ingredients/<uuid:public_id>/",
            "ingredients/<uuid:public_id>/levels",
            "recipes/",
            "recipes/<uuid:public_id>/",
            "modifier-recipes/",
            "modifier-recipes/<uuid:public_id>/",
            "recipe-coverage",
            "stock/",
            "stock/summary",
            "movements/",
            "preview",
            "opening-stock",
            "receipts/",
            "receipts/<uuid:public_id>/",
            "wastage/",
            "adjustments/",
            "counts/",
            "counts/<uuid:public_id>/",
            "counts/<uuid:public_id>/entries",
            "counts/<uuid:public_id>/post",
            "counts/<uuid:public_id>/cancel",
        ]
    ),
}


def _routes(patterns, prefix=""):
    for p in patterns:
        if isinstance(p, URLResolver):
            yield from _routes(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            yield prefix + str(p.pattern)


def test_every_tenant_route_is_in_the_matrix():
    routes = set(_routes(get_resolver("config.urls_tenant").url_patterns))
    unlisted = routes - PUBLIC_ROUTES - COVERED_ROUTES
    assert unlisted == set(), f"Add these routes to ENDPOINTS in test_role_matrix.py: {unlisted}"


@pytest.mark.django_db
@pytest.mark.parametrize("role", sorted(ALL))
@pytest.mark.parametrize(
    ("name", "method", "path", "body", "permission"), ENDPOINTS, ids=[e[0] for e in ENDPOINTS]
)
def test_endpoint_permissions_per_role(env_a, role, name, method, path, body, permission):
    client = env_a.login(role)
    if name == "member_reactivate":
        TenantMembership.objects.filter(public_id=_member_id(env_a)).update(status="SUSPENDED")
    fmt = "multipart" if name in MULTIPART else "json"
    extra = {"HTTP_IDEMPOTENCY_KEY": f"matrix-{name}-{role}"[:64]} if name in IDEMPOTENT else {}
    response = getattr(client, method)(
        path(env_a), body(env_a) if body else None, format=fmt, **extra
    )
    # A tuple means "any one of these codes"; a refusal names the first.
    codes = (permission,) if isinstance(permission, str) else permission
    allowed = codes is None or any(role in PLAN_TABLE[c] for c in codes)
    if name in APPROVAL and role in PLAN_TABLE[f"{codes[0]}.request"]:
        assert response.status_code == 403, (role, name, response.status_code)
        assert response.json()["error"]["code"] == "approval_required", (role, name)
    elif allowed:
        assert response.status_code != 403, (role, name, response.content)
        assert response.status_code < 400, (role, name, response.content)
    else:
        assert response.status_code == 403, (role, name, response.status_code)
        assert response.json()["error"] == {
            **response.json()["error"],
            "code": "permission_denied",
            "details": {"permission": codes[0]},
        }
