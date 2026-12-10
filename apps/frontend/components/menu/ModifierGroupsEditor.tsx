"use client";

import { useState, type FormEvent } from "react";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { Panel } from "@/components/ui/Panel";
import { TextField } from "@/components/ui/TextField";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { useSave } from "@/lib/data/useSave";
import { createGroup, menuPaths, updateGroup, type GroupInput, type ModifierGroup } from "@/lib/menu/api";
import { formatINR } from "@/lib/money";

/** PRD MENU-04: choices made with an item ("Spice level", "Extras"), with their prices. */
export function ModifierGroupsEditor() {
  const list = useApiData<Page<ModifierGroup>>(menuPaths.groups);
  const [editing, setEditing] = useState<ModifierGroup | "new" | null>(null);
  if (list.error && !list.data) return <ApiErrorState error={list.error} />;
  if (!list.data) return <p className="text-muted">Loading…</p>;

  return (
    <PageSection
      title="Modifier groups"
      description="Link groups to items in the item editor. 'Choose 0 to 1' means optional, at most one."
      actions={
        <Button block={false} onClick={() => setEditing("new")}>
          Add group
        </Button>
      }
    >
      <ul className="divide-y divide-line">
        {list.data.results.map((g) => (
          <li key={g.public_id} className="flex flex-wrap items-center justify-between gap-3 py-3">
            <div>
              <p className="font-medium">
                {g.name} <span className="text-xs text-muted">· choose {g.min_select} to {g.max_select}</span>{" "}
                {!g.is_active && <Badge>Inactive</Badge>}
              </p>
              <p className="text-xs text-muted">
                {g.options.map((o) => (Number(o.price_delta) ? `${o.name} (${Number(o.price_delta) > 0 ? "+" : ""}${formatINR(o.price_delta)})` : o.name)).join(", ")}
              </p>
            </div>
            <button type="button" className="font-medium text-green hover:underline" onClick={() => setEditing(g)}>
              Edit<span className="sr-only"> {g.name}</span>
            </button>
          </li>
        ))}
        {list.data.results.length === 0 && <li className="py-3 text-muted">No modifier groups yet.</li>}
      </ul>
      <Panel title={editing === "new" ? "New modifier group" : editing ? `Edit ${editing.name}` : ""} open={editing !== null} onClose={() => setEditing(null)}>
        {editing !== null && (
          <GroupForm
            key={editing === "new" ? "new" : `${editing.public_id}:${editing.version}`}
            group={editing === "new" ? null : editing}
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

function GroupForm({ group, onSaved }: { group: ModifierGroup | null; onSaved: () => void }) {
  const save = useSave();
  const [v, setV] = useState<GroupInput & { is_active: boolean }>({
    name: group?.name ?? "",
    min_select: group?.min_select ?? 0,
    max_select: group?.max_select ?? 1,
    is_active: group?.is_active ?? true,
    options: group?.options.map((o) => ({ public_id: o.public_id, name: o.name, price_delta: o.price_delta })) ?? [{ name: "", price_delta: "0" }],
  });
  const option = (i: number, patch: Partial<GroupInput["options"][number]>) =>
    setV((s) => ({ ...s, options: s.options.map((o, j) => (j === i ? { ...o, ...patch } : o)) }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    const body = { ...v, options: v.options.filter((o) => o.name.trim()) };
    const done = group
      ? await save.run(() => updateGroup(group.public_id, { ...body, version: group.version }))
      : await save.run(() => createGroup(body));
    if (done) onSaved();
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-4">
      <TextField label="Name" value={v.name} onChange={(e) => setV((s) => ({ ...s, name: e.target.value }))} errors={save.fieldErrors.name} placeholder="Spice level" />
      <div className="grid grid-cols-1 gap-4 min-[420px]:grid-cols-2">
        <TextField label="Choose at least" type="number" min={0} value={v.min_select} onChange={(e) => setV((s) => ({ ...s, min_select: Number(e.target.value) }))} errors={save.fieldErrors.min_select} hint="0 = optional" />
        <TextField label="Choose at most" type="number" min={1} value={v.max_select} onChange={(e) => setV((s) => ({ ...s, max_select: Number(e.target.value) }))} errors={save.fieldErrors.max_select} />
      </div>
      <fieldset className="rounded-card border border-line p-4">
        <legend className="px-1 font-medium">Options</legend>
        {v.options.map((o, i) => (
          <div key={o.public_id ?? `new-${i}`} className="mb-2 flex flex-wrap items-end gap-2">
            <div className="min-w-[150px] flex-1">
              <TextField label="Option" value={o.name} onChange={(e) => option(i, { name: e.target.value })} />
            </div>
            <div className="w-28 min-w-[100px]">
              <TextField label="Price change ₹" inputMode="decimal" value={o.price_delta} onChange={(e) => option(i, { price_delta: e.target.value })} />
            </div>
            <button type="button" className="pb-3 text-xs text-red hover:underline" onClick={() => setV((s) => ({ ...s, options: s.options.filter((_, j) => j !== i) }))}>
              Remove
            </button>
          </div>
        ))}
        {save.fieldErrors.options && <p className="text-xs text-red">{save.fieldErrors.options.join(" ")}</p>}
        <button type="button" className="text-sm font-medium text-green hover:underline" onClick={() => setV((s) => ({ ...s, options: [...s.options, { name: "", price_delta: "0" }] }))}>
          Add an option
        </button>
      </fieldset>
      {group && (
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={v.is_active} onChange={(e) => setV((s) => ({ ...s, is_active: e.target.checked }))} className="accent-green" />
          Active
        </label>
      )}
      {save.message && <Notice tone={save.tone}>{save.message}</Notice>}
      <Button type="submit" busy={save.busy} busyLabel="Saving…">
        {group ? "Save group" : "Add group"}
      </Button>
    </form>
  );
}
