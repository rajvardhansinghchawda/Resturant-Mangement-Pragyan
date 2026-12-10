"use client";

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { formatQty } from "@/components/kitchen/KotSlip";
import { Button } from "@/components/ui/Button";
import { isApiError } from "@/lib/api/errors";
import {
  PAYMENT_METHOD_LABELS,
  placeOfSupply,
  printCreditNote,
  type CreditNote,
  type CreditNotePrint,
  type PaymentMethod,
} from "@/lib/billing/api";
import { formatDate, formatTime } from "@/lib/format/date";
import { addMoney, formatINR } from "@/lib/money";
import { useBillPaper, type BillPaper } from "./BillSlip";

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
 * A credit note as printed (build plan §10.7): the seller as on the original bill, the
 * credit note's own number and date, the original invoice's number and date, what is
 * refunded with the GST reversed per component, and how the money went back.
 */
export function CreditNoteSlip({ note, paper, duplicate = false }: { note: CreditNote; paper: BillPaper; duplicate?: boolean }) {
  const seller = note.seller;
  const brand = seller.brand_name || seller.legal_name;
  const tax: [string, string][] = [
    ["CGST", note.cgst_total],
    ["SGST", note.sgst_total],
    ["IGST", note.igst_total],
    ["Cess", note.cess_total],
  ];
  return (
    <div className="bill-print" data-width={paper} data-testid="credit-note-slip">
      {duplicate && <div style={{ textAlign: "center", fontWeight: 800 }}>DUPLICATE</div>}
      <div style={{ textAlign: "center", fontWeight: 800, fontSize: "1.25em" }}>{brand}</div>
      {seller.legal_name && seller.legal_name !== brand && <div style={{ textAlign: "center" }}>{seller.legal_name}</div>}
      <div style={{ textAlign: "center" }}>{note.outlet_name}</div>
      {seller.address && <div style={{ textAlign: "center" }}>{seller.address}</div>}
      {seller.gstin && <div style={{ textAlign: "center" }}>GSTIN: {seller.gstin}</div>}
      <hr />
      <div style={{ textAlign: "center", fontWeight: 800 }}>Credit Note</div>
      <Line label={`No: ${note.credit_note_no}`} value={formatDate(note.issued_at)} />
      <Line label={`Against: ${note.invoice_no}`} value={formatDate(note.invoice_date)} />
      <div>Time: {formatTime(note.issued_at)}</div>
      {note.place_of_supply && <div>Place of supply: {placeOfSupply(note.place_of_supply)}</div>}
      {note.customer_name && <div>Customer: {note.customer_name}</div>}
      <div>Reason: {note.reason}</div>
      <hr />
      {note.lines.map((line, i) => (
        <div key={i} style={row}>
          <span style={{ flex: 1, overflowWrap: "anywhere" }}>
            {line.name}
            {Number(line.quantity) ? ` × ${formatQty(line.quantity)}` : ""}
          </span>
          <span style={right}>{formatINR(line.total, { symbol: false })}</span>
        </div>
      ))}
      <hr />
      <Line label="Taxable value" value={formatINR(addMoney(note.taxable_total, note.service_charge))} />
      {tax
        .filter(([, amount]) => amount !== "0.00")
        .map(([label, amount]) => (
          <Line key={label} label={`${label} reversed`} value={formatINR(amount)} />
        ))}
      {note.round_off !== "0.00" && <Line label="Round off" value={formatINR(note.round_off)} />}
      <div style={{ ...row, fontWeight: 800, fontSize: "1.3em", borderTop: "1px dashed #000", marginTop: "1mm", paddingTop: "1mm" }}>
        <span>REFUND</span>
        <span style={right}>{formatINR(note.total)}</span>
      </div>
      {note.refund_paid !== "0.00" ? (
        <div>Paid back by {PAYMENT_METHOD_LABELS[note.refund_method as PaymentMethod] ?? note.refund_method}</div>
      ) : (
        <div>Adjusted against the amount due</div>
      )}
    </div>
  );
}

/** Print a credit note; the second and later prints say DUPLICATE and are audited. */
export function PrintCreditNoteButton({ creditNoteId, label = "Print credit note" }: { creditNoteId: string; label?: string }) {
  const paper = useBillPaper();
  const [printed, setPrinted] = useState<CreditNotePrint | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
          setError(null);
          try {
            setPrinted(await printCreditNote(creditNoteId));
          } catch (err) {
            if (!isApiError(err)) throw err;
            setError(err.message);
          } finally {
            setBusy(false);
          }
        }}
      >
        {label}
      </Button>
      {error && <span className="text-sm text-red">{error}</span>}
      {printed && createPortal(<CreditNoteSlip note={printed} paper={paper} duplicate={printed.duplicate} />, document.body)}
    </>
  );
}
