"""Tax test vectors (build plan §10.4). Release-blocking: every vector MUST pass.

Each test names its vector (V1…V10) or edge case (B11, B19, B20). Add a vector here
whenever a billing bug is found, before fixing it.
"""

from __future__ import annotations

import random
from decimal import Decimal

import pytest

from common.errors import ApiError
from common.tax_engine import (
    BillInput,
    BillType,
    Component,
    Discount,
    LineInput,
    Rates,
    Rounding,
    ServiceCharge,
    compute_bill,
)

D = Decimal
GST5 = Rates.of(cgst="2.5", sgst="2.5", igst="5")
GST18 = Rates.of(cgst="9", sgst="9", igst="18")


def line(key: str, qty: str, price: str, rates: Rates = GST5, discount=None) -> LineInput:
    return LineInput(key=key, qty=D(qty), unit_price=D(price), rates=rates, discount=discount)


def taxes(result_line) -> dict[Component, Decimal]:
    return {t.component: t.amount for t in result_line.taxes}


V1_LINES = [line("pbm", "2", "280.00"), line("naan", "4", "40.00")]


def test_v1_exclusive_tax_order_discount_round_off():
    bill = compute_bill(BillInput(lines=V1_LINES, order_discount=Discount.percent(10)))

    pbm, naan = bill.lines
    assert (pbm.gross, pbm.order_discount, pbm.taxable) == (D("560.00"), D("56.00"), D("504.00"))
    assert taxes(pbm) == {Component.CGST: D("12.60"), Component.SGST: D("12.60")}
    assert (naan.gross, naan.order_discount, naan.taxable) == (D("160.00"), D("16.00"), D("144.00"))
    assert taxes(naan) == {Component.CGST: D("3.60"), Component.SGST: D("3.60")}

    assert bill.bill_type == BillType.TAX_INVOICE
    assert bill.gross_total == D("720.00")
    assert bill.discount_total == D("72.00")
    assert bill.taxable_total == D("648.00")
    assert bill.tax_total == D("32.40")
    assert bill.total_before_round == D("680.40")
    assert bill.grand_total == D("680.00")
    assert bill.round_off == D("-0.40")


def test_v1_tax_summary_per_rate():
    bill = compute_bill(BillInput(lines=V1_LINES, order_discount=Discount.percent(10)))
    rows = [(r.component, r.rate, r.taxable, r.amount) for r in bill.tax_summary]
    assert rows == [
        (Component.CGST, D("2.5"), D("648.00"), D("16.20")),
        (Component.SGST, D("2.5"), D("648.00"), D("16.20")),
    ]


def test_v2_inclusive_tax_clean_number():
    bill = compute_bill(BillInput(lines=[line("x", "1", "105.00")], prices_include_tax=True))
    (ln,) = bill.lines
    assert taxes(ln) == {Component.CGST: D("2.50"), Component.SGST: D("2.50")}
    assert ln.taxable == D("100.00")
    assert bill.grand_total == D("105.00")
    assert bill.round_off == D("0.00")


def test_v3_inclusive_tax_awkward_number_totals_the_menu_price():
    bill = compute_bill(BillInput(lines=[line("x", "1", "99.00")], prices_include_tax=True))
    (ln,) = bill.lines
    assert taxes(ln) == {Component.CGST: D("2.36"), Component.SGST: D("2.36")}
    assert ln.taxable == D("94.28")
    assert ln.total == D("99.00")  # the PRD method would give 99.01
    assert bill.total_before_round == D("99.00")
    assert bill.grand_total == D("99.00")


def test_v4_flat_order_discount_leftover_paisa_goes_to_first_largest_line():
    lines = [line(k, "1", "100.00") for k in ("a", "b", "c")]
    bill = compute_bill(BillInput(lines=lines, order_discount=Discount.flat("50.00")))
    assert [ln.order_discount for ln in bill.lines] == [D("16.66"), D("16.67"), D("16.67")]
    assert bill.order_discount_total == D("50.00")


def test_v4_leftover_goes_to_the_largest_line_not_the_first():
    lines = [line("small", "1", "10.00"), line("big", "1", "20.00"), line("mid", "1", "10.00")]
    bill = compute_bill(BillInput(lines=lines, order_discount=Discount.flat("10.00")))
    # 2.50, 5.00, 2.50 exactly - no leftover; now one that leaves a paisa:
    assert sum(ln.order_discount for ln in bill.lines) == D("10.00")
    lines = [line("a", "1", "10.00"), line("b", "1", "20.00"), line("c", "1", "10.00")]
    bill = compute_bill(BillInput(lines=lines, order_discount=Discount.flat("0.10")))
    # 0.025 → 0.03, 0.05, 0.03 = 0.11; the -0.01 goes to "b", the largest
    assert [ln.order_discount for ln in bill.lines] == [D("0.03"), D("0.04"), D("0.03")]


def test_v5_igst_inter_state():
    bill = compute_bill(BillInput(lines=[line("x", "1", "200.00")], inter_state=True))
    (ln,) = bill.lines
    assert taxes(ln) == {Component.IGST: D("10.00")}
    assert bill.grand_total == D("210.00")
    assert [r.component for r in bill.tax_summary] == [Component.IGST]


def test_v6_composition_dealer_bill_of_supply():
    bill = compute_bill(
        BillInput(lines=V1_LINES, order_discount=Discount.percent(10), composition=True)
    )
    assert bill.bill_type == BillType.BILL_OF_SUPPLY
    assert all(ln.taxes == () for ln in bill.lines)
    assert bill.tax_total == D("0.00")
    assert bill.tax_summary == ()
    assert bill.total_before_round == D("648.00")
    assert bill.grand_total == D("648.00")
    assert bill.round_off == D("0.00")


def test_v7_service_charge_taxed_on_top():
    bill = compute_bill(
        BillInput(
            lines=V1_LINES,
            order_discount=Discount.percent(10),
            service_charge=ServiceCharge(pct=D("5"), rates=GST5),
        )
    )
    assert bill.service_charge == D("32.40")
    assert {t.component: t.amount for t in bill.service_charge_taxes} == {
        Component.CGST: D("0.81"),
        Component.SGST: D("0.81"),
    }
    assert bill.tax_total == D("34.02")
    assert bill.total_before_round == D("714.42")
    assert bill.grand_total == D("714.00")
    assert bill.round_off == D("-0.42")
    # The summary includes the service charge in the taxable base of its rate.
    cgst = bill.tax_summary[0]
    assert (cgst.component, cgst.taxable, cgst.amount) == (
        Component.CGST,
        D("680.40"),
        D("17.01"),
    )


def test_v7_service_charge_untaxed_for_composition():
    bill = compute_bill(
        BillInput(
            lines=V1_LINES,
            order_discount=Discount.percent(10),
            composition=True,
            service_charge=ServiceCharge(pct=D("5"), rates=GST5),
        )
    )
    assert bill.service_charge == D("32.40")
    assert bill.service_charge_taxes == ()
    assert bill.total_before_round == D("680.40")


def test_v8_full_discount_complimentary():
    bill = compute_bill(BillInput(lines=V1_LINES, order_discount=Discount.percent(100)))
    assert all(ln.discounted == D("0.00") and ln.tax == D("0.00") for ln in bill.lines)
    assert bill.tax_total == D("0.00")
    assert bill.grand_total == D("0.00")
    assert bill.round_off == D("0.00")


def test_v9_fractional_quantity():
    bill = compute_bill(BillInput(lines=[line("x", "0.500", "360.00")]))
    (ln,) = bill.lines
    assert ln.gross == D("180.00")
    assert taxes(ln) == {Component.CGST: D("4.50"), Component.SGST: D("4.50")}
    assert bill.grand_total == D("189.00")


@pytest.mark.parametrize(
    ("lines", "order_discount", "field"),
    [
        ([line("x", "1", "100.00", discount=Discount.flat("100.01"))], None, "lines[0].discount"),
        ([line("x", "1", "100.00")], Discount.flat("100.01"), "order_discount"),
        ([line("x", "1", "100.00", discount=Discount.percent(101))], None, "lines[0].discount"),
        ([line("x", "1", "100.00", discount=Discount.flat("-1"))], None, "lines[0].discount"),
        ([line("x", "1", "100.00", discount=Discount.flat("1.005"))], None, "lines[0].discount"),
        ([line("x", "1", "100.00")], Discount.percent(-5), "order_discount"),
    ],
)
def test_v10_discount_larger_than_the_line_is_rejected(lines, order_discount, field):
    with pytest.raises(ApiError) as exc:
        compute_bill(BillInput(lines=lines, order_discount=order_discount))
    assert exc.value.code == "validation_error"
    assert field in exc.value.details["field_errors"]


def test_v10_line_discount_then_order_discount_cannot_exceed_what_is_left():
    lines = [line("x", "1", "100.00", discount=Discount.flat("60.00"))]
    with pytest.raises(ApiError):
        compute_bill(BillInput(lines=lines, order_discount=Discount.flat("40.01")))
    bill = compute_bill(BillInput(lines=lines, order_discount=Discount.flat("40.00")))
    assert bill.grand_total == D("0.00")


def test_b11_tiny_non_comp_total_rounds_to_zero():
    bill = compute_bill(BillInput(lines=[line("x", "1", "0.40", rates=Rates())]))
    assert bill.total_before_round == D("0.40")
    assert bill.grand_total == D("0.00")
    assert bill.round_off == D("-0.40")


def test_b19_nothing_to_bill():
    with pytest.raises(ApiError) as exc:
        compute_bill(BillInput(lines=[]))
    assert "lines" in exc.value.details["field_errors"]


def test_b20_inclusive_pricing_with_discount_extracts_tax_after_the_discount():
    # 2 x ₹105 incl. 5%, 10% off → 189.00 paid; tax extracted from 189.00, not 210.00.
    bill = compute_bill(
        BillInput(
            lines=[line("x", "2", "105.00")],
            order_discount=Discount.percent(10),
            prices_include_tax=True,
        )
    )
    (ln,) = bill.lines
    assert ln.discounted == D("189.00")
    assert taxes(ln) == {Component.CGST: D("4.50"), Component.SGST: D("4.50")}
    assert ln.taxable == D("180.00")
    assert bill.grand_total == D("189.00")


def test_b20_inclusive_awkward_discount_still_totals_the_discounted_price():
    # ₹99.00 incl. 5% with ₹7.00 off → 92.00; components 2.19 each, taxable 87.62.
    bill = compute_bill(
        BillInput(
            lines=[line("x", "1", "99.00", discount=Discount.flat("7.00"))],
            prices_include_tax=True,
            rounding=Rounding.NONE,
        )
    )
    (ln,) = bill.lines
    assert taxes(ln) == {Component.CGST: D("2.19"), Component.SGST: D("2.19")}
    assert ln.taxable == D("87.62")
    assert bill.grand_total == D("92.00")


def test_rounding_settings():
    lines = [line("x", "1", "100.24", rates=Rates())]
    assert compute_bill(BillInput(lines=lines, rounding=Rounding.NONE)).grand_total == D("100.24")
    assert compute_bill(BillInput(lines=lines, rounding=Rounding.HALF)).grand_total == D("100.00")
    lines = [line("x", "1", "100.25", rates=Rates())]
    half = compute_bill(BillInput(lines=lines, rounding=Rounding.HALF))
    assert (half.grand_total, half.round_off) == (D("100.50"), D("0.25"))


def test_mixed_rates_and_cess_are_summarised_separately():
    cess_rates = Rates.of(cgst="9", sgst="9", igst="18", cess="1")
    bill = compute_bill(
        BillInput(
            lines=[line("food", "1", "100.00"), line("drink", "1", "200.00", rates=cess_rates)],
            rounding=Rounding.NONE,
        )
    )
    rows = [(r.component, r.rate, r.taxable, r.amount) for r in bill.tax_summary]
    assert rows == [
        (Component.CGST, D("2.5"), D("100.00"), D("2.50")),
        (Component.CGST, D("9"), D("200.00"), D("18.00")),
        (Component.SGST, D("2.5"), D("100.00"), D("2.50")),
        (Component.SGST, D("9"), D("200.00"), D("18.00")),
        (Component.CESS, D("1"), D("200.00"), D("2.00")),
    ]
    assert bill.grand_total == D("343.00")


def test_zero_rated_line_has_no_tax_rows():
    bill = compute_bill(BillInput(lines=[line("water", "2", "20.00", rates=Rates())]))
    assert bill.lines[0].taxes == ()
    assert bill.tax_summary == ()
    assert bill.grand_total == D("40.00")


def test_invalid_quantity_and_price_are_rejected():
    with pytest.raises(ApiError):
        compute_bill(BillInput(lines=[line("x", "0", "10.00")]))
    with pytest.raises(ApiError):
        compute_bill(BillInput(lines=[line("x", "1", "-10.00")]))


def test_floats_never_reach_the_engine():
    with pytest.raises(TypeError):
        Rates.of(cgst=2.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Discount.percent(10.0)  # type: ignore[arg-type]


# --- Invariants over random bills (a seeded stand-in for a property-based test) -------


def _random_bill(rng: random.Random) -> BillInput:
    n = rng.randint(1, 8)
    lines = []
    for i in range(n):
        qty = D(rng.choice(["1", "2", "3", "0.250", "0.500", "1.750", "12"]))
        price = D(rng.randint(0, 250_00)) / 100
        rates = rng.choice([Rates(), GST5, GST18])
        disc = rng.choice(
            [None, Discount.percent(rng.randint(0, 100)), Discount.flat(D(rng.randint(0, 5)))]
        )
        if disc and disc.kind == "FLAT" and disc.value > (price * qty).quantize(D("0.01")):
            disc = None
        lines.append(LineInput(f"l{i}", qty, price, rates, disc))
    return BillInput(
        lines=lines,
        order_discount=rng.choice([None, Discount.percent(rng.randint(0, 100))]),
        prices_include_tax=rng.random() < 0.5,
        composition=rng.random() < 0.1,
        inter_state=rng.random() < 0.2,
        service_charge=rng.choice([None, ServiceCharge(D("5"), GST5)]),
        rounding=rng.choice(list(Rounding)),
    )


@pytest.mark.parametrize("seed", range(300))
def test_invariants_hold_for_random_bills(seed):
    rng = random.Random(seed)  # noqa: S311  # seeded, reproducible test data
    spec = _random_bill(rng)
    bill = compute_bill(spec)
    cents = D("0.01")

    for ln in bill.lines:
        for amount in (
            ln.gross,
            ln.discounted,
            ln.taxable,
            ln.total,
            *[t.amount for t in ln.taxes],
        ):
            assert amount >= 0
            assert amount == amount.quantize(cents)
        assert ln.discounted == ln.gross - ln.line_discount - ln.order_discount
        assert ln.total == ln.taxable + ln.tax
        if spec.prices_include_tax or spec.composition:
            assert ln.total == ln.discounted  # the guest pays exactly the shown price

    if spec.order_discount is not None:
        base = sum(ln.gross - ln.line_discount for ln in bill.lines)
        expected = (base * spec.order_discount.value / 100).quantize(cents, "ROUND_HALF_UP")
        assert bill.order_discount_total == expected

    assert bill.total_before_round == (bill.taxable_total + bill.tax_total + bill.service_charge)
    assert bill.grand_total == bill.total_before_round + bill.round_off
    assert abs(bill.round_off) <= D("0.50")
    assert bill.grand_total >= 0
    assert sum(r.amount for r in bill.tax_summary) == bill.tax_total
