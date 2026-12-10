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
  COMP_PERMISSION,
  DISCOUNT_ABOVE_LIMIT,
  discountBody,
  formatRate,
  issueInvoice,
  previewBill,
  type BillPreview,
  type BillRequest,
  type DiscountKind,
  type Invoice,
} from "@/lib/billing/api";
import { newIdempotencyKey } from "@/lib/idempotency";
import { formatINR } from "@/lib/money";
import type { Approval, Order } from "@/lib/orders/api";
import { BillPaperPicker, PrintBillButton } from "./BillSlip";
import { PaymentForm } from "./PaymentForm";

/**
 * Bill an order (build plan task 4.2, §10.2, §10.5).
 *
 * The totals shown come from the server (`bill-preview`), recalculated as the cashier
 * types a discount, so what is on screen is exactly what will be issued. "Generate
 * bill" carries an Idempotency-Key made when the panel opened: tapped twice, or retried
 * on a dropped connection, it gives one invoice and one number. A discount above the
 * cashier's limit asks for a manager's PIN on this device.
 *
 * "Complimentary" issues the bill at ₹0.00 with a reason (§10.8); without
 * `billing.complimentary` it needs a manager's PIN. Once issued, payment can be taken
 * right here (Sprint 4.3).
 */
export function BillDialog({
  order,
  open,
  onClose,
  onIssued,
}: {
  order: Order;
  open: boolean;
  onClose: () => void;
  onIssued: (invoice: Invoice) => void;
}) {
  return (
    <Panel title={order.order_no ? `Bill for order #${order.order_no}` : "Bill"} open={open} onClose={onClose}>
      <BillForm key={order.public_id} order={order} onIssued={onIssued} />
    </Panel>
  );
}

function useDebounced<T>(value: T, ms = 300): T {
  const [current, setCurrent] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setCurrent(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return current;
}

function BillForm({ order, onIssued }: { order: Order; onIssued: (invoice: Invoice) => void }) {
  const [key] = useState(newIdempotencyKey);
  const [kind, setKind] = useState<DiscountKind | "">("");
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const [removeServiceCharge, setRemoveServiceCharge] = useState(false);
  const [approval, setApproval] = useState<Approval>({ approver_id: "", pin: "" });
  const [askApproval, setAskApproval] = useState(false);
  const [bill, setBill] = useState<BillPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string; fields: Record<string, string[]> } | null>(null);
  const [issued, setIssued] = useState<Invoice | null>(null);
  const [comp, setComp] = useState(false);
  const [compReason, setCompReason] = useState("");
  const canComp = useCan(COMP_PERMISSION);
  const [askComp, setAskComp] = useState(false);
  const compApproval = askComp || !canComp;
  const [printError, setPrintError] = useState<string | null>(null);

  const discount = discountBody(kind, value, reason);
  // The preview only needs the amounts; a reason is required when issuing.
  const previewBody = useDebounced<BillRequest>({
    discount: discount ? { ...discount, reason: discount.reason || "-" } : null,
    remove_service_charge: removeServiceCharge,
  });
  const previewKey = JSON.stringify(previewBody);

  useEffect(() => {
    if (issued) return;
    let cancelled = false;
    previewBill(order.public_id, JSON.parse(previewKey) as BillRequest).then(
      (result) => {
        if (cancelled) return;
        setBill(result);
        setPreviewError(null);
        if (result.needs_approval) setAskApproval(true);
      },
      (err: unknown) => {
        if (cancelled) return;
        if (!isApiError(err)) throw err;
        setPreviewError(err.message);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [order.public_id, previewKey, issued]);

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      const invoice = await issueInvoice(
        order.public_id,
        comp
          ? { complimentary_reason: compReason.trim(), ...(compApproval && approval.pin ? { approval } : {}) }
          : {
              discount,
              remove_service_charge: removeServiceCharge,
              ...(askApproval && approval.pin ? { approval } : {}),
            },
        key,
      );
      setIssued(invoice);
      onIssued(invoice);
    } catch (err) {
      if (!isApiError(err)) throw err;
      if (err.code === "approval_required") {
        if (comp) setAskComp(true);
        else setAskApproval(true);
      }
      setError({ message: err.message, fields: err.fieldErrors });
    } finally {
      setBusy(false);
    }
  }

  if (issued) {
    return (
      <div className="grid gap-4">
        <Notice tone="success">
          Bill {issued.invoice_no} issued: {formatINR(issued.grand_total)}
          {issued.status === "PAID" ? " (nothing to pay)." : "."}
        </Notice>
        <BillPaperPicker />
        <PrintBillButton invoiceId={issued.public_id} onError={setPrintError} />
        {printError && <Notice tone="error">{printError}</Notice>}
        {issued.amount_due !== "0.00" && (
          <section aria-label="Take payment" className="grid gap-2 border-t border-line pt-4">
            <h3 className="font-semibold">Take payment</h3>
            <PaymentForm invoice={issued} onPaid={(result) => onIssued(result.invoice)} />
          </section>
        )}
      </div>
    );
  }

  const discountErrors = [...(error?.fields["discount.value"] ?? []), ...(error?.fields.discount ?? [])];
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      {previewError && <Notice tone="error">{previewError}</Notice>}
      {!bill && !previewError && <p className="text-muted">Working out the bill…</p>}
      {bill && <BillTotals bill={bill} />}

      <Toggle label="Complimentary (no charge)" checked={comp} onChange={setComp} hint={comp ? "Issued at ₹0.00 with a reason; the food still counts." : undefined} />
      {comp && (
        <TextField
          label="Why is it complimentary?"
          value={compReason}
          maxLength={200}
          placeholder="Owner's guest, complaint, staff meal…"
          errors={error?.fields.complimentary_reason}
          onChange={(e) => setCompReason(e.target.value)}
        />
      )}
      {comp && compApproval && (
        <ApprovalFields permission={COMP_PERMISSION} outlet={order.outlet} value={approval} onChange={setApproval} errors={error?.fields.pin} />
      )}

      {!comp && (
      <fieldset className="grid gap-3 rounded-card border border-line p-4">
        <legend className="px-1 font-semibold">Discount</legend>
        <div className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-2">
          <SelectField
            label="Type"
            value={kind}
            onChange={(e) => setKind(e.target.value as DiscountKind | "")}
            options={[
              { value: "", label: "No discount" },
              { value: "PERCENT", label: "Percent (%)" },
              { value: "FLAT", label: "Amount (₹)" },
            ]}
          />
          <TextField
            label={kind === "FLAT" ? "Amount (₹)" : "Percent"}
            inputMode="decimal"
            disabled={!kind}
            value={value}
            errors={discountErrors}
            onChange={(e) => setValue(e.target.value.replace(/[^\d.]/g, ""))}
          />
        </div>
        {kind && (
          <TextField
            label="Reason"
            value={reason}
            maxLength={200}
            placeholder="Regular guest, complaint, staff meal…"
            errors={error?.fields["discount.reason"]}
            onChange={(e) => setReason(e.target.value)}
          />
        )}
        {bill?.discount_limit_pct && (
          <p className="text-xs text-muted">Your limit is {formatRate(bill.discount_limit_pct)}%. Above it, a manager approves with their PIN.</p>
        )}
      </fieldset>
      )}

      {/* Once removed, the preview shows 0%: keep the switch so it can be turned back on. */}
      {!comp && bill && bill.service_charge_removable && (removeServiceCharge || Number(bill.service_charge_pct) > 0) && (
        <Toggle label="Remove the service charge (the guest asked)" checked={removeServiceCharge} onChange={setRemoveServiceCharge} />
      )}

      {!comp && askApproval && (
        <ApprovalFields
          permission={DISCOUNT_ABOVE_LIMIT}
          outlet={order.outlet}
          value={approval}
          onChange={setApproval}
          errors={error?.fields.pin}
        />
      )}
      {error && <Notice tone="error">{error.message}</Notice>}
      <Button type="submit" busy={busy} busyLabel="Issuing…" disabled={!bill || Boolean(previewError) || (comp && !compReason.trim())}>
        {comp ? "Issue complimentary bill · ₹0.00" : `Generate bill${bill ? ` · ${formatINR(bill.grand_total)}` : ""}`}
      </Button>
      <p className="text-xs text-muted">Once the bill is issued, items can&apos;t be added or cancelled on this order without voiding the bill.</p>
    </form>
  );
}

function Row({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <p className={["flex justify-between gap-2", strong ? "border-t border-line pt-2 text-lg font-bold" : ""].join(" ")}>
      <span>{label}</span>
      <span>{value}</span>
    </p>
  );
}

function BillTotals({ bill }: { bill: BillPreview }) {
  return (
    <section aria-label="Bill" className="grid gap-1">
      <ul className="mb-2 divide-y divide-line">
        {bill.lines.map((line) => (
          <li key={line.order_item} className="flex justify-between gap-2 py-1.5">
            <span>
              {Number(line.quantity)} × {line.name}
              {line.variant_name ? ` (${line.variant_name})` : ""}
            </span>
            <span>{formatINR(line.gross)}</span>
          </li>
        ))}
      </ul>
      <Row label="Subtotal" value={formatINR(bill.subtotal)} />
      {bill.discount_total !== "0.00" && <Row label={`Discount (${bill.discount_pct}%)`} value={`-${formatINR(bill.discount_total)}`} />}
      {bill.service_charge !== "0.00" && <Row label={`Service charge ${formatRate(bill.service_charge_pct)}%`} value={formatINR(bill.service_charge)} />}
      {bill.taxes.map((tax) => (
        <Row key={`${tax.component}-${tax.rate}`} label={`${tax.component} ${formatRate(tax.rate)}%`} value={formatINR(tax.amount)} />
      ))}
      {bill.round_off !== "0.00" && <Row label="Round off" value={formatINR(bill.round_off)} />}
      <Row label="Total" value={formatINR(bill.grand_total)} strong />
      {bill.prices_include_tax && <p className="text-xs text-muted">Menu prices include GST.</p>}
      {bill.bill_type === "BILL_OF_SUPPLY" && <p className="text-xs text-muted">Bill of Supply: no GST is charged (composition scheme).</p>}
      {bill.needs_approval && <Notice tone="warning">This discount is above your limit. A manager must approve it.</Notice>}
    </section>
  );
}
