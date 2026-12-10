"use client";

import Link from "next/link";
import { useState } from "react";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { useCan } from "@/components/session/SessionProvider";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { Panel } from "@/components/ui/Panel";
import { TextField } from "@/components/ui/TextField";
import { useApiData, type Page } from "@/lib/data/useApiData";
import {
  INVENTORY,
  STATUS_LABELS,
  formatCost,
  formatQty,
  friendlyQty,
  inventoryPaths,
  statusTone,
  type StockRow,
  type StockSummary,
} from "@/lib/inventory/api";
import { formatINR } from "@/lib/money";
import { MovementList } from "./Movements";

const CHIPS: { value: string; label: string; count?: keyof StockSummary }[] = [
  { value: "all", label: "All", count: "ingredients" },
  { value: "low", label: "Needs reorder" },
  { value: "critical", label: "Critical", count: "critical" },
  { value: "negative", label: "Negative", count: "negative" },
];

/**
 * Stock on hand at one outlet (build plan §12.10): value at average cost, what needs
 * ordering, and what has gone negative (sold without stock recorded). A row opens its
 * ledger.
 */
export function StockScreen() {
  const { outlets, list, outlet, choose } = useOutletChoice("inventory.outlet");
  const [status, setStatus] = useState("all");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<StockRow | null>(null);
  const canReceive = useCan(INVENTORY.receive);
  const summary = useApiData<StockSummary>(outlet ? inventoryPaths.summary(outlet.public_id) : null);
  const rows = useApiData<Page<StockRow>>(outlet ? inventoryPaths.stock(outlet.public_id, { status, search: search.trim() }) : null);

  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;
  if (rows.error && !rows.data) return <ApiErrorState error={rows.error} />;
  const s = summary.data;
  const lowCount = s ? s.low + s.critical + s.negative : undefined;

  return (
    <>
      <Card className="mb-4">
        <div className="grid items-end gap-3 min-[520px]:grid-cols-2 desktop:grid-cols-4">
          <OutletPicker list={list} outlet={outlet} choose={choose} />
          <TextField label="Find" type="search" value={search} placeholder="Paneer, dairy…" onChange={(e) => setSearch(e.target.value)} />
        </div>
      </Card>

      {s && (
        <div className="mb-4 grid gap-3 min-[520px]:grid-cols-2 desktop:grid-cols-4" data-testid="stock-summary">
          <Card>
            <p className="text-xs text-muted">Stock value</p>
            <p className="text-xl font-semibold">{formatINR(s.stock_value)}</p>
            {s.cost_missing > 0 && <p className="text-xs text-orange">{s.cost_missing} with no cost yet</p>}
          </Card>
          <Card>
            <p className="text-xs text-muted">Needs reorder</p>
            <p className="text-xl font-semibold">{s.low + s.critical}</p>
            <p className="text-xs text-muted">{s.critical} critical</p>
          </Card>
          <Card>
            <p className="text-xs text-muted">Negative</p>
            <p className={`text-xl font-semibold ${s.negative ? "text-red" : ""}`}>{s.negative}</p>
            <p className="text-xs text-muted">sold without stock recorded</p>
          </Card>
          <Card>
            <p className="text-xs text-muted">Ingredients</p>
            <p className="text-xl font-semibold">{s.ingredients}</p>
            <p className="text-xs text-muted">{s.ok} at a healthy level</p>
          </Card>
        </div>
      )}

      {s && s.negative > 0 && (
        <div className="mb-4">
          <Notice tone="warning">
            Some stock is below zero: sales used more than was recorded. Receive the goods that came in, or count the stock, to set it
            right.
          </Notice>
        </div>
      )}

      <div role="group" aria-label="Show" className="mb-3 flex flex-wrap gap-2">
        {CHIPS.map((chip) => {
          const count = chip.value === "low" ? lowCount : chip.count && s ? (s[chip.count] as number) : undefined;
          return (
            <button
              key={chip.value}
              type="button"
              aria-pressed={status === chip.value}
              onClick={() => setStatus(chip.value)}
              className={[
                "rounded-full px-3 py-1.5 text-sm font-medium",
                status === chip.value ? "bg-green text-white" : "bg-white ring-1 ring-line hover:bg-paper",
              ].join(" ")}
            >
              {chip.label}
              {count !== undefined && <span className="ml-1.5 opacity-80">{count}</span>}
            </button>
          );
        })}
      </div>

      <Card className="p-0">
        {!rows.data ? (
          <p className="p-5 text-muted">Loading stock…</p>
        ) : rows.data.results.length === 0 ? (
          status === "all" && !search.trim() ? (
            <EmptyState
              title="No ingredients yet"
              description="Add ingredients, then enter their opening stock to start tracking."
              action={
                <Link href="/inventory/ingredients" className="font-semibold text-green hover:underline">
                  Add ingredients
                </Link>
              }
            />
          ) : (
            <EmptyState title="Nothing here" description="No ingredient matches. Try another filter." />
          )
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[600px] text-left">
              <thead className="text-xs text-muted">
                <tr className="border-b border-line">
                  <th className="px-4 py-2 font-medium">Ingredient</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 text-right font-medium">On hand</th>
                  <th className="px-4 py-2 text-right font-medium">Reorder at</th>
                  <th className="px-4 py-2 text-right font-medium">Value</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {rows.data.results.map((r) => (
                  <tr key={r.ingredient} className="cursor-pointer hover:bg-paper" onClick={() => setOpen(r)}>
                    <td className="px-4 py-2.5">
                      <button type="button" className="text-left font-medium hover:underline" onClick={() => setOpen(r)}>
                        {r.name}
                      </button>
                      {r.category && <span className="block text-xs text-muted">{r.category}</span>}
                    </td>
                    <td className="px-4 py-2.5">
                      <Badge tone={statusTone(r.stock_status)}>{STATUS_LABELS[r.stock_status]}</Badge>
                    </td>
                    <td className={`px-4 py-2.5 text-right font-semibold tabular-nums ${r.on_hand.startsWith("-") ? "text-red" : ""}`}>
                      {friendlyQty(r.on_hand, r.base_uom)}
                    </td>
                    <td className="px-4 py-2.5 text-right text-sm tabular-nums text-muted">
                      {Number(r.reorder_level) > 0 ? friendlyQty(r.reorder_level, r.base_uom) : "not set"}
                    </td>
                    <td className="px-4 py-2.5 text-right tabular-nums">{formatINR(r.value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {canReceive && (
        <p className="mt-3 text-sm text-muted">
          Goods arrived?{" "}
          <Link href="/inventory/receive" className="font-semibold text-green hover:underline">
            Receive them
          </Link>
        </p>
      )}

      <Panel title={open ? open.name : "Ingredient"} open={open !== null} onClose={() => setOpen(null)}>
        {open && (
          <>
            <dl className="mb-4 grid grid-cols-2 gap-3 text-sm">
              <div>
                <dt className="text-muted">On hand</dt>
                <dd className="font-semibold">{formatQty(open.on_hand, open.base_uom)}</dd>
              </div>
              <div>
                <dt className="text-muted">Average cost</dt>
                <dd className="font-semibold">
                  {formatCost(open.avg_cost, open.base_uom)}
                </dd>
              </div>
              <div>
                <dt className="text-muted">Reorder at</dt>
                <dd>{formatQty(open.reorder_level, open.base_uom)}</dd>
              </div>
              <div>
                <dt className="text-muted">Critical at</dt>
                <dd>{formatQty(open.critical_level, open.base_uom)}</dd>
              </div>
            </dl>
            <h3 className="mb-2 font-semibold">Movements</h3>
            <div className="-mx-4 tablet:-mx-5">
              <MovementList path={inventoryPaths.movements(outlet.public_id, { ingredient: open.ingredient })} />
            </div>
          </>
        )}
      </Panel>
    </>
  );
}
