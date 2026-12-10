"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { formatQty } from "@/components/kitchen/KotSlip";
import { Button } from "@/components/ui/Button";
import { isApiError } from "@/lib/api/errors";
import { PAYMENT_METHOD_LABELS, formatRate, placeOfSupply, printInvoice, type Invoice, type InvoicePrint } from "@/lib/billing/api";
import { formatDate, formatTime } from "@/lib/format/date";
import { addMoney, formatINR } from "@/lib/money";
import { TYPE_LABELS } from "@/lib/orders/api";

export type BillPaper = "58" | "80" | "A4";
const PAPER_KEY = "bill.paper";
const PAPER_EVENT = "bill-paper";

/** The paper this device prints bills on (a per-device choice, kept in localStorage). */
export function readBillPaper(): BillPaper {
  if (typeof window === "undefined") return "80";
  const stored = window.localStorage.getItem(PAPER_KEY);
  return stored === "58" || stored === "A4" ? stored : "80";
}

export function writeBillPaper(paper: BillPaper): void {
  window.localStorage.setItem(PAPER_KEY, paper);
  window.dispatchEvent(new Event(PAPER_EVENT));
}

function subscribe(onChange: () => void) {
  window.addEventListener(PAPER_EVENT, onChange);
  return () => window.removeEventListener(PAPER_EVENT, onChange);
}

export function useBillPaper(): BillPaper {
  return useSyncExternalStore(subscribe, readBillPaper, () => "80");
}

const row = { display: "flex", justifyContent: "space-between", gap: "2mm" } as const;
const right = { textAlign: "right", whiteSpace: "nowrap" } as const;

function Line({ label, value, bold }: { label: string; value: string; bold?: boolean }) {
  return (
    <div style={{ ...row, fontWeight: bold ? 800 : undefined }}>
      <span>{label}</span>
      <span style={right}>{value}</span>
    </div>
  );
}

/**
 * One bill as printed (build plan §10.9 "Bill must show"): seller's names, address,
 * GSTIN and FSSAI number; "Tax Invoice" or "Bill of Supply"; invoice number, date and
 * time, place of supply, table or order type, cashier; each line with quantity, rate and
 * amount (HSN/SAC on A4); subtotal, discount, taxable value, each tax per rate, service
 * charge, round-off and the total. Reprints say DUPLICATE; a voided bill says VOID.
 *
 * Long item names wrap; quantity and amount stay right-aligned (B18).
 */
export function BillSlip({ invoice, paper, duplicate = false }: { invoice: Invoice; paper: BillPaper; duplicate?: boolean }) {
  const seller = invoice.seller;
  const a4 = paper === "A4";
  const where = invoice.table_code
    ? `Table ${invoice.table_code}`
    : (TYPE_LABELS[invoice.order_type as keyof typeof TYPE_LABELS] ?? invoice.order_type);
  const title = invoice.bill_type === "BILL_OF_SUPPLY" ? "Bill of Supply" : "Tax Invoice";
  const brand = seller.brand_name || seller.legal_name;
  return (
    <div className="bill-print" data-width={paper} data-testid="bill-slip">
      {duplicate && <div style={{ textAlign: "center", fontWeight: 800 }}>DUPLICATE</div>}
      {invoice.status === "VOIDED" && <div style={{ textAlign: "center", fontSize: "1.4em", fontWeight: 800 }}>*** VOID ***</div>}
      {invoice.is_complimentary && <div style={{ textAlign: "center", fontWeight: 800 }}>COMPLIMENTARY</div>}
      <div style={{ textAlign: "center", fontWeight: 800, fontSize: "1.25em" }}>{brand}</div>
      {seller.legal_name && seller.legal_name !== brand && <div style={{ textAlign: "center" }}>{seller.legal_name}</div>}
      <div style={{ textAlign: "center" }}>{invoice.outlet_name}</div>
      {seller.address && <div style={{ textAlign: "center" }}>{seller.address}</div>}
      {(seller.city || seller.pincode) && (
        <div style={{ textAlign: "center" }}>{[seller.city, seller.pincode].filter(Boolean).join(" - ")}</div>
      )}
      {seller.phone && <div style={{ textAlign: "center" }}>Ph: {seller.phone}</div>}
      {seller.gstin && <div style={{ textAlign: "center" }}>GSTIN: {seller.gstin}</div>}
      {seller.fssai_no && <div style={{ textAlign: "center" }}>FSSAI: {seller.fssai_no}</div>}
      <hr />
      <div style={{ textAlign: "center", fontWeight: 800 }}>{title}</div>
      <Line label={`No: ${invoice.invoice_no}`} value={formatDate(invoice.issued_at)} />
      <Line label={where + (invoice.order_no ? ` · Order #${invoice.order_no}` : "")} value={formatTime(invoice.issued_at)} />
      {invoice.place_of_supply && <div>Place of supply: {placeOfSupply(invoice.place_of_supply)}</div>}
      {invoice.cashier_name && <div>Cashier: {invoice.cashier_name}</div>}
      {invoice.customer_name && (
        <div>
          Customer: {invoice.customer_name}
          {invoice.customer_phone ? ` (${invoice.customer_phone})` : ""}
        </div>
      )}
      <hr />
      <div style={{ ...row, fontWeight: 700 }}>
        <span style={{ flex: 1 }}>Item</span>
        {a4 && <span style={{ width: "18mm" }}>HSN/SAC</span>}
        <span style={{ ...right, width: a4 ? "14mm" : "9mm" }}>Qty</span>
        {a4 && <span style={{ ...right, width: "22mm" }}>Rate</span>}
        <span style={{ ...right, width: a4 ? "26mm" : "17mm" }}>Amount</span>
      </div>
      {invoice.lines.map((line) => (
        <div key={line.line_no} style={{ marginBottom: "1mm" }}>
          <div style={row}>
            <span style={{ flex: 1, overflowWrap: "anywhere" }}>
              {line.name}
              {line.variant_name ? ` (${line.variant_name})` : ""}
              {!a4 && Number(line.quantity) !== 1 ? ` @ ${formatINR(line.unit_price, { symbol: false })}` : ""}
            </span>
            {a4 && <span style={{ width: "18mm" }}>{line.hsn_sac}</span>}
            <span style={{ ...right, width: a4 ? "14mm" : "9mm" }}>{formatQty(line.quantity)}</span>
            {a4 && <span style={{ ...right, width: "22mm" }}>{formatINR(line.unit_price, { symbol: false })}</span>}
            <span style={{ ...right, width: a4 ? "26mm" : "17mm" }}>{formatINR(line.gross, { symbol: false })}</span>
          </div>
          {line.modifiers.map((m) => (
            <div key={m.id}>&nbsp;&nbsp;+ {m.name}</div>
          ))}
        </div>
      ))}
      <hr />
      <Line label="Subtotal" value={formatINR(invoice.subtotal)} />
      {invoice.discount_total !== "0.00" && (
        <Line label={`Discount${invoice.discount_reason ? ` (${invoice.discount_reason})` : ""}`} value={`-${formatINR(invoice.discount_total)}`} />
      )}
      {invoice.service_charge !== "0.00" && (
        <Line label={`Service charge ${formatRate(invoice.service_charge_pct)}% (optional)`} value={formatINR(invoice.service_charge)} />
      )}
      {invoice.bill_type === "TAX_INVOICE" && (
        <Line label="Taxable value" value={formatINR(addMoney(invoice.taxable_total, invoice.service_charge))} />
      )}
      {invoice.taxes.map((tax) => (
        <Line key={`${tax.component}-${tax.rate}`} label={`${tax.component} @ ${formatRate(tax.rate)}%`} value={formatINR(tax.amount)} />
      ))}
      {invoice.round_off !== "0.00" && <Line label="Round off" value={formatINR(invoice.round_off)} />}
      <div style={{ ...row, fontWeight: 800, fontSize: "1.3em", borderTop: "1px dashed #000", marginTop: "1mm", paddingTop: "1mm" }}>
        <span>TOTAL</span>
        <span style={right}>{formatINR(invoice.grand_total)}</span>
      </div>
      {invoice.prices_include_tax && invoice.bill_type === "TAX_INVOICE" && <div>Prices include GST.</div>}
      {invoice.bill_type === "BILL_OF_SUPPLY" && <div>Composition taxable person, not eligible to collect tax on supplies.</div>}
      {invoice.payments
        .filter((p) => p.status === "COMPLETED")
        .map((p) => (
          <div key={p.public_id}>
            <Line label={`Paid by ${PAYMENT_METHOD_LABELS[p.method]}`} value={formatINR(p.amount)} />
            {p.tendered && p.change !== "0.00" && (
              <Line label={`  Tendered ${formatINR(p.tendered)}, change`} value={formatINR(p.change)} />
            )}
          </div>
        ))}
      {invoice.amount_credited !== "0.00" && <Line label="Refunded (credit notes)" value={formatINR(invoice.amount_credited)} />}
      {invoice.amount_due !== "0.00" && invoice.amount_due !== invoice.grand_total && <Line label="Balance due" value={formatINR(invoice.amount_due)} />}
      {invoice.footer_text && (
        <>
          <hr />
          <div style={{ textAlign: "center" }}>{invoice.footer_text}</div>
        </>
      )}
    </div>
  );
}

/**
 * "Print bill": counts the print on the server (a reprint is audited and says
 * DUPLICATE), then opens the browser print dialog with only the bill on the page. A
 * cancelled print dialog changes nothing (B17).
 */
export function PrintBillButton({
  invoiceId,
  label = "Print bill",
  onError,
}: {
  invoiceId: string;
  label?: string;
  onError?: (message: string) => void;
}) {
  const paper = useBillPaper();
  const [printed, setPrinted] = useState<InvoicePrint | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!printed) return;
    const done = () => setPrinted(null);
    window.addEventListener("afterprint", done, { once: true });
    window.print();
    return () => window.removeEventListener("afterprint", done);
  }, [printed]);

  return (
    <>
      <Button
        block={false}
        variant="secondary"
        busy={busy}
        busyLabel="Printing…"
        onClick={async () => {
          setBusy(true);
          try {
            setPrinted(await printInvoice(invoiceId));
          } catch (err) {
            if (!isApiError(err)) throw err;
            onError?.(err.message);
          } finally {
            setBusy(false);
          }
        }}
      >
        {label}
      </Button>
      {printed && createPortal(<BillSlip invoice={printed} paper={paper} duplicate={printed.duplicate} />, document.body)}
    </>
  );
}

/** Choose 58 mm, 80 mm or A4 for this device. */
export function BillPaperPicker() {
  const paper = useBillPaper();
  return (
    <div role="radiogroup" aria-label="Bill paper" className="flex gap-2 text-sm">
      {(["58", "80", "A4"] as const).map((p) => (
        <button
          key={p}
          type="button"
          role="radio"
          aria-checked={paper === p}
          onClick={() => writeBillPaper(p)}
          className={["rounded-full px-3 py-1", paper === p ? "bg-green text-white" : "bg-white ring-1 ring-line"].join(" ")}
        >
          {p === "A4" ? "A4" : `${p} mm`}
        </button>
      ))}
    </div>
  );
}
