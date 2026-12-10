"use client";

import { useState } from "react";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { useCan } from "@/components/session/SessionProvider";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { Panel } from "@/components/ui/Panel";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import {
  INVOICE_STATUS_LABELS,
  PAYMENT_METHOD_LABELS,
  invoicePaths,
  type Invoice,
  type InvoiceStatus,
  type InvoiceSummary,
  type Payment,
} from "@/lib/billing/api";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { formatDate, formatTime } from "@/lib/format/date";
import { formatINR } from "@/lib/money";
import { BillPaperPicker, PrintBillButton } from "./BillSlip";
import { RefundDialog, ReversePaymentDialog, VoidInvoiceDialog } from "./Corrections";
import { PrintCreditNoteButton } from "./CreditNoteSlip";
import { PaymentDialog } from "./PaymentForm";

const STATUS_FILTERS: { value: string; label: string }[] = [
  { value: "", label: "All bills" },
  { value: "ISSUED,PARTIALLY_PAID", label: "Waiting for payment" },
  { value: "PAID", label: "Paid" },
  { value: "VOIDED", label: "Voided" },
];

export function statusTone(status: InvoiceStatus): "good" | "warn" | "bad" | "neutral" {
  if (status === "PAID") return "good";
  if (status === "VOIDED") return "bad";
  return "warn";
}

/**
 * Bills history (Sprint 4.6): find an issued bill by date, status or number, then
 * reprint it (marked DUPLICATE), take what is still due, reverse a payment, void it or
 * refund it with a credit note. Every action is checked again by the API.
 */
export function BillsHistory() {
  const { outlets, list, outlet, choose } = useOutletChoice("bills.outlet");
  const [day, setDay] = useState("");
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);
  const params: Record<string, string> = outlet ? { outlet: outlet.public_id } : {};
  if (day) params.business_date = day;
  if (status) params.status = status;
  if (search.trim()) params.search = search.trim();
  const bills = useApiData<Page<InvoiceSummary>>(outlet ? invoicePaths.invoices(params) : null);

  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;
  if (bills.error && !bills.data) return <ApiErrorState error={bills.error} />;

  const rows = bills.data?.results ?? [];
  return (
    <>
      <Card className="mb-4">
        <div className="grid items-end gap-3 min-[520px]:grid-cols-2 desktop:grid-cols-4">
          <OutletPicker list={list} outlet={outlet} choose={choose} />
          <TextField label="Business date" type="date" value={day} onChange={(e) => setDay(e.target.value)} />
          <SelectField label="Status" value={status} onChange={(e) => setStatus(e.target.value)} options={STATUS_FILTERS} />
          <TextField label="Bill number" type="search" value={search} placeholder="00123" onChange={(e) => setSearch(e.target.value)} />
        </div>
      </Card>
      <Card className="p-0">
        {!bills.data ? (
          <p className="p-5 text-muted">Loading bills…</p>
        ) : rows.length === 0 ? (
          <EmptyState title="No bills" description="Bills issued at this outlet show up here." />
        ) : (
          <ul className="divide-y divide-line">
            {rows.map((b) => (
              <li key={b.public_id}>
                <button type="button" onClick={() => setOpenId(b.public_id)} className="grid w-full grid-cols-[1fr_auto] items-center gap-3 px-4 py-3 text-left hover:bg-paper tablet:px-5">
                  <span className="min-w-0">
                    <span className="block font-semibold">{b.invoice_no}</span>
                    <span className="block text-xs text-muted">
                      {formatDate(b.business_date)} · {formatTime(b.issued_at)}
                      {b.order_no ? ` · Order #${b.order_no}` : ""}
                      {b.table_code ? ` · Table ${b.table_code}` : ""}
                      {b.cashier_name ? ` · ${b.cashier_name}` : ""}
                    </span>
                  </span>
                  <span className="flex flex-col items-end gap-1">
                    <Badge tone={statusTone(b.status)}>
                      {b.is_complimentary ? "Complimentary" : INVOICE_STATUS_LABELS[b.status]}
                    </Badge>
                    <span className="font-semibold">{formatINR(b.grand_total)}</span>
                    {b.amount_due !== "0.00" && b.status !== "VOIDED" && <span className="text-xs text-orange">due {formatINR(b.amount_due)}</span>}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Panel title="Bill" open={openId !== null} onClose={() => setOpenId(null)}>
        {openId && <BillDetail key={openId} id={openId} onChanged={bills.reload} />}
      </Panel>
    </>
  );
}

type Dialog = { kind: "pay" } | { kind: "void" } | { kind: "refund" } | { kind: "reverse"; payment: Payment } | null;

export function BillDetail({ id, onChanged }: { id: string; onChanged: () => void }) {
  const loaded = useApiData<Invoice>(invoicePaths.invoice(id));
  const canSettle = useCan("billing.settle");
  const [dialog, setDialog] = useState<Dialog>(null);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  if (loaded.error && !loaded.data) return <ApiErrorState error={loaded.error} />;
  const inv = loaded.data;
  if (!inv) return <p className="text-muted">Loading…</p>;

  const refresh = (text?: string) => {
    setDialog(null);
    if (text) setMessage({ tone: "success", text });
    loaded.reload();
    onChanged();
  };
  const live = inv.status !== "VOIDED";
  const hasPayments = inv.payments.some((p) => p.status === "COMPLETED");
  const refundable = live && inv.status !== "ISSUED" && !inv.is_complimentary;

  return (
    <div className="grid gap-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-xl font-bold">{inv.invoice_no}</p>
          <p className="text-muted">
            {formatDate(inv.business_date)} · {formatTime(inv.issued_at)}
            {inv.order_no ? ` · Order #${inv.order_no}` : ""}
            {inv.table_code ? ` · Table ${inv.table_code}` : ""}
          </p>
        </div>
        <Badge tone={statusTone(inv.status)}>{INVOICE_STATUS_LABELS[inv.status]}</Badge>
      </div>
      {inv.is_complimentary && <Notice tone="warning">Complimentary: {inv.comp_reason}</Notice>}
      {inv.void_reason && <Notice tone="warning">Voided: {inv.void_reason}</Notice>}

      <ul className="divide-y divide-line">
        {inv.lines.map((line) => (
          <li key={line.line_no} className="flex justify-between gap-2 py-2">
            <span>
              {Number(line.quantity)} × {line.name}
              {line.variant_name ? ` (${line.variant_name})` : ""}
            </span>
            <span>{formatINR(line.gross)}</span>
          </li>
        ))}
      </ul>
      <dl className="grid grid-cols-[1fr_auto] gap-1 border-t border-line pt-2 text-sm">
        <dt>Total</dt>
        <dd className="text-right font-semibold">{formatINR(inv.grand_total)}</dd>
        <dt>Paid</dt>
        <dd className="text-right">{formatINR(inv.amount_paid)}</dd>
        {inv.amount_credited !== "0.00" && (
          <>
            <dt>Credited</dt>
            <dd className="text-right">{formatINR(inv.amount_credited)}</dd>
          </>
        )}
        {inv.amount_refunded !== "0.00" && (
          <>
            <dt>Refunded</dt>
            <dd className="text-right">{formatINR(inv.amount_refunded)}</dd>
          </>
        )}
        <dt className="font-semibold">Due</dt>
        <dd className="text-right font-semibold">{formatINR(inv.amount_due)}</dd>
      </dl>

      {inv.payments.length > 0 && (
        <section aria-label="Payments">
          <h3 className="mb-2 font-semibold">Payments</h3>
          <ul className="grid gap-2">
            {inv.payments.map((p) => (
              <li key={p.public_id} className="flex items-center justify-between gap-2">
                <span className={p.status === "REVERSED" ? "text-muted line-through" : ""}>
                  {PAYMENT_METHOD_LABELS[p.method]} {formatINR(p.amount)}
                  {p.reference ? ` · ${p.reference}` : ""} · {formatTime(p.received_at)}
                </span>
                {p.status === "REVERSED" ? (
                  <span className="text-xs text-muted">reversed</span>
                ) : (
                  canSettle && (
                    <button type="button" className="shrink-0 rounded-button px-2 text-sm text-red underline hover:bg-red-bg" onClick={() => setDialog({ kind: "reverse", payment: p })}>
                      Reverse
                    </button>
                  )
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {inv.credit_notes.length > 0 && (
        <section aria-label="Credit notes">
          <h3 className="mb-2 font-semibold">Credit notes</h3>
          <ul className="grid gap-2">
            {inv.credit_notes.map((c) => (
              <li key={c.public_id} className="flex items-center justify-between gap-2">
                <span>
                  {c.credit_note_no} · {formatINR(c.total)}
                  {c.refund_method ? ` · paid back by ${PAYMENT_METHOD_LABELS[c.refund_method].toLowerCase()}` : " · no money back"}
                </span>
                <PrintCreditNoteButton creditNoteId={c.public_id} label="Print" />
              </li>
            ))}
          </ul>
        </section>
      )}

      {message && <Notice tone={message.tone}>{message.text}</Notice>}

      {canSettle && (
        <div className="grid gap-2">
          {live && inv.amount_due !== "0.00" && <Button onClick={() => setDialog({ kind: "pay" })}>Take payment · {formatINR(inv.amount_due)}</Button>}
          <BillPaperPicker />
          <PrintBillButton invoiceId={inv.public_id} onError={(text) => setMessage({ tone: "error", text })} />
          {refundable && (
            <Button variant="secondary" onClick={() => setDialog({ kind: "refund" })}>
              Refund (credit note)
            </Button>
          )}
          {live && !hasPayments && inv.credit_notes.length === 0 && (
            <Button variant="danger" onClick={() => setDialog({ kind: "void" })}>
              Void bill
            </Button>
          )}
        </div>
      )}

      <PaymentDialog
        invoiceId={inv.public_id}
        open={dialog?.kind === "pay"}
        onClose={() => refresh()}
        onPaid={() => {
          loaded.reload();
          onChanged();
        }}
      />
      <VoidInvoiceDialog invoice={inv} open={dialog?.kind === "void"} onClose={() => setDialog(null)} onDone={() => refresh("Bill voided.")} />
      <RefundDialog invoice={inv} open={dialog?.kind === "refund"} onClose={() => refresh()} onDone={() => { loaded.reload(); onChanged(); }} />
      {dialog?.kind === "reverse" && (
        <ReversePaymentDialog invoice={inv} payment={dialog.payment} open onClose={() => setDialog(null)} onDone={() => refresh("Payment reversed.")} />
      )}
    </div>
  );
}
