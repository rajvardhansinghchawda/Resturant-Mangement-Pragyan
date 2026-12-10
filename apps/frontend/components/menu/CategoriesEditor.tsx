"use client";

import { useState, type FormEvent } from "react";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { TextField } from "@/components/ui/TextField";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { useSave } from "@/lib/data/useSave";
import { createCategory, menuPaths, updateCategory, type Category } from "@/lib/menu/api";

/**
 * PRD MENU-01: categories in the order the POS shows them. Switching a category off hides
 * all its items from the POS (M10); the server says how many.
 */
export function CategoriesEditor() {
  const list = useApiData<Page<Category>>(menuPaths.categories);
  const save = useSave();
  const [name, setName] = useState("");
  const [warning, setWarning] = useState<string | null>(null);
  if (list.error && !list.data) return <ApiErrorState error={list.error} />;
  if (!list.data) return <p className="text-muted">Loading…</p>;
  const rows = list.data.results;

  async function add(event: FormEvent) {
    event.preventDefault();
    if (await save.run(() => createCategory(name, rows.length), { success: `Added ${name}.` })) {
      setName("");
      list.reload();
    }
  }

  // Swap two neighbours: each takes the other's position in the list.
  async function move(i: number, j: number) {
    const a = rows[i];
    const b = rows[j];
    if (!a || !b) return;
    const done = await save.run(async () => {
      await updateCategory(a.public_id, { sort_order: j, version: a.version });
      return updateCategory(b.public_id, { sort_order: i, version: b.version });
    }, { onConflict: list.reload });
    if (done) list.reload();
  }

  async function change(c: Category, patch: { sort_order?: number; is_active?: boolean }) {
    setWarning(null);
    const result = await save.run(() => updateCategory(c.public_id, { ...patch, version: c.version }), { onConflict: list.reload });
    if (result) {
      setWarning(result.warnings[0] ?? null);
      list.reload();
    }
  }

  return (
    <PageSection title="Categories" description="The POS shows categories top to bottom in this order.">
      {warning && (
        <div className="mb-3">
          <Notice tone="warning">{warning}</Notice>
        </div>
      )}
      {save.message && (
        <div className="mb-3">
          <Notice tone={save.tone}>{save.message}</Notice>
        </div>
      )}
      <ol className="divide-y divide-line">
        {rows.map((c, i) => (
          <li key={c.public_id} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
            <span>
              <span className="font-medium">{c.name}</span>{" "}
              <span className="text-xs text-muted">· {c.item_count} active items</span> {!c.is_active && <Badge>Hidden</Badge>}
            </span>
            <span className="flex items-center gap-3 text-sm">
              <button type="button" disabled={i === 0} className="text-muted hover:text-ink disabled:opacity-30" onClick={() => move(i, i - 1)} aria-label={`Move ${c.name} up`}>
                ↑
              </button>
              <button type="button" disabled={i === rows.length - 1} className="text-muted hover:text-ink disabled:opacity-30" onClick={() => move(i, i + 1)} aria-label={`Move ${c.name} down`}>
                ↓
              </button>
              <button type="button" className={c.is_active ? "text-red hover:underline" : "text-green hover:underline"} onClick={() => change(c, { is_active: !c.is_active })}>
                {c.is_active ? "Hide" : "Show"}
              </button>
            </span>
          </li>
        ))}
      </ol>
      <form onSubmit={add} className="mt-4 flex flex-wrap items-end gap-3 border-t border-line pt-4">
        <div className="w-full max-w-xs min-w-0 flex-1">
          <TextField label="New category" value={name} onChange={(e) => setName(e.target.value)} errors={save.fieldErrors.name} placeholder="Chaat" />
        </div>
        <Button type="submit" block={false} variant="secondary" busy={save.busy} disabled={!name.trim()}>
          Add category
        </Button>
      </form>
    </PageSection>
  );
}
