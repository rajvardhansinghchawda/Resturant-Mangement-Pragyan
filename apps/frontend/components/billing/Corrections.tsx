"use client";

import { useEffect, useState } from "react";
import { ApprovalFields } from "@/components/orders/ApprovalFields";
import { useCan } from "@/components/session/SessionProvider";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Notice";
import { Panel } from "@/components/ui/Panel";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { Toggle } from "@/components/ui/Toggle";
import { isApiError } from "@/lib/api/errors";
import {
  PAYMENT_METHOD_LABELS,
  VOID_PERMISSION,
  issueCreditNote,
  moneyInput,
  previewCreditNote,
  reversePayment,
  voidInvoice,
  type CreditMode,
  type CreditNote,
  type CreditPreview,
  type CreditRequest,
  type Invoice,
  type Payment,
  type PaymentMethod,
} from "@/lib/billing/api";
import { newIdempotencyKey } from "@/lib/idempotency";
import { formatINR } from "@/lib/money";
import type { Approval } from "@/lib/orders/api";
import { PrintCreditNoteButton } from "./CreditNoteSlip";

type Failure = { message: string; fields: Record<string, string[]> };

/**
 * Voids, refunds and payment reversals all need ``billing.void``, or a manager's PIN
 * typed on this device (ADR 0009). The PIN fields show up front when the user can't
 * approve it themselves, or as soon as the server asks.
 */
function useApproval() {
  const canApprove = useCan(VOID_PERMISSION);
  const [approval, setApproval] = useState<Approval>({ approver_id: "", pin: "" });
  const [asked, setAsked] = useState(false);
  const show = asked || !canApprove;
  return {
    show,
    approval,
    setApproval,
    body: show && approval.pin ? { approval } : {},
    onError: (err: { code: string }) => {
      if (err.code === "approval_required") setAsked(true);
    },
  };
}

async function run<T>(action: () => Promise<T>, setError: (f: Failure | null) => void, onErr?: (e: { code: string }) => void) {
  setError(null);
  try {
    return await action();
  } catch (err) {
    if (!isApiError(err)) throw err;
    onErr?.(err);
    setError({ message: err.message, fields: err.fieldErrors });
    return null;
  }
}

// --- Void -----------------------------------------------------------------------------------

/** Void a bill with no money on it (§10.7). The number is kept; the order stays open to
 * bill again, or ends with it. */
export function VoidInvoiceDialog({
  invoice,
  open,
  onClose,
  onDone,
}: {
  invoice: Invoice;
  open: boolean;
  onClose: () => void;
  onDone: (invoice: Invoice) => void;
}) {
  return (
    <Panel title={`Void ${invoice.invoice_no}`} open={open} onClose={onClose}>
      {open && <VoidForm invoice={invoice} onDone={onDone} />}
    </Panel>
  );
}

function VoidForm({ invoice, onDone }: { invoice: Invoice; onDone: (invoice: Invoice) => void }) {
  const [key] = useState(newIdempotencyKey);
  const [reason, setReason] = useState("");
  const [end, setEnd] = useState(false);
  const [foodMade, setFoodMade] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Failure | null>(null);
  const approval = useApproval();
  return (
    <form
      className="grid gap-4"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        const result = await run(
          () =>
            voidInvoice(
              invoice.public_id,
              { reason: reason.trim(), then: end ? "END" : "REBILL", food_made: foodMade, ...approval.body },
              key,
            ),
          setError,
          approval.onError,
        );
        setBusy(false);
        if (result) onDone(result);
      }}
    >
      <p>
        The bill keeps its number and is marked VOID. {formatINR(invoice.grand_total)} will no longer be owed.
      </p>
      <TextField label="Reason" value={reason} maxLength={200} errors={error?.fields.reason} onChange={(e) => setReason(e.target.value)} />
      <Toggle
        label="End the order too"
        checked={end}
        onChange={setEnd}
        hint={end ? "The order is cancelled, or voided if the kitchen started it." : "The order stays open so it can be changed and billed again."}
      />
      {end && <Toggle label="The food was made" checked={foodMade} onChange={setFoodMade} hint="For wastage, once the kitchen has started." />}
      {approval.show && (
        <ApprovalFields permission={VOID_PERMISSION} outlet={invoice.outlet} value={approval.approval} onChange={approval.setApproval} errors={error?.fields.pin} />
      )}
      {error && <Notice tone="error">{error.message}</Notice>}
      <Button type="submit" variant="danger" busy={busy} busyLabel="Voiding…" disabled={!reason.trim()}>
        Void the bill
      </Button>
    </form>
  );
}

// --- Reverse a payment ----------------------------------------------------------------------

/** B8: a payment that didn't really happen (a failed UPI transfer), on the same day. */
export function ReversePaymentDialog({
  invoice,
  payment,
  open,
  onClose,
  onDone,
}: {
  invoice: Invoice;
  payment: Payment | null;
  open: boolean;
  onClose: () => void;
  onDone: (invoice: Invoice) => void;
}) {
  return (
    <Panel title="Reverse a payment" open={open && payment !== null} onClose={onClose}>
      {open && payment && <ReverseForm key={payment.public_id} invoice={invoice} payment={payment} onDone={onDone} />}
    </Panel>
  );
}

function ReverseForm({ invoice, payment, onDone }: { invoice: Invoice; payment: Payment; onDone: (invoice: Invoice) => void }) {
  const [key] = useState(newIdempotencyKey);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Failure | null>(null);
  const approval = useApproval();
  return (
    <form
      className="grid gap-4"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        const result = await run(() => reversePayment(payment.public_id, { reason: reason.trim(), ...approval.body }, key), setError, approval.onError);
        setBusy(false);
        if (result) onDone(result);
      }}
    >
      <p>
        {PAYMENT_METHOD_LABELS[payment.method]} {formatINR(payment.amount)} will be taken off {invoice.invoice_no}, which becomes unpaid
        again.
      </p>
      <TextField
        label="Reason"
        value={reason}
        maxLength={200}
        placeholder="UPI payment failed"
        errors={error?.fields.reason}
        onChange={(e) => setReason(e.target.value)}
      />
      {approval.show && (
        <ApprovalFields permission={VOID_PERMISSION} outlet={invoice.outlet} value={approval.approval} onChange={approval.setApproval} errors={error?.fields.pin} />
      )}
      {error && <Notice tone="error">{error.message}</Notice>}
      <Button type="submit" variant="danger" busy={busy} busyLabel="Reversing…" disabled={!reason.trim()}>
        Reverse the payment
      </Button>
    </form>
  );
}

// --- Refund (credit note) -------------------------------------------------------------------

const MODES: { value: CreditMode; label: string }[] = [
  { value: "FULL", label: "Everything" },
  { value: "LINES", label: "Some items" },
  { value: "AMOUNT", label: "An amount" },
];

/** Refund all or part of a paid bill with a credit note (§10.7). The server works out
 * the amounts and the tax to reverse; the dialog shows them before anything is saved. */
export function RefundDialog({
  invoice,
  open,
  onClose,
  onDone,
}: {
  invoice: Invoice;
  open: boolean;
  onClose: () => void;
  onDone: (note: CreditNote) => void;
}) {
  return (
    <Panel title={`Refund ${invoice.invoice_no}`} open={open} onClose={onClose}>
      {open && <RefundForm invoice={invoice} onDone={onDone} />}
    </Panel>
  );
}

function RefundForm({ invoice, onDone }: { invoice: Invoice; onDone: (note: CreditNote) => void }) {
  const [key] = useState(newIdempotencyKey);
  const [mode, setMode] = useState<CreditMode>("FULL");
  const [quantities, setQuantities] = useState<Record<number, string>>({});
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<PaymentMethod | "">("CASH");
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState<CreditPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Failure | null>(null);
  const [done, setDone] = useState<CreditNote | null>(null);
  const approval = useApproval();

  const body: CreditRequest | null = (() => {
    const base = { mode, refund_method: method } as CreditRequest;
    if (mode === "FULL") return base;
    if (mode === "AMOUNT") {
      const value = moneyInput(amount);
      return value && Number(value) > 0 ? { ...base, amount: value } : null;
    }
    const lines = Object.entries(quantities)
      .filter(([, q]) => /^\d+(\.\d{1,3})?$/.test(q.trim()) && Number(q) > 0)
      .map(([lineNo, q]) => ({ line_no: Number(lineNo), quantity: q.trim() }));
    return lines.length ? { ...base, lines } : null;
  })();
  const bodyKey = body ? JSON.stringify(body) : "";

  useEffect(() => {
    if (!bodyKey || done) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      previewCreditNote(invoice.public_id, JSON.parse(bodyKey) as CreditRequest).then(
        (result) => !cancelled && (setPreview(result), setPreviewError(null)),
        (err: unknown) => {
          if (cancelled) return;
          if (!isApiError(err)) throw err;
          setPreview(null);
          setPreviewError(err.message);
        },
      );
    }, 300);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [invoice.public_id, bodyKey, done]);

  if (done) {
    return (
      <div className="grid gap-3">
        <Notice tone="success">
          Credit note {done.credit_note_no} for {formatINR(done.total)}
          {done.refund_paid !== "0.00" ? `: give back ${formatINR(done.refund_paid)} by ${PAYMENT_METHOD_LABELS[done.refund_method as PaymentMethod]}.` : "."}
        </Notice>
        <PrintCreditNoteButton creditNoteId={done.public_id} />
      </div>
    );
  }

  const shown = body ? preview : null;
  return (
    <form
      className="grid gap-4"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!body) return;
        setBusy(true);
        const result = await run(() => issueCreditNote(invoice.public_id, { ...body, reason: reason.trim(), ...approval.body }, key), setError, approval.onError);
        setBusy(false);
        if (result) {
          setDone(result);
          onDone(result);
        }
      }}
    >
      <div role="radiogroup" aria-label="Refund" className="flex flex-wrap gap-2">
        {MODES.map((m) => (
          <button
            key={m.value}
            type="button"
            role="radio"
            aria-checked={mode === m.value}
            onClick={() => setMode(m.value)}
            className={["rounded-full px-4 py-2 font-medium", mode === m.value ? "bg-green text-white" : "bg-white ring-1 ring-line"].join(" ")}
          >
            {m.label}
          </button>
        ))}
      </div>
      {mode === "LINES" && (
        <ul className="grid gap-2">
          {invoice.lines.map((line) => (
            <li key={line.line_no} className="flex items-end justify-between gap-3">
              <span className="pb-2">
                {line.name}
                {line.variant_name ? ` (${line.variant_name})` : ""} · billed {Number(line.quantity)}
              </span>
              <div className="w-24">
                <TextField
                  label={`Refund qty, line ${line.line_no}`}
                  inputMode="decimal"
                  value={quantities[line.line_no] ?? ""}
                  onChange={(e) => setQuantities({ ...quantities, [line.line_no]: e.target.value.replace(/[^\d.]/g, "") })}
                />
              </div>
            </li>
          ))}
        </ul>
      )}
      {mode === "AMOUNT" && (
        <TextField label="Amount to refund" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value.replace(/[^\d.]/g, ""))} />
      )}
      <SelectField
        label="Money back by"
        value={method}
        onChange={(e) => setMethod(e.target.value as PaymentMethod | "")}
        options={[
          ...(["CASH", "UPI", "CARD", "OTHER"] as const).map((m) => ({ value: m, label: PAYMENT_METHOD_LABELS[m] })),
          { value: "", label: "No money back (lower what is owed)" },
        ]}
      />
      {previewError && <Notice tone="error">{previewError}</Notice>}
      {shown && (
        <section aria-label="Refund" className="grid gap-1 rounded-card bg-paper p-3">
          {shown.parts.map((part, i) => (
            <p key={i} className="flex justify-between gap-2">
              <span>
                {part.name}
                {Number(part.quantity) ? ` × ${Number(part.quantity)}` : ""}
              </span>
              <span>{formatINR(part.total)}</span>
            </p>
          ))}
          <p className="flex justify-between gap-2 text-sm text-muted">
            <span>GST reversed</span>
            <span>{formatINR(shown.tax_total)}</span>
          </p>
          <p className="flex justify-between gap-2 border-t border-line pt-1 font-bold">
            <span>Refund</span>
            <span>{formatINR(shown.total)}</span>
          </p>
        </section>
      )}
      <TextField label="Reason" value={reason} maxLength={200} errors={error?.fields.reason} onChange={(e) => setReason(e.target.value)} />
      {approval.show && (
        <ApprovalFields permission={VOID_PERMISSION} outlet={invoice.outlet} value={approval.approval} onChange={approval.setApproval} errors={error?.fields.pin} />
      )}
      {error && <Notice tone="error">{error.message}</Notice>}
      <Button type="submit" busy={busy} busyLabel="Refunding…" disabled={!shown || !reason.trim()}>
        {shown ? `Refund ${formatINR(shown.total)}` : "Refund"}
      </Button>
    </form>
  );
}
