"use client";

import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Notice";
import { Panel } from "@/components/ui/Panel";
import { TextField } from "@/components/ui/TextField";
import { isApiError } from "@/lib/api/errors";
import {
  LARGE_BILL_WARNING,
  PAYMENT_METHOD_LABELS,
  changeFor,
  invoicePaths,
  moneyInput,
  openDrawer,
  payInvoice,
  remainingAfter,
  type Invoice,
  type PaymentMethod,
  type PaymentResult,
  type Tender,
} from "@/lib/billing/api";
import { useApiData } from "@/lib/data/useApiData";
import { newIdempotencyKey } from "@/lib/idempotency";
import { formatINR, parseMoney, toMoneyString } from "@/lib/money";
import type { OutletSettings } from "@/lib/settings/api";

type Row = { method: PaymentMethod; amount: string; tendered: string; reference: string };

const ALL_METHODS: PaymentMethod[] = ["CASH", "UPI", "CARD", "OTHER"];

/**
 * Take payment for a bill (build plan §10.6, task 4.6).
 *
 * - One tender, or several for a split bill; each new row starts at what is still due (B9).
 * - Cash: type what the guest handed over and the change shows large (B10). Only cash may
 *   be more than the bill.
 * - "Take ₹X" carries one Idempotency-Key until it succeeds, so a double tap or a retry
 *   records the payments once (B3).
 * - Money goes into the cashier's open drawer. If there is none, the form asks for the
 *   opening cash, opens it, and takes the payment in one go (C3).
 */
export function PaymentForm({ invoice, onPaid }: { invoice: Invoice; onPaid: (result: PaymentResult) => void }) {
  const settings = useApiData<OutletSettings>(`/outlets/${invoice.outlet}/settings/`);
  const methods = (settings.data?.payment_methods as PaymentMethod[] | undefined) ?? ALL_METHODS;
  const [key, setKey] = useState(newIdempotencyKey);
  const [rows, setRows] = useState<Row[]>([{ method: "CASH", amount: invoice.amount_due, tendered: "", reference: "" }]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string; fields: Record<string, string[]> } | null>(null);
  const [needsDrawer, setNeedsDrawer] = useState(false);
  const [opening, setOpening] = useState("0");
  const [paid, setPaid] = useState<PaymentResult | null>(null);

  const due = invoice.amount_due;
  const left = remainingAfter(due, rows.map((r) => r.amount));
  const typed = rows.reduce((sum, r) => sum + parseMoney(moneyInput(r.amount) ?? "0"), 0n);
  const overBy = typed - parseMoney(due);
  const cashRow = rows.findIndex((r) => r.method === "CASH");
  const nonCashOver = overBy > 0n && rows.some((r, i) => r.method !== "CASH" && i === rows.length - 1);
  const large = parseMoney(invoice.grand_total) >= parseMoney(LARGE_BILL_WARNING);

  const update = (index: number, patch: Partial<Row>) => setRows(rows.map((r, i) => (i === index ? { ...r, ...patch } : r)));

  function tenders(): Tender[] | null {
    const list: Tender[] = [];
    for (const row of rows) {
      const amount = moneyInput(row.amount);
      if (!amount || Number(amount) === 0) return null;
      const tender: Tender = { method: row.method, amount, reference: row.reference.trim(), note: "" };
      if (row.method === "CASH" && moneyInput(row.tendered)) tender.tendered = moneyInput(row.tendered);
      list.push(tender);
    }
    return list;
  }

  async function submit() {
    const list = tenders();
    if (!list) {
      setError({ message: "Enter an amount for every payment.", fields: {} });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (needsDrawer) {
        const amount = moneyInput(opening);
        if (!amount) {
          setError({ message: "Enter the cash in the drawer now (0 is fine).", fields: {} });
          return;
        }
        await openDrawer({ outlet: invoice.outlet, opening_cash: amount }, newIdempotencyKey());
        setNeedsDrawer(false);
      }
      const result = await payInvoice(invoice.public_id, { payments: list }, key);
      setPaid(result);
      setKey(newIdempotencyKey());
      onPaid(result);
    } catch (err) {
      if (!isApiError(err)) throw err;
      if (err.code === "session_not_open") setNeedsDrawer(true);
      setError({ message: err.message, fields: err.fieldErrors });
    } finally {
      setBusy(false);
    }
  }

  if (paid) {
    const change = paid.change;
    return (
      <div className="grid gap-3">
        <Notice tone="success">
          {paid.invoice.status === "PAID"
            ? `Bill ${paid.invoice.invoice_no} is paid.`
            : `Taken. ${formatINR(paid.invoice.amount_due)} is still due on ${paid.invoice.invoice_no}.`}
        </Notice>
        {change !== "0.00" && (
          <p className="rounded-card bg-mint px-4 py-3 text-center text-2xl font-bold text-green" data-testid="change">
            Give back {formatINR(change)}
          </p>
        )}
      </div>
    );
  }

  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <p className="flex justify-between text-lg font-bold">
        <span>Due</span>
        <span>{formatINR(due)}</span>
      </p>
      {large && <Notice tone="warning">This bill is {formatINR(invoice.grand_total)}. Check the amount before taking payment.</Notice>}
      {rows.map((row, index) => (
        <fieldset key={index} className="grid gap-3 rounded-card border border-line p-3">
          <legend className="px-1 font-semibold">{rows.length > 1 ? `Payment ${index + 1}` : "Payment"}</legend>
          <div role="radiogroup" aria-label={`Method ${index + 1}`} className="flex flex-wrap gap-2">
            {methods.map((m) => (
              <button
                key={m}
                type="button"
                role="radio"
                aria-checked={row.method === m}
                onClick={() => update(index, { method: m, tendered: m === "CASH" ? row.tendered : "" })}
                className={["rounded-full px-4 py-2 font-medium", row.method === m ? "bg-green text-white" : "bg-white ring-1 ring-line"].join(" ")}
              >
                {PAYMENT_METHOD_LABELS[m]}
              </button>
            ))}
          </div>
          <div className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-2">
            <TextField
              label="Amount"
              inputMode="decimal"
              value={row.amount}
              errors={error?.fields[`payments[${index}].amount`]}
              onChange={(e) => update(index, { amount: e.target.value.replace(/[^\d.]/g, "") })}
            />
            {row.method === "CASH" ? (
              <TextField
                label="Cash handed over"
                inputMode="decimal"
                value={row.tendered}
                placeholder={row.amount}
                errors={error?.fields[`payments[${index}].tendered`]}
                onChange={(e) => update(index, { tendered: e.target.value.replace(/[^\d.]/g, "") })}
              />
            ) : (
              <TextField
                label={row.method === "CARD" ? "Card last 4 (optional)" : "Reference (optional)"}
                value={row.reference}
                maxLength={60}
                onChange={(e) => update(index, { reference: e.target.value })}
              />
            )}
          </div>
          {row.method === "CASH" && changeFor(row.amount, row.tendered) !== "0.00" && (
            <p className="text-center text-xl font-bold text-green" data-testid="change-preview">
              Change {formatINR(changeFor(row.amount, row.tendered))}
            </p>
          )}
          {error?.fields[`payments[${index}].method`] && <Notice tone="error">{error.fields[`payments[${index}].method`]![0]}</Notice>}
          {rows.length > 1 && (
            <Button type="button" block={false} variant="secondary" onClick={() => setRows(rows.filter((_, i) => i !== index))}>
              Remove
            </Button>
          )}
        </fieldset>
      ))}
      {left !== "0.00" && (
        <div className="flex items-center justify-between gap-2">
          <span className="text-muted">Still to pay: {formatINR(left)}</span>
          <Button
            type="button"
            block={false}
            variant="secondary"
            onClick={() => setRows([...rows, { method: cashRow === -1 ? "CASH" : "UPI", amount: left, tendered: "", reference: "" }])}
          >
            Split: add a payment
          </Button>
        </div>
      )}
      {nonCashOver && <Notice tone="warning">Only cash can be more than the bill. Lower the last amount.</Notice>}
      {needsDrawer && (
        <fieldset className="grid gap-2 rounded-card border border-orange/40 bg-orange-bg p-3">
          <legend className="px-1 font-semibold">Open your cash drawer</legend>
          <TextField
            label="Cash in the drawer now"
            inputMode="decimal"
            value={opening}
            onChange={(e) => setOpening(e.target.value.replace(/[^\d.]/g, ""))}
          />
        </fieldset>
      )}
      {error && <Notice tone="error">{error.message}</Notice>}
      <Button type="submit" busy={busy} busyLabel="Taking payment…" disabled={nonCashOver}>
        {needsDrawer ? "Open drawer and take " : "Take "}
        {formatINR(overBy > 0n ? due : toMoneyString(typed))}
      </Button>
    </form>
  );
}

/** Take payment for an issued bill, from the Orders panel or the bills history. */
export function PaymentDialog({
  invoiceId,
  open,
  onClose,
  onPaid,
}: {
  invoiceId: string;
  open: boolean;
  onClose: () => void;
  onPaid: (result: PaymentResult) => void;
}) {
  const invoice = useApiData<Invoice>(open ? invoicePaths.invoice(invoiceId) : null);
  return (
    <Panel title={invoice.data ? `Payment for ${invoice.data.invoice_no}` : "Payment"} open={open} onClose={onClose}>
      {invoice.error && <Notice tone="error">{invoice.error.message}</Notice>}
      {!invoice.data && !invoice.error && <p className="text-muted">Loading the bill…</p>}
      {invoice.data && <PaymentForm key={invoice.data.public_id} invoice={invoice.data} onPaid={onPaid} />}
    </Panel>
  );
}
