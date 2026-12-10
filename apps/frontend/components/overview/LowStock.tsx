"use client";

import Link from "next/link";
import { useOutletChoice } from "@/components/orders/useOutletChoice";
import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { useApiData } from "@/lib/data/useApiData";
import { STATUS_LABELS, friendlyQty, inventoryPaths, statusTone, type StockSummary } from "@/lib/inventory/api";

/** Low-stock alerts on the home page (build plan §12.11): the worst first, five at most. */
export function LowStock() {
  const { outlet } = useOutletChoice("inventory.outlet");
  const summary = useApiData<StockSummary>(outlet ? inventoryPaths.summary(outlet.public_id) : null);
  const s = summary.data;
  if (!outlet || !s || s.ingredients === 0) return null;
  const alerts = s.alerts.slice(0, 5);
  return (
    <Card className="mb-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="low-stock-title" className="text-base font-semibold">
          Stock at {outlet.name}
        </h2>
        <Link href="/inventory" className="text-sm font-semibold text-green hover:underline">
          Open inventory
        </Link>
      </div>
      {alerts.length === 0 ? (
        <p className="text-muted">Everything is above its reorder level.</p>
      ) : (
        <>
          <p className="mb-2 text-sm text-muted">
            {s.low + s.critical} need reordering{s.negative ? `, ${s.negative} below zero` : ""}.
          </p>
          <ul className="divide-y divide-line" data-testid="low-stock">
            {alerts.map((a) => (
              <li key={a.ingredient} className="flex items-center justify-between gap-3 py-2">
                <span className="min-w-0 truncate font-medium">{a.name}</span>
                <span className="flex shrink-0 items-center gap-2">
                  <span className="tabular-nums">{friendlyQty(a.on_hand, a.base_uom)}</span>
                  <Badge tone={statusTone(a.stock_status)}>{STATUS_LABELS[a.stock_status]}</Badge>
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}
