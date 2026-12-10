"use client";

import { useState } from "react";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { apiFetch } from "@/lib/api/client";
import { isApiError } from "@/lib/api/errors";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { formatDate, formatTime } from "@/lib/format/date";
import {
  MOVEMENT_LABELS,
  cursorPath,
  formatQty,
  inventoryPaths,
  type CursorPage,
  type Ingredient,
  type Movement,
  type MovementType,
} from "@/lib/inventory/api";
import { formatINR } from "@/lib/money";

/**
 * The stock ledger, newest first: every change to stock is one row here, and the balance
 * after it. Nothing is ever edited or deleted; corrections are new rows.
 */
export function MovementList({ path }: { path: string }) {
  const first = useApiData<CursorPage<Movement>>(path);
  const [more, setMore] = useState<{ for: string; rows: Movement[]; next: string | null }>({ for: path, rows: [], next: null });
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (first.error && !first.data) return <ApiErrorState error={first.error} />;
  if (!first.data) return <p className="p-5 text-muted">Loading movements…</p>;
  const extra = more.for === path ? more : { for: path, rows: [], next: null };
  const rows = [...first.data.results, ...extra.rows];
  const next = extra.rows.length ? extra.next : first.data.next;
  if (rows.length === 0) {
    return <EmptyState title="No movements" description="Opening stock, goods received, sales, wastage and adjustments show up here." />;
  }

  async function loadMore() {
    if (!next) return;
    setLoadingMore(true);
    setError(null);
    try {
      const page = await apiFetch<CursorPage<Movement>>(cursorPath(next));
      setMore({ for: path, rows: [...extra.rows, ...page.results], next: page.next });
    } catch (err) {
      if (!isApiError(err)) throw err;
      setError(err.message);
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] text-left">
          <thead className="text-xs text-muted">
            <tr className="border-b border-line">
              <th className="px-4 py-2 font-medium">When</th>
              <th className="px-4 py-2 font-medium">Ingredient</th>
              <th className="px-4 py-2 font-medium">What</th>
              <th className="px-4 py-2 text-right font-medium">Change</th>
              <th className="px-4 py-2 text-right font-medium">Balance</th>
              <th className="px-4 py-2 text-right font-medium">Value</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((m) => {
              const inbound = !m.quantity.startsWith("-");
              return (
                <tr key={m.public_id} className="align-top">
                  <td className="px-4 py-2.5 text-sm">
                    {formatDate(m.created_at)} <span className="text-muted">{formatTime(m.created_at)}</span>
                  </td>
                  <td className="px-4 py-2.5 font-medium">{m.ingredient_name}</td>
                  <td className="px-4 py-2.5 text-sm">
                    <Badge tone={inbound ? "good" : m.movement_type === "WASTAGE" ? "bad" : "neutral"}>{MOVEMENT_LABELS[m.movement_type]}</Badge>
                    {(m.reason || m.note) && <span className="mt-0.5 block text-xs text-muted">{[m.reason, m.note].filter(Boolean).join(" · ")}</span>}
                    {m.actor_name && <span className="block text-xs text-muted">{m.actor_name}</span>}
                  </td>
                  <td className={`px-4 py-2.5 text-right font-semibold tabular-nums ${inbound ? "text-green" : "text-red"}`}>
                    {inbound ? "+" : ""}
                    {formatQty(m.quantity, m.base_uom)}
                  </td>
                  <td className={`px-4 py-2.5 text-right tabular-nums ${m.balance_after.startsWith("-") ? "font-semibold text-red" : ""}`}>
                    {formatQty(m.balance_after, m.base_uom)}
                  </td>
                  <td className="px-4 py-2.5 text-right text-sm tabular-nums">{m.value ? formatINR(m.value) : ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {error && (
        <div className="p-4">
          <Notice tone="error">{error}</Notice>
        </div>
      )}
      {next && (
        <div className="border-t border-line p-4">
          <Button variant="secondary" block={false} busy={loadingMore} busyLabel="Loading…" onClick={() => void loadMore()}>
            Show older movements
          </Button>
        </div>
      )}
    </>
  );
}

const TYPE_FILTERS: { value: string; label: string }[] = [
  { value: "", label: "Every kind" },
  ...(Object.keys(MOVEMENT_LABELS) as MovementType[]).map((t) => ({ value: t, label: MOVEMENT_LABELS[t] })),
];

export function MovementsScreen() {
  const { outlets, list, outlet, choose } = useOutletChoice("inventory.outlet");
  const ingredients = useApiData<Page<Ingredient>>(inventoryPaths.ingredients({ active: "all" }));
  const [ingredient, setIngredient] = useState("");
  const [type, setType] = useState("");
  const [day, setDay] = useState("");
  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;
  const path = inventoryPaths.movements(outlet.public_id, { ingredient, type, business_date: day });
  return (
    <>
      <Card className="mb-4">
        <div className="grid items-end gap-3 min-[520px]:grid-cols-2 desktop:grid-cols-4">
          <OutletPicker list={list} outlet={outlet} choose={choose} />
          <SelectField
            label="Ingredient"
            value={ingredient}
            onChange={(e) => setIngredient(e.target.value)}
            options={[{ value: "", label: "All ingredients" }, ...(ingredients.data?.results ?? []).map((i) => ({ value: i.public_id, label: i.name }))]}
          />
          <SelectField label="Kind" value={type} onChange={(e) => setType(e.target.value)} options={TYPE_FILTERS} />
          <TextField label="Business date" type="date" value={day} onChange={(e) => setDay(e.target.value)} />
        </div>
      </Card>
      <Card className="p-0">
        <MovementList key={path} path={path} />
      </Card>
    </>
  );
}
