"use client";

import { useState, type FormEvent } from "react";
import { useOutletChoice } from "@/components/orders/useOutletChoice";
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
import { useApiData, type Page } from "@/lib/data/useApiData";
import { useSave } from "@/lib/data/useSave";
import {
  INVENTORY,
  createRecipe,
  formatQty,
  inventoryPaths,
  setModifierRecipe,
  unitChoices,
  updateRecipe,
  type Coverage,
  type Ingredient,
  type ModifierRecipe,
  type Recipe,
  type RecipeLineInput,
  type Unit,
} from "@/lib/inventory/api";
import type { Item } from "@/lib/menu/api";

type Lookups = { ingredients: Ingredient[]; units: Unit[] };

/**
 * Recipes (build plan §12.4-12.5): what one portion of a menu item uses. A size (variant)
 * can have its own recipe; otherwise the item's recipe is used. Items sold without a
 * recipe don't move stock, so coverage shows what is still missing.
 */
export function RecipesScreen() {
  const canManage = useCan(INVENTORY.manage);
  const { outlet } = useOutletChoice("inventory.outlet");
  const items = useApiData<Page<Item>>("/menu/items/?status=active&page_size=100");
  const recipes = useApiData<Page<Recipe>>(inventoryPaths.recipes());
  const ingredients = useApiData<Page<Ingredient>>(inventoryPaths.ingredients());
  const units = useApiData<Page<Unit>>(inventoryPaths.units);
  const coverage = useApiData<Coverage>(outlet ? inventoryPaths.coverage(outlet.public_id) : null);
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<Item | null>(null);
  const error = items.error ?? recipes.error;
  if (error && !(items.data && recipes.data)) return <ApiErrorState error={error} />;
  if (!items.data || !recipes.data || !ingredients.data || !units.data) return <p className="text-muted">Loading…</p>;
  const lookups: Lookups = { ingredients: ingredients.data.results, units: units.data.results };
  const byItem = new Map<string, Recipe[]>();
  for (const r of recipes.data.results) byItem.set(r.menu_item, [...(byItem.get(r.menu_item) ?? []), r]);
  const term = search.trim().toLowerCase();
  const shown = items.data.results.filter((i) => !term || i.name.toLowerCase().includes(term) || i.short_code.toLowerCase() === term);
  const c = coverage.data;

  return (
    <>
      {c && (
        <div className="mb-4 grid gap-3 min-[520px]:grid-cols-2" data-testid="coverage">
          <Card>
            <p className="text-xs text-muted">Menu items with a recipe</p>
            <p className="text-xl font-semibold">{Number(c.menu_coverage_pct)}%</p>
            <p className="text-xs text-muted">
              {c.menu_items_with_recipe} of {c.menu_items}
            </p>
          </Card>
          <Card>
            <p className="text-xs text-muted">Sales covered by a recipe</p>
            <p className="text-xl font-semibold">{Number(c.sales_coverage_pct)}%</p>
            <p className="text-xs text-muted">
              {c.sold_without_recipe.length ? `Not tracked: ${c.sold_without_recipe.map((s) => s.name).join(", ")}` : "Every sale moved stock"}
            </p>
          </Card>
        </div>
      )}
      <Card className="mb-4">
        <div className="max-w-xs">
          <TextField label="Find an item" type="search" value={search} placeholder="Paneer, PBM…" onChange={(e) => setSearch(e.target.value)} />
        </div>
      </Card>
      <Card className="p-0">
        {shown.length === 0 ? (
          <EmptyState title="No menu items" description="Add menu items first; then give each a recipe." />
        ) : (
          <ul className="divide-y divide-line">
            {shown.map((item) => {
              const own = byItem.get(item.public_id) ?? [];
              const main = own.find((r) => r.variant === null);
              return (
                <li key={item.public_id}>
                  <button type="button" onClick={() => setOpen(item)} className="grid w-full grid-cols-[1fr_auto] items-center gap-3 px-4 py-3 text-left hover:bg-paper tablet:px-5">
                    <span className="min-w-0">
                      <span className="font-medium">{item.name}</span> <span className="text-xs text-muted">{item.short_code}</span>
                      <span className="block truncate text-xs text-muted">
                        {main ? main.lines.map((l) => `${l.ingredient_name} ${formatQty(l.base_quantity, l.base_uom)}`).join(" · ") : ""}
                        {own.length > (main ? 1 : 0) ? ` · ${own.length - (main ? 1 : 0)} size recipe(s)` : ""}
                      </span>
                    </span>
                    {own.length ? <Badge tone="good">Recipe</Badge> : <Badge tone="warn">No recipe</Badge>}
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </Card>
      <ModifierRecipes lookups={lookups} canManage={canManage} />
      <Panel title={open ? `Recipe: ${open.name}` : "Recipe"} open={open !== null} onClose={() => setOpen(null)}>
        {open && <ItemRecipes key={open.public_id} item={open} recipes={byItem.get(open.public_id) ?? []} lookups={lookups} canManage={canManage} onSaved={recipes.reload} />}
      </Panel>
    </>
  );
}

function ItemRecipes({
  item,
  recipes,
  lookups,
  canManage,
  onSaved,
}: {
  item: Item;
  recipes: Recipe[];
  lookups: Lookups;
  canManage: boolean;
  onSaved: () => void;
}) {
  const choices = [{ value: "", label: "The item (every size)" }, ...item.variants.map((v) => ({ value: v.public_id ?? "", label: v.name }))];
  const [variant, setVariant] = useState("");
  const recipe = recipes.find((r) => (r.variant ?? "") === variant) ?? null;
  return (
    <>
      {item.variants.length > 0 && (
        <div className="mb-4">
          <SelectField
            label="Recipe for"
            value={variant}
            hint="A size without its own recipe uses the item's."
            onChange={(e) => setVariant(e.target.value)}
            options={choices.map((c) => ({ ...c, label: c.label + (recipes.some((r) => (r.variant ?? "") === c.value) ? "" : " (none)") }))}
          />
        </div>
      )}
      {canManage ? (
        <RecipeForm key={`${variant}:${recipe?.public_id ?? "new"}:${recipe?.version ?? 0}`} item={item} variant={variant || null} recipe={recipe} lookups={lookups} onSaved={onSaved} />
      ) : recipe ? (
        <RecipeView recipe={recipe} />
      ) : (
        <EmptyState title="No recipe" description="Someone with inventory set-up rights can add one." />
      )}
    </>
  );
}

function RecipeView({ recipe }: { recipe: Recipe }) {
  return (
    <ul className="divide-y divide-line">
      {recipe.lines.map((l) => (
        <li key={l.ingredient} className="flex justify-between py-2">
          <span>{l.ingredient_name}</span>
          <span className="tabular-nums">
            {formatQty(l.quantity, l.uom)}
            {Number(l.wastage_pct) > 0 ? ` +${Number(l.wastage_pct)}%` : ""}
          </span>
        </li>
      ))}
    </ul>
  );
}

const EMPTY_LINE: RecipeLineInput = { ingredient: "", quantity: "", uom: "", wastage_pct: "0" };

export function RecipeForm({
  item,
  variant,
  recipe,
  lookups,
  onSaved,
}: {
  item: Item;
  variant: string | null;
  recipe: Recipe | null;
  lookups: Lookups;
  onSaved: () => void;
}) {
  const save = useSave();
  const [yieldQty, setYieldQty] = useState(recipe ? String(Number(recipe.yield_qty ?? "1")) : "1");
  const [notes, setNotes] = useState(recipe?.notes ?? "");
  const [lines, setLines] = useState<RecipeLineInput[]>(
    recipe ? recipe.lines.map((l) => ({ ingredient: l.ingredient, quantity: String(Number(l.quantity)), uom: l.uom, wastage_pct: String(Number(l.wastage_pct)) })) : [EMPTY_LINE],
  );
  const byId = new Map(lookups.ingredients.map((i) => [i.public_id, i]));

  function change(n: number, patch: Partial<RecipeLineInput>) {
    setLines(lines.map((l, i) => (i === n ? { ...l, ...patch } : l)));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const body = lines.filter((l) => l.ingredient && l.quantity);
    const saved = await save.run(
      () =>
        recipe
          ? updateRecipe(recipe.public_id, { version: recipe.version ?? 1, yield_qty: yieldQty, notes, lines: body })
          : createRecipe({ menu_item: item.public_id, variant, yield_qty: yieldQty, notes, lines: body }),
      { success: "Recipe saved." },
    );
    if (saved) onSaved();
  }

  async function switchOff() {
    if (!recipe) return;
    if (await save.run(() => updateRecipe(recipe.public_id, { version: recipe.version ?? 1, is_active: false }), { success: "Recipe switched off." })) onSaved();
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="grid gap-3" aria-label="Recipe">
      {lines.map((line, n) => {
        const ingredient = byId.get(line.ingredient);
        const unitList = ingredient ? unitChoices(ingredient, lookups.units) : [];
        return (
          <fieldset key={n} className="grid gap-2 rounded-card border border-line p-3">
            <legend className="sr-only">Ingredient {n + 1}</legend>
            <SelectField
              label="Ingredient"
              value={line.ingredient}
              errors={save.fieldErrors[`lines[${n}].ingredient`]}
              onChange={(e) => change(n, { ingredient: e.target.value, uom: byId.get(e.target.value)?.base_uom ?? "" })}
              options={[{ value: "", label: "Choose…" }, ...lookups.ingredients.map((i) => ({ value: i.public_id, label: i.name }))]}
            />
            <div className="grid grid-cols-[1fr_1fr_1fr_auto] items-end gap-2">
              <TextField label="Quantity" inputMode="decimal" value={line.quantity} errors={save.fieldErrors[`lines[${n}].quantity`]} onChange={(e) => change(n, { quantity: e.target.value })} />
              <SelectField
                label="Unit"
                value={line.uom}
                errors={save.fieldErrors[`lines[${n}].uom`]}
                onChange={(e) => change(n, { uom: e.target.value })}
                options={unitList.length ? unitList.map((u) => ({ value: u, label: u })) : [{ value: "", label: "—" }]}
              />
              <TextField
                label="Wastage %"
                inputMode="decimal"
                value={line.wastage_pct}
                errors={save.fieldErrors[`lines[${n}].wastage_pct`]}
                onChange={(e) => change(n, { wastage_pct: e.target.value })}
              />
              <button type="button" className="pb-3 text-sm text-red hover:underline" aria-label={`Remove ingredient ${n + 1}`} onClick={() => setLines(lines.filter((_, i) => i !== n))}>
                Remove
              </button>
            </div>
          </fieldset>
        );
      })}
      {save.fieldErrors.lines && <Notice tone="error">{save.fieldErrors.lines.join(" ")}</Notice>}
      <button type="button" className="justify-self-start text-sm font-semibold text-green hover:underline" onClick={() => setLines([...lines, EMPTY_LINE])}>
        Add an ingredient
      </button>
      <TextField
        label="Makes (portions)"
        inputMode="decimal"
        value={yieldQty}
        hint="For batch recipes: 1 kg of dough that makes 12 naan → 12. The quantities above are for the whole batch."
        errors={save.fieldErrors.yield_qty}
        onChange={(e) => setYieldQty(e.target.value)}
      />
      <TextField label="Notes" value={notes} maxLength={300} errors={save.fieldErrors.notes} onChange={(e) => setNotes(e.target.value)} />
      {save.message && <Notice tone={save.tone}>{save.message}</Notice>}
      <Button type="submit" busy={save.busy} busyLabel="Saving…">
        {recipe ? "Save recipe" : "Add recipe"}
      </Button>
      {recipe && (
        <Button variant="danger" onClick={() => void switchOff()}>
          Switch off this recipe
        </Button>
      )}
    </form>
  );
}

function ModifierRecipes({ lookups, canManage }: { lookups: Lookups; canManage: boolean }) {
  const list = useApiData<Page<ModifierRecipe>>(inventoryPaths.modifierRecipes);
  const [editing, setEditing] = useState<ModifierRecipe | null>(null);
  if (!list.data) return null;
  return (
    <PageSection title="Modifiers" description="What an option like “Extra butter” adds on top of the item's recipe.">
      {list.data.results.length === 0 ? (
        <p className="text-muted">No modifier options yet.</p>
      ) : (
        <ul className="divide-y divide-line">
          {list.data.results.map((m) => (
            <li key={m.option} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
              <span>
                <span className="font-medium">{m.option_name}</span> <span className="text-xs text-muted">{m.group_name}</span>
                <span className="block text-xs text-muted">{m.lines.length ? m.lines.map((l) => `${l.ingredient_name} ${formatQty(l.quantity, l.uom)}`).join(" · ") : "uses nothing extra"}</span>
              </span>
              {canManage && (
                <button type="button" className="text-sm text-green hover:underline" onClick={() => setEditing(m)}>
                  Edit
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <Panel title={editing ? `Modifier: ${editing.option_name}` : "Modifier"} open={editing !== null} onClose={() => setEditing(null)}>
        {editing && (
          <ModifierForm
            key={editing.option}
            modifier={editing}
            lookups={lookups}
            onSaved={() => {
              list.reload();
              setEditing(null);
            }}
          />
        )}
      </Panel>
    </PageSection>
  );
}

function ModifierForm({ modifier, lookups, onSaved }: { modifier: ModifierRecipe; lookups: Lookups; onSaved: () => void }) {
  const save = useSave();
  const [lines, setLines] = useState(modifier.lines.map((l) => ({ ingredient: l.ingredient, quantity: String(Number(l.quantity)), uom: l.uom })));
  const byId = new Map(lookups.ingredients.map((i) => [i.public_id, i]));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (await save.run(() => setModifierRecipe(modifier.option, lines.filter((l) => l.ingredient && l.quantity)))) onSaved();
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="grid gap-3" aria-label="Modifier recipe">
      {lines.map((line, n) => {
        const ingredient = byId.get(line.ingredient);
        return (
          <div key={n} className="grid grid-cols-[2fr_1fr_1fr_auto] items-end gap-2">
            <SelectField
              label="Ingredient"
              value={line.ingredient}
              onChange={(e) => setLines(lines.map((l, i) => (i === n ? { ...l, ingredient: e.target.value, uom: byId.get(e.target.value)?.base_uom ?? "" } : l)))}
              options={[{ value: "", label: "Choose…" }, ...lookups.ingredients.map((i) => ({ value: i.public_id, label: i.name }))]}
            />
            <TextField
              label="Quantity"
              inputMode="decimal"
              value={line.quantity}
              errors={save.fieldErrors[`lines[${n}].quantity`]}
              onChange={(e) => setLines(lines.map((l, i) => (i === n ? { ...l, quantity: e.target.value } : l)))}
            />
            <SelectField
              label="Unit"
              value={line.uom}
              errors={save.fieldErrors[`lines[${n}].uom`]}
              onChange={(e) => setLines(lines.map((l, i) => (i === n ? { ...l, uom: e.target.value } : l)))}
              options={(ingredient ? unitChoices(ingredient, lookups.units) : [""]).map((u) => ({ value: u, label: u || "—" }))}
            />
            <button type="button" className="pb-3 text-sm text-red hover:underline" onClick={() => setLines(lines.filter((_, i) => i !== n))}>
              Remove
            </button>
          </div>
        );
      })}
      <button type="button" className="justify-self-start text-sm font-semibold text-green hover:underline" onClick={() => setLines([...lines, { ingredient: "", quantity: "", uom: "" }])}>
        Add an ingredient
      </button>
      {save.message && <Notice tone={save.tone}>{save.message}</Notice>}
      <Button type="submit" busy={save.busy} busyLabel="Saving…">
        Save
      </Button>
    </form>
  );
}
