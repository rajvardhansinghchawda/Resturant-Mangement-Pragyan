"use client";

import { useState } from "react";
import { FoodTypeMark } from "@/components/menu/FoodTypeMark";
import { formatINR } from "@/lib/money";
import type { PosItem, PosMenu } from "@/lib/orders/api";

/**
 * The POS menu: category tabs, a search box that matches name or short code (type
 * "PBM" for Paneer Butter Masala), and big tap targets. Sold-out items stay visible but
 * can't be tapped (M1).
 */
export function MenuGrid({ menu, onPick }: { menu: PosMenu; onPick: (item: PosItem) => void }) {
  const [category, setCategory] = useState<string>("");
  const [search, setSearch] = useState("");
  const query = search.trim().toLowerCase();
  const categories = menu.categories.filter((c) => c.items.length > 0);
  const active = categories.find((c) => c.id === category) ?? null;
  const items = query
    ? categories.flatMap((c) => c.items).filter((i) => i.name.toLowerCase().includes(query) || i.short_code.toLowerCase().startsWith(query))
    : (active?.items ?? categories.flatMap((c) => c.items));

  return (
    <div className="flex min-h-0 flex-col">
      <input
        type="search"
        aria-label="Find an item by name or short code"
        placeholder="Find: name or short code"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && items.length === 1 && items[0]!.is_available) {
            onPick(items[0]!);
            setSearch("");
          }
        }}
        className="mb-3 w-full rounded-input border border-field bg-white px-3 py-2.5 outline-none focus:border-green2 focus:ring-3 focus:ring-green2/20"
      />
      <div role="tablist" aria-label="Menu categories" className="mb-3 flex gap-2 overflow-x-auto pb-1">
        {[{ id: "", name: "All" }, ...categories].map((c) => (
          <button
            key={c.id || "all"}
            type="button"
            role="tab"
            aria-selected={(active?.id ?? "") === c.id}
            onClick={() => setCategory(c.id)}
            className={[
              "whitespace-nowrap rounded-full px-3 py-1.5 text-sm font-medium",
              (active?.id ?? "") === c.id ? "bg-green text-white" : "bg-white text-ink ring-1 ring-line hover:bg-paper",
            ].join(" ")}
          >
            {c.name}
          </button>
        ))}
      </div>
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(144px,1fr))] gap-2 overflow-y-auto">
        {items.map((item) => (
          <li key={item.id}>
            <button
              type="button"
              disabled={!item.is_available}
              onClick={() => onPick(item)}
              className="flex h-full min-h-20 w-full flex-col items-start justify-between rounded-card border border-line bg-white p-3 text-left hover:border-green2 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span className="flex items-start gap-1.5">
                <FoodTypeMark type={item.food_type} />
                <span className="font-medium leading-tight">{item.name}</span>
              </span>
              <span className="mt-2 flex w-full items-center justify-between text-sm">
                <span className="font-mono text-xs text-muted">{item.short_code}</span>
                <span className="font-semibold">
                  {!item.is_available ? "Sold out" : item.variants.length ? `from ${formatINR(minVariantPrice(item))}` : formatINR(item.price)}
                </span>
              </span>
            </button>
          </li>
        ))}
        {items.length === 0 && <li className="col-span-full py-8 text-center text-muted">No items match.</li>}
      </ul>
    </div>
  );
}

function minVariantPrice(item: PosItem): string {
  return item.variants.reduce((min, v) => (Number(v.price) < Number(min) ? v.price : min), item.variants[0]!.price);
}
