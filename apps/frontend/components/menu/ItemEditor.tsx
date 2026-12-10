"use client";

import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Notice";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { Toggle } from "@/components/ui/Toggle";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { useSave } from "@/lib/data/useSave";
import {
  FOOD_TYPE_LABELS,
  createItem,
  menuPaths,
  updateItem,
  updateOutletItem,
  type Category,
  type FoodType,
  type Item,
  type ItemInput,
  type ModifierGroup,
  type OutletItem,
} from "@/lib/menu/api";
import { changedItemFields, checkItemInput, emptyItemInput, itemToInput } from "@/lib/menu/form";
import type { Station, TaxCategory } from "@/lib/settings/api";

/**
 * PRD MENU-02..05: one item's details, variants, modifier groups, and (for an existing
 * item) its price and kitchen station at each outlet. Saving sends only what changed;
 * price changes land in the audit log.
 */
export function ItemEditor({ item, onSaved }: { item: Item | null; onSaved: (item: Item) => void }) {
  const categories = useApiData<Page<Category>>(menuPaths.activeCategories);
  const taxes = useApiData<Page<TaxCategory>>("/settings/tax-categories/?page_size=100");
  const groups = useApiData<Page<ModifierGroup>>(menuPaths.activeGroups);
  const save = useSave();
  const [baseline, setBaseline] = useState<ItemInput>(() => (item ? itemToInput(item) : emptyItemInput()));
  const [v, setV] = useState<ItemInput>(baseline);
  const [localErrors, setLocalErrors] = useState<Record<string, string[]>>({});
  const errors = { ...save.fieldErrors, ...localErrors };
  const set = <K extends keyof ItemInput>(key: K, value: ItemInput[K]) => setV((s) => ({ ...s, [key]: value }));

  // New item: default to the first category and tax category once they've loaded.
  const category = v.category || categories.data?.results[0]?.public_id || "";
  const taxCategory = v.tax_category || taxes.data?.results[0]?.public_id || "";

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const input = { ...v, category, tax_category: taxCategory };
    const problems = checkItemInput(input);
    setLocalErrors(problems);
    if (Object.keys(problems).length) return;
    const saved = item
      ? await save.run(() => updateItem(item.public_id, { ...changedItemFields(baseline, input), version: item.version }), {
          success: "Item saved.",
        })
      : await save.run(() => createItem(input), { success: "Item added." });
    if (saved) {
      const fresh = itemToInput(saved);
      setBaseline(fresh);
      setV(fresh);
      onSaved(saved);
    }
  }

  const variant = (index: number, patch: Partial<ItemInput["variants"][number]>) =>
    set(
      "variants",
      v.variants.map((row, i) => (i === index ? { ...row, ...patch } : patch.is_default ? { ...row, is_default: false } : row)),
    );

  return (
    <>
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        <div className="grid gap-4 tablet:grid-cols-[1fr_140px]">
          <TextField label="Name" value={v.name} onChange={(e) => set("name", e.target.value)} errors={errors.name} />
          <TextField
            label="Short code"
            value={v.short_code}
            onChange={(e) => set("short_code", e.target.value.toUpperCase())}
            errors={errors.short_code}
            hint="Typed at the POS"
            maxLength={12}
          />
        </div>
        <div className="grid gap-4 tablet:grid-cols-2">
          <SelectField
            label="Category"
            value={category}
            onChange={(e) => set("category", e.target.value)}
            errors={errors.category}
            options={(categories.data?.results ?? []).map((c) => ({ value: c.public_id, label: c.name }))}
          />
          <SelectField
            label="Veg / non-veg"
            value={v.food_type}
            onChange={(e) => set("food_type", e.target.value as FoodType)}
            options={Object.entries(FOOD_TYPE_LABELS).map(([value, label]) => ({ value, label }))}
          />
          <TextField
            label="Price (₹)"
            inputMode="decimal"
            value={v.base_price}
            onChange={(e) => set("base_price", e.target.value)}
            errors={errors.base_price}
            hint={v.variants.length ? "Not used while the item has variants." : "0 is allowed (complimentary items)."}
          />
          <SelectField
            label="Tax category"
            value={taxCategory}
            onChange={(e) => set("tax_category", e.target.value)}
            errors={errors.tax_category}
            options={(taxes.data?.results ?? []).map((t) => ({ value: t.public_id, label: t.name }))}
          />
          <TextField label="HSN/SAC (optional)" value={v.hsn_sac} onChange={(e) => set("hsn_sac", e.target.value)} errors={errors.hsn_sac} hint="Empty = the tax category's code" />
          <TextField label="Description (optional)" value={v.description} onChange={(e) => set("description", e.target.value)} errors={errors.description} />
        </div>
        <div className="flex flex-wrap gap-6">
          <Toggle label="On the menu (active)" checked={v.is_active} onChange={(c) => set("is_active", c)} />
          <Toggle label="Sold by weight or part (0.5 allowed)" checked={v.allow_fractional_qty} onChange={(c) => set("allow_fractional_qty", c)} />
        </div>

        <fieldset className="rounded-card border border-line p-4">
          <legend className="px-1 font-medium">Variants (sizes)</legend>
          <p className="mb-3 text-xs text-muted">e.g. Half and Full. The cashier must pick one; the default is pre-selected.</p>
          {v.variants.map((row, i) => (
            <div key={row.public_id ?? `new-${i}`} className="mb-2 flex flex-wrap items-end gap-2">
              <div className="min-w-[140px] flex-1">
                <TextField label="Variant" value={row.name} onChange={(e) => variant(i, { name: e.target.value })} />
              </div>
              <div className="w-28 min-w-[100px]">
                <TextField label="Price (₹)" inputMode="decimal" value={row.price} onChange={(e) => variant(i, { price: e.target.value })} />
              </div>
              <label className="flex items-center gap-1.5 pb-3 text-xs">
                <input type="radio" name="default-variant" checked={row.is_default} onChange={() => variant(i, { is_default: true })} className="accent-green" />
                Default
              </label>
              <button type="button" className="pb-3 text-xs text-red hover:underline" onClick={() => set("variants", v.variants.filter((_, j) => j !== i))}>
                Remove
              </button>
            </div>
          ))}
          {errors.variants && <p className="mb-2 text-xs text-red">{errors.variants.join(" ")}</p>}
          <button
            type="button"
            className="text-sm font-medium text-green hover:underline"
            onClick={() => set("variants", [...v.variants, { name: "", price: "", is_default: v.variants.length === 0 }])}
          >
            Add a variant
          </button>
        </fieldset>

        <fieldset className="rounded-card border border-line p-4">
          <legend className="px-1 font-medium">Modifier groups</legend>
          {(groups.data?.results ?? []).length === 0 ? (
            <p className="text-xs text-muted">No modifier groups yet (Menu → Modifier groups).</p>
          ) : (
            <div className="flex flex-wrap gap-4">
              {(groups.data?.results ?? []).map((g) => (
                <Toggle
                  key={g.public_id}
                  label={g.name}
                  hint={`${g.options.map((o) => o.name).join(", ")}`}
                  checked={v.modifier_group_ids.includes(g.public_id)}
                  onChange={(on) =>
                    set(
                      "modifier_group_ids",
                      on ? [...v.modifier_group_ids, g.public_id] : v.modifier_group_ids.filter((id) => id !== g.public_id),
                    )
                  }
                />
              ))}
            </div>
          )}
        </fieldset>

        {save.message && <Notice tone={save.tone}>{save.message}</Notice>}
        <Button type="submit" busy={save.busy} busyLabel="Saving…">
          {item ? "Save item" : "Add item"}
        </Button>
      </form>
      {item && <OutletRows item={item} hasVariants={item.variants.length > 0} onSaved={onSaved} />}
    </>
  );
}

function OutletRows({ item, hasVariants, onSaved }: { item: Item; hasVariants: boolean; onSaved: (item: Item) => void }) {
  const stations = useApiData<Page<Station>>("/stations/?page_size=100");
  if (item.outlets.length === 0) return null;
  return (
    <section className="mt-6 border-t border-line pt-5">
      <h3 className="font-semibold">At each outlet</h3>
      <p className="mb-3 text-xs text-muted">
        An outlet price replaces the menu price there{hasVariants ? " (not for items with variants)" : ""}. Empty station = the
        outlet&apos;s default.
      </p>
      <ul className="space-y-3">
        {item.outlets.map((row) => (
          <OutletRow
            key={`${row.outlet}:${row.price_override}:${row.station}`}
            item={item}
            row={row}
            hasVariants={hasVariants}
            stations={(stations.data?.results ?? []).filter((s) => s.outlet === row.outlet)}
            onSaved={onSaved}
          />
        ))}
      </ul>
    </section>
  );
}

function OutletRow({
  item,
  row,
  hasVariants,
  stations,
  onSaved,
}: {
  item: Item;
  row: OutletItem;
  hasVariants: boolean;
  stations: Station[];
  onSaved: (item: Item) => void;
}) {
  const save = useSave();
  const [price, setPrice] = useState(row.price_override ?? "");
  const [station, setStation] = useState(row.station ?? "");
  return (
    <li className="rounded-card bg-paper p-3">
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={async (e) => {
          e.preventDefault();
          const body = { station: station || null, ...(hasVariants ? {} : { price_override: price.trim() || null }) };
          const saved = await save.run(() => updateOutletItem(item.public_id, row.outlet, body), { success: "Saved." });
          if (saved) onSaved(saved);
        }}
      >
        <p className="w-full font-medium">
          {row.outlet_name} {!row.is_available && <span className="text-xs text-orange">· sold out today</span>}
        </p>
        {!hasVariants && (
          <div className="w-32">
            <TextField label="Outlet price (₹)" inputMode="decimal" placeholder={item.base_price} value={price} onChange={(e) => setPrice(e.target.value)} errors={save.fieldErrors.price_override} />
          </div>
        )}
        <div className="w-44">
          <SelectField
            label="Kitchen station"
            value={station}
            onChange={(e) => setStation(e.target.value)}
            errors={save.fieldErrors.station}
            options={[{ value: "", label: "Default station" }, ...stations.map((s) => ({ value: s.public_id, label: s.name }))]}
          />
        </div>
        <Button type="submit" block={false} variant="secondary" busy={save.busy}>
          Save
        </Button>
        {save.message && <p className={`w-full text-xs ${save.tone === "success" ? "text-green" : "text-red"}`}>{save.message}</p>}
      </form>
    </li>
  );
}
