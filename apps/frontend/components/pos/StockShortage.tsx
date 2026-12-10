"use client";

import { useState } from "react";
import { ApprovalFields } from "@/components/orders/ApprovalFields";
import { useCan } from "@/components/session/SessionProvider";
import { Button } from "@/components/ui/Button";
import { NEGATIVE_STOCK_OVERRIDE, formatQty, type Shortage } from "@/lib/inventory/api";
import type { Approval, StockOverride } from "@/lib/orders/api";

/**
 * The outlet doesn't let sales take stock below zero, and this order would (409
 * insufficient_stock). Say what is short; someone who may override sends anyway, anyone
 * else asks a manager for their PIN. The override is audited.
 */
export function StockShortage({
  shortages,
  outlet,
  busy,
  onSend,
}: {
  shortages: Shortage[];
  outlet: string;
  busy: boolean;
  onSend: (override: StockOverride) => void;
}) {
  const canOverride = useCan(NEGATIVE_STOCK_OVERRIDE);
  const [approval, setApproval] = useState<Approval>({ approver_id: "", pin: "" });
  return (
    <div className="grid gap-3 rounded-card border border-red/40 bg-red-bg p-4" role="alert" data-testid="stock-shortage">
      <div>
        <p className="font-semibold text-red">Not enough stock recorded</p>
        <ul className="mt-1 text-sm">
          {shortages.map((s) => (
            <li key={s.ingredient}>
              {s.name}: needs {formatQty(s.needed, s.unit)}, {formatQty(s.available, s.unit)} recorded
            </li>
          ))}
        </ul>
        <p className="mt-1 text-xs text-muted">
          If it is really there, send anyway: stock goes below zero until goods are received or counted.
        </p>
      </div>
      {!canOverride && <ApprovalFields permission={NEGATIVE_STOCK_OVERRIDE} outlet={outlet} value={approval} onChange={setApproval} />}
      <Button
        variant="danger"
        busy={busy}
        busyLabel="Sending…"
        disabled={!canOverride && approval.pin.length < 4}
        onClick={() => onSend(canOverride ? { allow_negative_stock: true } : { allow_negative_stock: true, approval })}
      >
        Send anyway
      </Button>
    </div>
  );
}
