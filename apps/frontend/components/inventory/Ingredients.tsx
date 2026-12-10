"use client";

import { useState, type FormEvent } from "react";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { useCan } from "@/components/session/SessionProvider";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { Panel } from "@/components/ui/Panel";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { Toggle } from "@/components/ui/Toggle";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { useSave } from "@/lib/data/useSave";
import {
  BASE_UNITS,
  INVENTORY,
  createIngredient,
  createUnit,
  formatQty,
  inventoryPaths,
  setLevels,
  updateIngredient,
  type ConversionInput,
  type Ingredient,
  type Unit,
} from "@/lib/inventory/api";

const BASE_LABELS: Record<string, string> = { g: "grams (g)", ml: "millilitres (ml)", pc: "pieces (pc)" };

/**
 * Ingredients (build plan §12.1-12.3): what is stocked, in which base unit it is counted
 * (fixed once it has stock or recipes), the unit it is bought in, and pack sizes like
 * "box = 40 pc". Reorder levels are per outlet.
 */
export function IngredientsScreen() {
  const canManage = useCan(INVENTORY.manage);
  const [search, setSearch] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [editing, setEditing] = useState<Ingredient | "new" | null>(null);
  const list = useApiData<Page<Ingredient>>(inventoryPaths.ingredients({ search: search.trim(), active: showArchived ? "all" : "true" }));
  const units = useApiData<Page<Unit>>(inventoryPaths.units);
  if (list.error && !list.data) return <ApiErrorState error={list.error} />;
  if (!list.data || !units.data) return <p className="text-muted">Loading…</p>;
  const rows = list.data.results;

  return (
    <>
      <Card className="mb-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-full max-w-xs min-w-0 flex-1">
            <TextField label="Find" type="search" value={search} placeholder="Paneer, dairy…" onChange={(e) => setSearch(e.target.value)} />
          </div>
          <div className="pb-2">
            <Toggle label="Show archived" checked={showArchived} onChange={setShowArchived} />
          </div>
          {canManage && (
            <Button block={false} className="ml-auto" onClick={() => setEditing("new")}>
              Add ingredient
            </Button>
          )}
        </div>
      </Card>
      <Card className="p-0">
        {rows.length === 0 ? (
          <EmptyState
            title={search.trim() ? "No match" : "No ingredients yet"}
            description={search.trim() ? "Try another name." : "Add what the kitchen stocks: paneer, flour, milk, oil…"}
          />
        ) : (
          <ul className="divide-y divide-line">
            {rows.map((i) => (
              <li key={i.public_id}>
                <button
                  type="button"
                  disabled={!canManage}
                  onClick={() => setEditing(i)}
                  className="grid w-full grid-cols-[1fr_auto] items-center gap-3 px-4 py-3 text-left enabled:hover:bg-paper tablet:px-5"
                >
                  <span className="min-w-0">
                    <span className="font-medium">{i.name}</span> {!i.is_active && <Badge>Archived</Badge>}
                    <span className="block text-xs text-muted">
                      {[i.category, `counted in ${i.base_uom}`, i.purchase_uom ? `bought in ${i.purchase_uom}` : ""].filter(Boolean).join(" · ")}
                      {i.conversions.map((c) => ` · 1 ${c.uom} = ${formatQty(c.factor, i.base_uom)}`).join("")}
                    </span>
                  </span>
                  {canManage && <span className="text-sm text-green">Edit</span>}
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {canManage && <PackUnitForm units={units.data.results} onAdded={units.reload} />}
      <Panel title={editing === "new" ? "New ingredient" : (editing?.name ?? "Ingredient")} open={editing !== null} onClose={() => setEditing(null)}>
        {editing !== null && (
          <IngredientForm
            key={editing === "new" ? "new" : editing.public_id}
            ingredient={editing === "new" ? null : editing}
            units={units.data.results}
            onSaved={(saved) => {
              list.reload();
              setEditing(saved);
            }}
          />
        )}
      </Panel>
    </>
  );
}

export function IngredientForm({ ingredient, units, onSaved }: { ingredient: Ingredient | null; units: Unit[]; onSaved: (i: Ingredient) => void }) {
  const save = useSave();
  const [name, setName] = useState(ingredient?.name ?? "");
  const [category, setCategory] = useState(ingredient?.category ?? "");
  const [base, setBase] = useState(ingredient?.base_uom ?? "g");
  const [buy, setBuy] = useState(ingredient?.purchase_uom ?? "");
  const [packs, setPacks] = useState<ConversionInput[]>(ingredient?.conversions.map((c) => ({ uom: c.uom, factor: c.factor })) ?? []);
  const baseUnit = units.find((u) => u.code === base);
  const sameKind = units.filter((u) => baseUnit && u.dimension === baseUnit.dimension && u.factor).map((u) => u.code);
  const packUnits = units.filter((u) => u.dimension === "PACK");
  const buyChoices = [...new Set([...sameKind, ...packs.map((p) => p.uom).filter(Boolean)])];

  async function submit(event: FormEvent) {
    event.preventDefault();
    const body = {
      name: name.trim(),
      category: category.trim(),
      base_uom: base,
      purchase_uom: buy || null,
      conversions: packs.filter((p) => p.uom && p.factor),
    };
    const saved = await save.run(
      () => (ingredient ? updateIngredient(ingredient.public_id, { ...body, version: ingredient.version ?? 1 }) : createIngredient(body)),
      { success: ingredient ? "Saved." : `Added ${body.name}.` },
    );
    if (saved) onSaved(saved);
  }

  async function archive(active: boolean) {
    if (!ingredient) return;
    const saved = await save.run(() => updateIngredient(ingredient.public_id, { is_active: active, version: ingredient.version ?? 1 }), {
      success: active ? "Restored." : "Archived: it no longer shows on new forms.",
    });
    if (saved) onSaved(saved);
  }

  return (
    <>
      <form onSubmit={(e) => void submit(e)} className="grid gap-3" aria-label="Ingredient">
        <TextField label="Name" value={name} maxLength={100} errors={save.fieldErrors.name} onChange={(e) => setName(e.target.value)} />
        <TextField label="Category" value={category} maxLength={60} placeholder="Dairy" errors={save.fieldErrors.category} onChange={(e) => setCategory(e.target.value)} />
        <SelectField
          label="Counted in"
          value={base}
          hint={ingredient ? "Can't change once it has stock or is in a recipe." : "Stock, recipes and costs all use this unit."}
          errors={save.fieldErrors.base_uom}
          onChange={(e) => {
            setBase(e.target.value);
            setBuy("");
          }}
          options={BASE_UNITS.map((u) => ({ value: u, label: BASE_LABELS[u] ?? u }))}
        />
        <fieldset className="grid gap-2 rounded-card border border-line p-4">
          <legend className="px-1 font-semibold">Pack sizes</legend>
          <p className="text-xs text-muted">For things bought by the box, tray or crate: how many {base} are in one.</p>
          {packs.map((p, n) => (
            <div key={n} className="grid grid-cols-[1fr_1fr_auto] items-end gap-2">
              <SelectField
                label="Pack"
                value={p.uom}
                errors={save.fieldErrors[`conversions[${n}].uom`]}
                onChange={(e) => setPacks(packs.map((x, i) => (i === n ? { ...x, uom: e.target.value } : x)))}
                options={[{ value: "", label: "Choose…" }, ...packUnits.map((u) => ({ value: u.code, label: u.name || u.code }))]}
              />
              <TextField
                label={`${base} in one`}
                inputMode="decimal"
                value={p.factor}
                errors={save.fieldErrors[`conversions[${n}].factor`]}
                onChange={(e) => setPacks(packs.map((x, i) => (i === n ? { ...x, factor: e.target.value } : x)))}
              />
              <button type="button" className="pb-3 text-sm text-red hover:underline" onClick={() => setPacks(packs.filter((_, i) => i !== n))}>
                Remove
              </button>
            </div>
          ))}
          <button type="button" className="justify-self-start text-sm font-semibold text-green hover:underline" onClick={() => setPacks([...packs, { uom: "", factor: "" }])}>
            Add a pack size
          </button>
        </fieldset>
        <SelectField
          label="Usually bought in"
          value={buy}
          errors={save.fieldErrors.purchase_uom}
          onChange={(e) => setBuy(e.target.value)}
          options={[{ value: "", label: `${base} (same as counted)` }, ...buyChoices.map((u) => ({ value: u, label: u }))]}
        />
        {save.message && (
          <Notice tone={save.tone}>
            {save.message}
            {save.fieldErrors.is_active && <span className="mt-1 block">Used in: {save.fieldErrors.is_active.join(", ")}</span>}
          </Notice>
        )}
        <Button type="submit" busy={save.busy} busyLabel="Saving…" disabled={!name.trim()}>
          {ingredient ? "Save" : "Add ingredient"}
        </Button>
        {ingredient && (
          <Button variant={ingredient.is_active ? "danger" : "secondary"} onClick={() => void archive(!ingredient.is_active)}>
            {ingredient.is_active ? "Archive" : "Restore"}
          </Button>
        )}
      </form>
      {ingredient && <LevelsForm ingredient={ingredient} />}
    </>
  );
}

function LevelsForm({ ingredient }: { ingredient: Ingredient }) {
  const { list, outlet, choose } = useOutletChoice("inventory.outlet");
  const save = useSave();
  const current = ingredient.levels.find((l) => l.outlet === outlet?.public_id);
  const [values, setValues] = useState<{ for: string; reorder: string; critical: string } | null>(null);
  if (!outlet) return null;
  const shown = values?.for === outlet.public_id ? values : { for: outlet.public_id, reorder: current?.reorder_level ?? "0", critical: current?.critical_level ?? "0" };

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!outlet) return;
    await save.run(() => setLevels(ingredient.public_id, { outlet: outlet.public_id, reorder_level: shown.reorder, critical_level: shown.critical }), {
      success: `Levels saved for ${outlet.name}.`,
    });
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="mt-6 grid gap-3 border-t border-line pt-5" aria-label="Reorder levels">
      <h3 className="font-semibold">Reorder levels</h3>
      <p className="text-xs text-muted">In {ingredient.base_uom}. Below the reorder level it shows as low; below critical, as critical. 0 = no alert.</p>
      <OutletPicker list={list} outlet={outlet} choose={choose} />
      <div className="grid grid-cols-2 gap-3">
        <TextField
          label={`Reorder at (${ingredient.base_uom})`}
          inputMode="decimal"
          value={shown.reorder}
          errors={save.fieldErrors.reorder_level}
          onChange={(e) => setValues({ ...shown, reorder: e.target.value })}
        />
        <TextField
          label={`Critical at (${ingredient.base_uom})`}
          inputMode="decimal"
          value={shown.critical}
          errors={save.fieldErrors.critical_level}
          onChange={(e) => setValues({ ...shown, critical: e.target.value })}
        />
      </div>
      {save.message && <Notice tone={save.tone}>{save.message}</Notice>}
      <Button type="submit" variant="secondary" busy={save.busy}>
        Save levels
      </Button>
    </form>
  );
}

function PackUnitForm({ units, onAdded }: { units: Unit[]; onAdded: () => void }) {
  const save = useSave();
  const [code, setCode] = useState("");
  const packs = units.filter((u) => u.dimension === "PACK").map((u) => u.code);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const trimmed = code.trim().toLowerCase();
    if (await save.run(() => createUnit({ code: trimmed, name: trimmed, dimension: "PACK", factor: null }), { success: `Added "${trimmed}".` })) {
      setCode("");
      onAdded();
    }
  }

  return (
    <PageSection title="Pack units" description={`Packs you can give ingredients a size for: ${packs.join(", ") || "none yet"}.`}>
      <form onSubmit={(e) => void submit(e)} className="flex flex-wrap items-end gap-3">
        <div className="w-full max-w-xs min-w-0 flex-1">
          <TextField label="New pack unit" value={code} maxLength={20} placeholder="sack" errors={save.fieldErrors.code} onChange={(e) => setCode(e.target.value)} />
        </div>
        <Button type="submit" block={false} variant="secondary" busy={save.busy} disabled={!code.trim()}>
          Add unit
        </Button>
      </form>
      {save.message && (
        <div className="mt-3">
          <Notice tone={save.tone}>{save.message}</Notice>
        </div>
      )}
    </PageSection>
  );
}
