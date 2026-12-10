"use client";

import { useState } from "react";
import { useCan } from "@/components/session/SessionProvider";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Notice";
import { Panel } from "@/components/ui/Panel";
import { TextField } from "@/components/ui/TextField";
import { isApiError } from "@/lib/api/errors";
import { newIdempotencyKey } from "@/lib/idempotency";
import { ApprovalFields } from "./ApprovalFields";
import { cancelKind, cancelLine, cancelOrder, voidOrder, type Approval, type Order, type OrderLine } from "@/lib/orders/api";

const AFTER_KOT = "orders.cancel_after_kot";

/**
 * Cancel an order, void it, or cancel one line (build plan §9.4):
 * - before the kitchen starts: cancel (drafts by their creator; placed orders by a
 *   manager, or front staff within the cancel window, else with a manager's PIN);
 * - once cooking started: void, with "was the food made?" and a manager's approval;
 * - one sent line: cancel it (or part of it) with a reason and, for front staff, a PIN.
 * The Idempotency-Key is made when the dialog opens and kept for every retry.
 */
export function CancelOrderDialog({
  order,
  line,
  open,
  onClose,
  onDone,
}: {
  order: Order;
  line?: OrderLine | null;
  open: boolean;
  onClose: () => void;
  onDone: (order: Order) => void;
}) {
  const kind = line ? "line" : cancelKind(order.status);
  const title = kind === "void" ? `Void order #${order.order_no}` : kind === "line" ? `Cancel ${line?.name}` : "Cancel order";
  return (
    <Panel title={title} open={open} onClose={onClose}>
      {kind ? <CancelForm key={line?.public_id ?? order.public_id} order={order} line={line ?? null} kind={kind} onDone={onDone} /> : <p>This order is finished.</p>}
    </Panel>
  );
}

function CancelForm({
  order,
  line,
  kind,
  onDone,
}: {
  order: Order;
  line: OrderLine | null;
  kind: "cancel" | "void" | "line";
  onDone: (order: Order) => void;
}) {
  const [key] = useState(newIdempotencyKey);
  const holdsApproval = useCan(AFTER_KOT);
  const [reason, setReason] = useState("");
  const [foodMade, setFoodMade] = useState(false);
  const [quantity, setQuantity] = useState(line ? String(Math.round(Number(line.quantity))) : "");
  const [askApproval, setAskApproval] = useState(!holdsApproval && (kind === "void" || (kind === "line" && Boolean(line?.sent))));
  const [approval, setApproval] = useState<Approval>({ approver_id: "", pin: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string; fields: Record<string, string[]> } | null>(null);
  const sentLine = kind === "line" && Boolean(line?.sent);

  async function submit() {
    setBusy(true);
    setError(null);
    const withApproval = askApproval && approval.pin ? { approval } : {};
    try {
      let result: Order;
      if (kind === "void") {
        result = await voidOrder(order.public_id, { reason, food_made: foodMade, ...withApproval }, key);
      } else if (kind === "line" && line) {
        const whole = String(Math.round(Number(line.quantity)));
        result = await cancelLine(
          order.public_id,
          line.public_id,
          { reason, food_made: foodMade, ...(quantity && quantity !== whole ? { quantity } : {}), ...withApproval },
          key,
        );
      } else {
        result = await cancelOrder(order.public_id, { reason, ...withApproval }, key);
      }
      onDone(result);
    } catch (err) {
      if (!isApiError(err)) throw err;
      if (err.code === "approval_required") setAskApproval(true);
      setError({ message: err.message, fields: err.fieldErrors });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      {kind === "void" && (
        <p className="text-muted">The kitchen has started this order, so it is voided rather than cancelled. Stations still cooking get a cancel slip.</p>
      )}
      {kind === "line" && line && !line.sent && <p className="text-muted">This item hasn&apos;t gone to the kitchen; it is simply removed.</p>}
      {kind === "line" && line && sentLine && Number(line.quantity) > 1 && (
        <TextField
          label={`How many to cancel (of ${Math.round(Number(line.quantity))})`}
          type="number"
          min={1}
          max={Math.round(Number(line.quantity))}
          value={quantity}
          errors={error?.fields.quantity}
          onChange={(e) => setQuantity(e.target.value)}
        />
      )}
      {(kind !== "line" || sentLine) && (
        <TextField
          label="Reason"
          value={reason}
          maxLength={200}
          required={order.status !== "DRAFT"}
          placeholder="Customer left, wrong item, out of stock…"
          errors={error?.fields.reason}
          onChange={(e) => setReason(e.target.value)}
        />
      )}
      {(kind === "void" || sentLine) && (
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={foodMade} onChange={(e) => setFoodMade(e.target.checked)} />
          The food was already made (it goes to wastage)
        </label>
      )}
      {askApproval && (
        <ApprovalFields permission={AFTER_KOT} outlet={order.outlet} value={approval} onChange={setApproval} errors={error?.fields.pin} />
      )}
      {error && <Notice tone="error">{error.message}</Notice>}
      <Button type="submit" variant="danger" busy={busy} busyLabel="Working…">
        {kind === "void" ? "Void order" : kind === "line" ? "Cancel item" : "Cancel order"}
      </Button>
    </form>
  );
}


