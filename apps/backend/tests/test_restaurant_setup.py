"""Restaurant set-up (build plan Sprint 2 tasks 2.1-2.4, §7 edge cases S1-S10, §16)."""

from datetime import UTC, date, datetime, time
from decimal import Decimal

import pytest

from apps.tenant.audit.models import TenantAuditEvent
from apps.tenant.outlets import guards
from apps.tenant.outlets.models import KitchenStation, Outlet, RestaurantTable
from apps.tenant.restaurant import services
from apps.tenant.restaurant.models import (
    TEMPLATE_NOTE,
    InvoiceSeries,
    OutletSettings,
    RegistrationType,
    TaxCategory,
    TaxConfiguration,
    TaxRate,
)
from tests.conftest import in_tenant

pytestmark = pytest.mark.django_db


def _events(env, action):
    return in_tenant(env, lambda: list(TenantAuditEvent.objects.filter(action=action)))


def _cgst(category, day):
    rate = services.rate_for(category, day)
    assert rate is not None
    return rate.cgst


def _config(outlet, day):
    config = services.tax_configuration_for(outlet, day)
    assert config is not None
    return config


# --- What every tenant starts with ---------------------------------------------------------


def test_new_tenant_has_its_setup_defaults(in_a):
    profile = services.get_profile()
    assert profile.currency == "INR" and profile.timezone == "Asia/Kolkata"
    config = TaxConfiguration.objects.get(outlet__isnull=True)
    assert config.registration_type == RegistrationType.REGULAR
    assert config.prices_include_tax is False
    templates = TaxCategory.objects.filter(is_template=True)
    assert templates.count() == 3
    assert all(t.description == TEMPLATE_NOTE for t in templates)
    five = TaxCategory.objects.get(name="Restaurant service 5%")
    assert _cgst(five, date(2026, 12, 9)) == Decimal("2.5")

    main = Outlet.objects.get(code="MAIN")
    settings = OutletSettings.objects.get(outlet=main)
    # build plan §16
    assert settings.rounding == "1.00"
    assert settings.service_charge_enabled is False
    assert (settings.cashier_discount_limit_pct, settings.manager_discount_limit_pct) == (
        Decimal("10"),
        Decimal("30"),
    )
    assert settings.cashier_cancel_window_min == 5
    assert settings.consumption_trigger == "PLACED"
    assert settings.negative_stock_policy == "ALLOW_WITH_ALERT"
    assert settings.wastage_approval_value == Decimal("500.00")
    assert settings.cash_variance_approval == Decimal("100.00")
    assert (settings.kot_age_amber_min, settings.kot_age_red_min) == (10, 20)
    assert settings.kitchen_display_enabled and not settings.auto_print_kot
    assert settings.low_stock_digest_time == time(22, 30)
    assert settings.payment_methods == ["CASH", "UPI", "CARD", "OTHER"]
    assert main.business_day_cutoff == time(4, 0)
    assert KitchenStation.objects.get(outlet=main, is_default=True).name == "Kitchen"
    assert InvoiceSeries.objects.filter(outlet=main, kind="INVOICE").exists()


# --- Profile and GSTIN (SET-01, S8) ---------------------------------------------------------


def _profile_patch(env, client, **fields):
    version = in_tenant(env, lambda: services.get_profile().version)
    return client.patch("/api/v1/settings/profile/", {"version": version, **fields}, format="json")


def test_profile_gstin_must_match_the_state(env_a):
    owner = env_a.login("OWNER")
    bad = _profile_patch(env_a, owner, gstin="27ABCDE1234F1Z5", state_code="23")
    assert bad.status_code == 400
    assert "gstin" in bad.json()["error"]["details"]["field_errors"]
    good = _profile_patch(env_a, owner, gstin="23abcde1234f1z5", state_code="23")
    assert good.status_code == 200, good.content
    assert good.json()["gstin"] == "23ABCDE1234F1Z5"  # normalised


def test_profile_rejects_bad_fssai_and_colour(env_a):
    owner = env_a.login("OWNER")
    response = _profile_patch(env_a, owner, fssai_no="123", brand_color="red")
    errors = response.json()["error"]["details"]["field_errors"]
    assert set(errors) == {"fssai_no", "brand_color"}


def test_profile_stale_version_is_409(env_a):
    owner = env_a.login("OWNER")
    assert _profile_patch(env_a, owner, city="Jabalpur").status_code == 200
    stale = owner.patch("/api/v1/settings/profile/", {"version": 1, "city": "X"}, format="json")
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "concurrent_update"


def test_profile_change_is_audited_and_clears_its_placeholder(env_a):
    from apps.tenant.restaurant.models import RestaurantProfile

    in_tenant(
        env_a,
        lambda: RestaurantProfile.objects.update(placeholder_fields=["gstin", "fssai_no"]),
    )
    owner = env_a.login("OWNER")
    response = _profile_patch(env_a, owner, gstin="23ABCDE1234F1Z5", state_code="23")
    assert response.json()["placeholder_fields"] == ["fssai_no"]
    [event] = _events(env_a, "settings.profile_updated")
    assert event.data["after"]["gstin"] == "23ABCDE1234F1Z5"
    assert event.data["before"]["gstin"] == ""


def test_login_page_branding_comes_from_the_profile(env_a):
    owner = env_a.login("OWNER")
    response = _profile_patch(
        env_a, owner, brand_name="Desi Rasoi Kitchen", brand_color="#B5452C", city="Jabalpur"
    )
    assert response.status_code == 200, response.content
    context = env_a.client().get("/api/v1/tenant/context").json()  # anonymous, like the login page
    assert context["tenant"]["slug"] == env_a.tenant.slug
    assert context["tenant"]["name"] == env_a.tenant.name  # the account name stays as it is
    branding = context["branding"]
    assert branding["name"] == "Desi Rasoi Kitchen"
    assert branding["initial"] == "D"
    assert branding["accent_color"] == "#B5452C"
    assert branding["subtitle"] == "Jabalpur"  # two outlets: the city alone
    assert branding["time_zone"] == "Asia/Kolkata"


# --- Tax (SET-04, S1, S2)---------------------------------------------------------------


def _five(env):
    return in_tenant(env, lambda: TaxCategory.objects.get(name="Restaurant service 5%"))


def test_overlapping_rate_is_refused_and_names_the_period(env_a):
    owner = env_a.login("OWNER")
    category = _five(env_a)
    response = owner.post(
        f"/api/v1/settings/tax-categories/{category.public_id}/rates/",
        {"cgst": "9", "sgst": "9", "igst": "18", "effective_from": "2027-04-01"},
        format="json",
    )
    assert response.status_code == 400
    message = response.json()["error"]["details"]["field_errors"]["effective_from"][0]
    assert "from 1 Jul 2017 (open-ended)" in message


def test_close_previous_starts_a_new_rate_on_its_date(env_a):
    owner = env_a.login("OWNER")
    category = _five(env_a)
    response = owner.post(
        f"/api/v1/settings/tax-categories/{category.public_id}/rates/",
        {
            "cgst": "9",
            "sgst": "9",
            "igst": "18",
            "effective_from": "2027-04-01",
            "close_previous": True,
        },
        format="json",
    )
    assert response.status_code == 201, response.content

    def check():
        category.refresh_from_db()
        # S1: the old rate up to 31 March, the new one from 1 April
        assert _cgst(category, date(2027, 3, 31)) == Decimal("2.5")
        assert _cgst(category, date(2027, 4, 1)) == Decimal("9")
        old = TaxRate.objects.get(category=category, effective_from=date(2017, 7, 1))
        assert old.effective_to == date(2027, 3, 31)
        assert category.is_template is False  # someone has edited it

    in_tenant(env_a, check)


def test_any_tax_change_clears_tax_verified(env_a):
    owner = env_a.login("OWNER")
    assert owner.post(
        "/api/v1/settings/tax-verification", {"verified": True}, format="json"
    ).json()["tax_verified"]
    category = _five(env_a)
    owner.patch(
        f"/api/v1/settings/tax-categories/{category.public_id}/",
        {"version": category.version, "hsn_sac": "996332"},
        format="json",
    )
    assert owner.get("/api/v1/settings/profile/").json()["tax_verified"] is False
    assert _events(env_a, "settings.tax_verification_cleared")


def test_outlet_tax_configuration_overrides_the_default(env_a):
    owner = env_a.login("OWNER")
    response = owner.post(
        "/api/v1/settings/tax-configurations/",
        {
            "outlet": str(env_a.outlets["CITY"].public_id),
            "registration_type": "COMPOSITION",
            "effective_from": "2026-01-01",
        },
        format="json",
    )
    assert response.status_code == 201, response.content
    assert response.json()["document_title"] == "Bill of Supply"

    def check():
        city, main = Outlet.objects.get(code="CITY"), Outlet.objects.get(code="MAIN")
        day = date(2026, 12, 9)
        assert _config(city, day).registration_type == "COMPOSITION"
        assert _config(main, day).registration_type == "REGULAR"
        assert _config(city, date(2025, 12, 31)).outlet_id is None

    in_tenant(env_a, check)


def test_tax_dates_must_be_in_order(env_a):
    owner = env_a.login("OWNER")
    response = owner.post(
        "/api/v1/settings/tax-configurations/",
        {
            "outlet": str(env_a.outlets["CITY"].public_id),
            "registration_type": "REGULAR",
            "effective_from": "2026-05-01",
            "effective_to": "2026-04-01",
        },
        format="json",
    )
    assert response.status_code == 400


def test_tax_category_in_use_cannot_be_deactivated(in_a):
    from apps.tenant.menu.models import MenuCategory, MenuItem

    five = TaxCategory.objects.get(name="Restaurant service 5%")
    MenuItem.objects.create(
        category=MenuCategory.objects.create(name="Mains"),
        name="Dal",
        short_code="DAL",
        base_price=Decimal("150"),
        tax_category=five,
    )
    with pytest.raises(Exception) as exc:
        services.update_tax_category(None, five.public_id, five.version, {"is_active": False})
    assert "Active menu items use this tax category" in str(exc.value)


# --- Invoice numbering (§10.2, S3, S4) -------------------------------------------------------


def test_numbers_are_sequential_and_formatted(in_a):
    main = Outlet.objects.get(code="MAIN")
    at = datetime(2026, 12, 9, 12, tzinfo=UTC)
    first = services.allocate_number(main, "INVOICE", at)
    second = services.allocate_number(main, "INVOICE", at)
    assert first.text == "MAIN/2627/00001"
    assert second.text == "MAIN/2627/00002"
    credit = services.allocate_number(main, "CREDIT_NOTE", at)
    assert credit.text == "MAINC/2627/00001"


def test_financial_year_comes_from_issue_time_in_the_outlet_zone(in_a):
    """S4: 31 Mar 23:30 IST is still 2026-27... and 1 Apr 00:30 IST starts 2027-28 with a
    new series that keeps the prefix."""
    main = Outlet.objects.get(code="MAIN")
    series = services.ensure_series(main, "INVOICE", "2026-27")
    series.prefix = "DRV"
    series.save()
    before = services.allocate_number(main, "INVOICE", datetime(2027, 3, 31, 18, 0, tzinfo=UTC))
    after = services.allocate_number(main, "INVOICE", datetime(2027, 3, 31, 19, 0, tzinfo=UTC))
    assert before.text == "DRV/2627/00001"  # 23:30 IST
    assert after.text == "DRV/2728/00001"  # 00:30 IST next day


def test_prefix_locks_after_the_first_number(env_a):
    owner = env_a.login("OWNER")
    rows = owner.get("/api/v1/settings/invoice-series/").json()["results"]
    invoice = next(
        r
        for r in rows
        if r["kind"] == "INVOICE" and r["outlet"] == str(env_a.outlets["MAIN"].public_id)
    )
    ok = owner.patch(
        f"/api/v1/settings/invoice-series/{invoice['public_id']}/",
        {"version": invoice["version"], "prefix": "drv"},
        format="json",
    )
    assert ok.status_code == 200 and ok.json()["next_document_number"].startswith("DRV/")
    in_tenant(env_a, lambda: services.allocate_number(Outlet.objects.get(code="MAIN"), "INVOICE"))
    locked = owner.patch(
        f"/api/v1/settings/invoice-series/{invoice['public_id']}/",
        {"version": ok.json()["version"], "prefix": "NEW"},
        format="json",
    )
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "invalid_transition"


# --- Outlet settings (SET-05, SET-06) ---------------------------------------------------------


def test_outlet_settings_validation_and_audit(env_a):
    owner = env_a.login("OWNER")
    url = f"/api/v1/outlets/{env_a.outlets['MAIN'].public_id}/settings/"
    current = owner.get(url).json()
    bad = owner.patch(
        url,
        {
            "version": current["version"],
            "cashier_discount_limit_pct": "40",
            "kot_age_amber_min": 25,
        },
        format="json",
    )
    assert set(bad.json()["error"]["details"]["field_errors"]) == {
        "cashier_discount_limit_pct",
        "kot_age_amber_min",
    }
    good = owner.patch(
        url,
        {
            "version": current["version"],
            "service_charge_enabled": True,
            "service_charge_pct": "5",
            "payment_methods": ["UPI", "CASH"],
        },
        format="json",
    )
    assert good.status_code == 200, good.content
    assert good.json()["payment_methods"] == ["CASH", "UPI"]  # canonical order
    [event] = _events(env_a, "settings.outlet_settings_updated")
    assert event.data["after"]["service_charge_enabled"] is True


def test_manager_reads_only_their_outlets_settings(env_a):
    manager = env_a.login("MANAGER")  # assigned to MAIN only
    assert (
        manager.get(f"/api/v1/outlets/{env_a.outlets['MAIN'].public_id}/settings/").status_code
        == 200
    )
    other = manager.get(f"/api/v1/outlets/{env_a.outlets['CITY'].public_id}/settings/")
    assert other.status_code == 403
    assert other.json()["error"]["code"] == "outlet_forbidden"


# --- Outlets (SET-02, S5, S10) ---------------------------------------------------------------


def test_new_outlet_gets_settings_station_and_series(env_a):
    owner = env_a.login("OWNER")
    response = owner.post(
        "/api/v1/outlets/",
        {"code": "nap", "name": "Napier Town", "state_code": "23", "gstin": "23ABCDE1234F1Z5"},
        format="json",
    )
    assert response.status_code == 201, response.content
    assert response.json()["code"] == "NAP"

    def check():
        outlet = Outlet.objects.get(code="NAP")
        assert OutletSettings.objects.filter(outlet=outlet).exists()
        assert KitchenStation.objects.filter(outlet=outlet, is_default=True).exists()
        assert InvoiceSeries.objects.filter(outlet=outlet).count() == 2

    in_tenant(env_a, check)


def test_outlet_gstin_state_is_checked(env_a):
    owner = env_a.login("OWNER")
    response = owner.post(
        "/api/v1/outlets/",
        {"code": "PUN", "name": "Pune", "state_code": "27", "gstin": "23ABCDE1234F1Z5"},
        format="json",
    )
    assert response.status_code == 400


def test_cutoff_change_warns_it_only_affects_new_records(env_a):
    owner = env_a.login("OWNER")
    main = env_a.outlets["MAIN"]
    response = owner.patch(
        f"/api/v1/outlets/{main.public_id}/",
        {"version": main.version, "business_day_cutoff": "05:00"},
        format="json",
    )
    assert response.status_code == 200
    assert "from now on" in response.json()["warnings"][0]


def test_outlet_with_open_orders_cannot_be_deactivated(env_a):
    """S5, through the guard Sprint 3's orders app will register."""
    owner = env_a.login("OWNER")
    city = env_a.outlets["CITY"]

    def blocker(outlet):
        return "2 orders are still open" if outlet.code == "CITY" else None

    guards.register("outlet", blocker)
    try:
        response = owner.patch(
            f"/api/v1/outlets/{city.public_id}/",
            {"version": city.version, "is_active": False},
            format="json",
        )
    finally:
        guards.unregister("outlet", blocker)
    assert response.status_code == 409
    assert response.json()["error"]["details"]["reasons"] == ["2 orders are still open"]

    ok = owner.patch(
        f"/api/v1/outlets/{city.public_id}/",
        {"version": city.version, "is_active": False},
        format="json",
    )
    assert ok.status_code == 200
    assert _events(env_a, "outlet.deactivated")


def test_last_active_outlet_cannot_be_deactivated(in_a):
    from apps.tenant.outlets import services as outlet_services

    Outlet.objects.filter(code="CITY").update(is_active=False)
    main = Outlet.objects.get(code="MAIN")
    with pytest.raises(Exception) as exc:
        outlet_services.update_outlet(None, main.public_id, main.version, {"is_active": False})
    assert "at least one active outlet" in str(exc.value)


# --- Tables and stations (SET-03, S6, S7) ----------------------------------------------------


def test_table_codes_are_unique_per_outlet_until_removed(env_a):
    owner = env_a.login("OWNER")
    main = str(env_a.outlets["MAIN"].public_id)
    first = owner.post("/api/v1/tables/", {"outlet": main, "code": "T1"}, format="json")
    assert first.status_code == 201
    dup = owner.post("/api/v1/tables/", {"outlet": main, "code": "t1"}, format="json")
    assert dup.status_code == 400
    other_outlet = owner.post(
        "/api/v1/tables/",
        {"outlet": str(env_a.outlets["CITY"].public_id), "code": "T1"},
        format="json",
    )
    assert other_outlet.status_code == 201
    removed = owner.patch(
        f"/api/v1/tables/{first.json()['public_id']}/",
        {"version": first.json()["version"], "is_active": False},
        format="json",
    )
    assert removed.status_code == 200
    again = owner.post("/api/v1/tables/", {"outlet": main, "code": "T1"}, format="json")
    assert again.status_code == 201
    # soft delete: the old row is still there
    assert in_tenant(env_a, lambda: RestaurantTable.objects.filter(code="T1").count()) == 3


def test_occupied_table_cannot_be_removed(env_a):
    owner = env_a.login("OWNER")
    table = owner.post(
        "/api/v1/tables/",
        {"outlet": str(env_a.outlets["MAIN"].public_id), "code": "T5"},
        format="json",
    ).json()

    def occupied(t):
        return "it has an open order" if t.code == "T5" else None

    guards.register("table", occupied)
    try:
        response = owner.patch(
            f"/api/v1/tables/{table['public_id']}/",
            {"version": table["version"], "is_active": False},
            format="json",
        )
    finally:
        guards.unregister("table", occupied)
    assert response.status_code == 409


def test_waiter_sees_tables_but_cannot_add_them(env_a):
    waiter = env_a.login("WAITER")
    assert waiter.get("/api/v1/tables/").status_code == 200
    assert (
        waiter.post(
            "/api/v1/tables/",
            {"outlet": str(env_a.outlets["MAIN"].public_id), "code": "W1"},
            format="json",
        ).status_code
        == 403
    )


def test_default_station_rules(env_a):
    owner = env_a.login("OWNER")
    main = str(env_a.outlets["MAIN"].public_id)
    stations = owner.get(f"/api/v1/stations/?outlet={main}").json()["results"]
    kitchen = next(s for s in stations if s["is_default"])
    cannot = owner.patch(
        f"/api/v1/stations/{kitchen['public_id']}/",
        {"version": kitchen["version"], "is_active": False},
        format="json",
    )
    assert cannot.status_code == 409  # S7: the default can't be removed

    bar = owner.post(
        "/api/v1/stations/", {"outlet": main, "name": "Bar", "is_default": True}, format="json"
    ).json()
    assert bar["is_default"] is True
    stations = owner.get(f"/api/v1/stations/?outlet={main}").json()["results"]
    assert [s["name"] for s in stations if s["is_default"]] == ["Bar"]


def test_removing_a_station_sends_its_items_to_the_default(env_a):
    from apps.tenant.menu.models import MenuCategory, MenuItem, OutletMenuItem

    owner = env_a.login("OWNER")
    main = env_a.outlets["MAIN"]
    tandoor = owner.post(
        "/api/v1/stations/", {"outlet": str(main.public_id), "name": "Tandoor"}, format="json"
    ).json()

    def make_item():
        item = MenuItem.objects.create(
            category=MenuCategory.objects.create(name="Breads"),
            name="Naan",
            short_code="BN",
            base_price=Decimal("45"),
            tax_category=TaxCategory.objects.get(name="Restaurant service 5%"),
        )
        OutletMenuItem.objects.create(
            outlet=main, item=item, station=KitchenStation.objects.get(name="Tandoor")
        )

    in_tenant(env_a, make_item)
    response = owner.patch(
        f"/api/v1/stations/{tandoor['public_id']}/",
        {"version": tandoor["version"], "is_active": False},
        format="json",
    )
    assert response.status_code == 200
    assert (
        in_tenant(env_a, lambda: OutletMenuItem.objects.get(item__short_code="BN").station_id)
        is None
    )
    [event] = _events(env_a, "outlet.station_updated")
    assert event.data["items_moved_to_default"] == 1


# --- Go-live checklist (SET-09, §15) ---------------------------------------------------------


def test_go_live_is_blocked_until_everything_is_done(env_a):
    from apps.tenant.access.services import set_pin
    from apps.tenant.menu.models import MenuCategory, MenuItem

    owner = env_a.login("OWNER")
    first = owner.get("/api/v1/settings/go-live/").json()
    assert first["ready"] is False
    failing = {c["code"] for c in first["checks"] if not c["ok"]}
    assert {"business_details", "gstin", "fssai", "tax_verified", "menu"} <= failing

    _profile_patch(
        env_a,
        owner,
        legal_name="Desi Rasoi Foods Pvt Ltd",
        address="Vijaynagar",
        state_code="23",
        phone="0761 400 0000",
        gstin="23ABCDE1234F1Z5",
        fssai_no="11223344556677",
    )
    owner.post("/api/v1/settings/tax-verification", {"verified": True}, format="json")

    def finish():
        MenuItem.objects.create(
            category=MenuCategory.objects.create(name="Mains"),
            name="Dal",
            short_code="DAL",
            base_price=Decimal("150"),
            tax_category=TaxCategory.objects.get(name="Restaurant service 5%"),
        )
        set_pin(None, env_a.users["OWNER"].pk, "2468")

    in_tenant(env_a, finish)
    final = owner.get("/api/v1/settings/go-live/").json()
    assert final["ready"] is True, final
    # tables are advisory: dine-in isn't required to go live
    assert {c["code"] for c in final["checks"] if not c["ok"]} <= {"tables"}
