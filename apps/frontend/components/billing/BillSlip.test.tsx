import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Invoice } from "@/lib/billing/api";
import { BillSlip } from "./BillSlip";

const invoice = (overrides: Partial<Invoice> = {}): Invoice =>
  ({
    public_id: "i1",
    invoice_no: "DRV/2627/00012",
    issued_at: "2026-12-10T14:05:00Z",
    bill_type: "TAX_INVOICE",
    status: "ISSUED",
    seller: {
      legal_name: "Desi Rasoi Foods LLP",
      brand_name: "Desi Rasoi",
      gstin: "23ABCDE1234F1Z5",
      fssai_no: "11421999000123",
      address: "Vijaynagar",
      city: "Jabalpur",
      pincode: "482002",
      state_code: "23",
      phone: "0761 400 0000",
      email: "",
      logo_url: "",
    },
    outlet_name: "Vijaynagar",
    order_no: 23,
    order_type: "DINE_IN",
    table_code: "T4",
    customer_name: "",
    customer_phone: "",
    cashier_name: "Asha",
    place_of_supply: "23",
    prices_include_tax: false,
    discount_reason: "Regular guest",
    subtotal: "660.00",
    discount_total: "66.00",
    taxable_total: "594.00",
    service_charge: "0.00",
    service_charge_pct: "0.0000",
    round_off: "0.30",
    grand_total: "624.00",
    amount_paid: "0.00",
    amount_credited: "0.00",
    amount_refunded: "0.00",
    amount_due: "624.00",
    payments: [],
    credit_notes: [],
    footer_text: "Thank you, visit again",
    lines: [
      { line_no: 1, name: "Paneer Butter Masala", variant_name: "", modifiers: [], quantity: "2.000", unit_price: "250.00", gross: "500.00", hsn_sac: "996331" },
      { line_no: 2, name: "Butter Naan", variant_name: "", modifiers: [{ id: "m", name: "Extra butter", group: "", delta: "0.00" }], quantity: "4.000", unit_price: "40.00", gross: "160.00", hsn_sac: "996331" },
    ],
    taxes: [
      { component: "CGST", rate: "2.5000", taxable: "594.00", amount: "14.85" },
      { component: "SGST", rate: "2.5000", taxable: "594.00", amount: "14.85" },
    ],
    ...overrides,
  }) as unknown as Invoice;

describe("BillSlip", () => {
  it("shows what a GST bill must show", () => {
    render(<BillSlip invoice={invoice()} paper="80" />);
    const slip = screen.getByTestId("bill-slip");
    expect(slip).toHaveAttribute("data-width", "80");
    for (const text of [
      "Desi Rasoi",
      "Desi Rasoi Foods LLP",
      "GSTIN: 23ABCDE1234F1Z5",
      "FSSAI: 11421999000123",
      "Tax Invoice",
      "No: DRV/2627/00012",
      "Place of supply: 23-Madhya Pradesh",
      "Cashier: Asha",
      "Discount (Regular guest)",
      "-₹66.00",
      "Taxable value",
      "₹594.00",
      "CGST @ 2.5%",
      "SGST @ 2.5%",
      "Round off",
      "₹0.30",
      "₹624.00",
      "Thank you, visit again",
    ]) {
      expect(slip).toHaveTextContent(text);
    }
    expect(slip).toHaveTextContent("+ Extra butter");
    expect(slip).not.toHaveTextContent("DUPLICATE");
    expect(slip).not.toHaveTextContent("HSN/SAC"); // thermal paper leaves it out
  });

  it("says DUPLICATE on a reprint and shows HSN/SAC on A4", () => {
    render(<BillSlip invoice={invoice()} paper="A4" duplicate />);
    const slip = screen.getByTestId("bill-slip");
    expect(slip).toHaveTextContent("DUPLICATE");
    expect(slip).toHaveTextContent("HSN/SAC");
    expect(slip).toHaveTextContent("996331");
  });

  it("titles a composition dealer's bill Bill of Supply with no tax rows", () => {
    render(<BillSlip invoice={invoice({ bill_type: "BILL_OF_SUPPLY", taxes: [] })} paper="58" />);
    const slip = screen.getByTestId("bill-slip");
    expect(slip).toHaveTextContent("Bill of Supply");
    expect(slip).toHaveTextContent("not eligible to collect tax");
    expect(slip).not.toHaveTextContent("Taxable value");
    expect(slip).not.toHaveTextContent("CGST");
  });

  it("marks a voided bill and the optional service charge", () => {
    render(<BillSlip invoice={invoice({ status: "VOIDED", service_charge: "33.00", service_charge_pct: "5.0000" })} paper="80" />);
    const slip = screen.getByTestId("bill-slip");
    expect(slip).toHaveTextContent("*** VOID ***");
    expect(slip).toHaveTextContent("Service charge 5% (optional)");
    expect(slip).toHaveTextContent("₹627.00"); // taxable value includes the service charge
  });
});
