"use client";

import { useState } from "react";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { useSave } from "@/lib/data/useSave";
import { setAvailability, type Item } from "@/lib/menu/api";
import type { Outlet } from "@/lib/settings/api";
import { FoodTypeMark } from "./FoodTypeMark";

/**
 * PRD MENU-06: "86" an item when it runs out, per outlet, and switch it back on. Kitchen
 * staff and managers can do this for their own outlets; every switch is audited.
 */
export function AvailabilityGrid() {
  const outlets = useApiData<Page<Outlet>>("/outlets/?page_size=100");
  const [chosen, setChosen] = useState("");
  const [search, setSearch] = useState("");
  const q = new URLSearchParams({ status: "active", page_size: "100" });
  if (search.trim()) q.set("search", search.trim());
  const items = useApiData<Page<Item>>(`/menu/items/?${q.toString()}`);
  const save = useSave();
  const list = outlets.data?.results ?? [];
  const outlet = list.find((o) => o.public_id === chosen) ?? list[0];

  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (items.error && !items.data) return <ApiErrorState error={items.error} />;
  if (!outlets.data || !items.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;

  const rows = items.data.results.map((item) => ({
    item,
    available: item.outlets.find((o) => o.outlet === outlet.public_id)?.is_available ?? true,
  }));
  const soldOut = rows.filter((r) => !r.available).length;

  return (
    <>
      <Card className="mb-5">
        <div className="grid gap-3 tablet:grid-cols-[220px_1fr]">
          {list.length > 1 ? (
            <SelectField label="Outlet" value={outlet.public_id} onChange={(e) => setChosen(e.target.value)} options={list.map((o) => ({ value: o.public_id, label: o.name }))} />
          ) : (
            <p className="self-end pb-2 font-medium">{outlet.name}</p>
          )}
          <TextField label="Find an item" type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Name or short code" />
        </div>
        <p className="mt-3 text-muted">
          {soldOut ? `${soldOut} item${soldOut === 1 ? "" : "s"} sold out at ${outlet.name}.` : `Everything is on at ${outlet.name}.`}
        </p>
      </Card>
      {save.message && save.tone !== "success" && (
        <div className="mb-4">
          <Notice tone={save.tone}>{save.message}</Notice>
        </div>
      )}
      <Card className="p-0">
        <ul className={`divide-y divide-line ${items.loading ? "opacity-60" : ""}`}>
          {rows.map(({ item, available }) => (
            <li key={item.public_id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 tablet:px-5">
              <span className="flex min-w-0 flex-1 items-center gap-2">
                <FoodTypeMark type={item.food_type} />
                <span className="truncate font-medium">{item.name}</span>
                <span className="font-mono text-xs text-muted">{item.short_code}</span>
              </span>
              <button
                type="button"
                role="switch"
                aria-checked={available}
                aria-label={`${item.name} available at ${outlet.name}`}
                disabled={save.busy}
                onClick={async () => {
                  if (await save.run(() => setAvailability(item.public_id, outlet.public_id, !available))) items.reload();
                }}
                className={[
                  "min-w-28 rounded-button px-3 py-1.5 text-sm font-semibold transition-colors",
                  available ? "bg-mint text-green hover:bg-lime" : "bg-red-bg text-red hover:bg-orange-bg",
                ].join(" ")}
              >
                {available ? "Available" : "Sold out"}
              </button>
            </li>
          ))}
          {rows.length === 0 && <li className="px-5 py-6 text-muted">No items found.</li>}
        </ul>
      </Card>
    </>
  );
}
