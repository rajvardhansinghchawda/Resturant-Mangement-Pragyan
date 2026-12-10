"use client";

import { useState } from "react";
import { useCan } from "@/components/session/SessionProvider";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { Panel } from "@/components/ui/Panel";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { itemsPath, menuPaths, type Category, type Item, type ItemFilters } from "@/lib/menu/api";
import { formatINR } from "@/lib/money";
import { FoodTypeMark } from "./FoodTypeMark";
import { ItemEditor } from "./ItemEditor";

/**
 * PRD MENU-01/02: the menu list. Search by name or short code, filter by category and
 * status. Owners and admins (menu.edit) open an item to edit it; everyone else reads.
 */
export function MenuItems() {
  const canEdit = useCan("menu.edit");
  const [filters, setFilters] = useState<ItemFilters>({ search: "", category: "", status: "active", page: 1 });
  const items = useApiData<Page<Item>>(itemsPath(filters));
  const categories = useApiData<Page<Category>>(menuPaths.categories);
  const [editing, setEditing] = useState<Item | "new" | null>(null);
  const [flash, setFlash] = useState<string | null>(null);
  const set = (patch: Partial<ItemFilters>) => setFilters((f) => ({ ...f, page: 1, ...patch }));

  return (
    <>
      <Card className="mb-5">
        <div className="grid gap-3 min-[520px]:grid-cols-2 desktop:grid-cols-[1fr_200px_160px_auto] desktop:items-end">
          <TextField
            label="Search"
            type="search"
            placeholder="Name or short code, e.g. PBM"
            value={filters.search}
            onChange={(e) => set({ search: e.target.value })}
          />
          <SelectField
            label="Category"
            value={filters.category}
            onChange={(e) => set({ category: e.target.value })}
            options={[
              { value: "", label: "All categories" },
              ...(categories.data?.results ?? []).map((c) => ({ value: c.public_id, label: c.name })),
            ]}
          />
          <SelectField
            label="Status"
            value={filters.status}
            onChange={(e) => set({ status: e.target.value as ItemFilters["status"] })}
            options={[
              { value: "active", label: "Active" },
              { value: "inactive", label: "Inactive" },
              { value: "all", label: "All" },
            ]}
          />
          {canEdit && (
            <Button
              block={false}
              onClick={() => {
                setFlash(null);
                setEditing("new");
              }}
            >
              Add item
            </Button>
          )}
        </div>
      </Card>

      {items.error && !items.data ? (
        <ApiErrorState error={items.error} />
      ) : !items.data ? (
        <p className="text-muted">Loading menu…</p>
      ) : items.data.count === 0 ? (
        <Card>
          <EmptyState
            title={filters.search || filters.category ? "No items match" : "The menu is empty"}
            description={
              filters.search || filters.category
                ? "Try another search or category."
                : "Add items one by one, or import the whole menu from a spreadsheet (Import CSV)."
            }
          />
        </Card>
      ) : (
        <Card className="p-0">
          <div tabIndex={0} role="region" aria-labelledby="menu-items-caption" className="responsive-table-wrap">
            <table
              data-responsive-stack=""
              style={{ "--label-2": '"Code"', "--label-3": '"Category"', "--label-4": '"Price"', "--label-5": '"Status"' } as React.CSSProperties}
              className="w-full text-left"
            >
              <caption id="menu-items-caption" className="sr-only">Menu items</caption>
            <thead className="border-b border-line text-xs text-muted uppercase">
              <tr>
                <th scope="col" className="px-5 py-3 font-medium">Item</th>
                <th scope="col" className="px-3 py-3 font-medium">Code</th>
                <th scope="col" className="px-3 py-3 font-medium">Category</th>
                <th scope="col" className="px-3 py-3 text-right font-medium">Price</th>
                <th scope="col" className="px-3 py-3 font-medium">Status</th>
                <th scope="col" className="px-5 py-3"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody className={items.loading ? "opacity-60" : ""}>
              {items.data.results.map((item) => {
                const soldOut = item.outlets.filter((o) => !o.is_available).map((o) => o.outlet_name);
                return (
                  <tr key={item.public_id} className="border-b border-line last:border-0">
                    <td className="px-5 py-3">
                      <span className="flex items-center gap-2 font-medium">
                        <FoodTypeMark type={item.food_type} />
                        {item.name}
                      </span>
                      {item.variants.length > 0 && (
                        <span className="text-xs text-muted">{item.variants.map((v) => `${v.name} ${formatINR(v.price)}`).join(" · ")}</span>
                      )}
                    </td>
                    <td className="px-3 py-3 font-mono text-xs">{item.short_code}</td>
                    <td className="px-3 py-3 text-muted">{item.category_name}</td>
                    <td className="px-3 py-3 text-right tabular-nums">{formatINR(item.base_price)}</td>
                    <td className="px-3 py-3">
                      {!item.is_active ? (
                        <Badge>Inactive</Badge>
                      ) : soldOut.length ? (
                        <Badge tone="warn">Sold out: {soldOut.join(", ")}</Badge>
                      ) : (
                        <Badge tone="good">On sale</Badge>
                      )}
                    </td>
                    <td className="px-5 py-3 text-right">
                      {canEdit && (
                        <button type="button" className="font-medium text-green hover:underline" onClick={() => {
                            setFlash(null);
                            setEditing(item);
                          }}>
                          Edit<span className="sr-only"> {item.name}</span>
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
            </table>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-muted tablet:px-5">
            <span>{items.data.count} items</span>
            <span className="flex gap-2">
              <Button block={false} variant="secondary" disabled={!items.data.previous} onClick={() => setFilters((f) => ({ ...f, page: f.page - 1 }))}>
                Previous
              </Button>
              <Button block={false} variant="secondary" disabled={!items.data.next} onClick={() => setFilters((f) => ({ ...f, page: f.page + 1 }))}>
                Next
              </Button>
            </span>
          </div>
        </Card>
      )}

      <Panel
        title={editing === "new" ? "New item" : editing ? `Edit ${editing.name}` : ""}
        open={editing !== null}
        onClose={() => {
          setEditing(null);
          setFlash(null);
        }}
      >
        {flash && (
          <div className="mb-4">
            <Notice tone="success">{flash}</Notice>
          </div>
        )}
        {editing !== null && (
          <ItemEditor
            key={editing === "new" ? "new" : editing.public_id}
            item={editing === "new" ? null : editing}
            onSaved={(saved) => {
              if (editing === "new") setFlash(`${saved.name} added. You can now set its price and station at each outlet.`);
              items.reload();
              setEditing(saved);
            }}
          />
        )}
      </Panel>
    </>
  );
}
