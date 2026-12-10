"use client";

import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Notice";
import { TextField } from "@/components/ui/TextField";
import { formatINR } from "@/lib/money";
import type { PosItem, PosMenu } from "@/lib/orders/api";
import { checkChoice, unitPrice } from "@/lib/orders/cart";

/**
 * Size and add-ons for one item (variants are one-of; modifier groups follow their
 * min/max), plus a kitchen note. Mounted fresh for each item.
 */
export function ItemOptions({
  menu,
  item,
  onAdd,
}: {
  menu: PosMenu;
  item: PosItem;
  onAdd: (choice: { variant: string | null; modifiers: string[] }, notes: string) => void;
}) {
  const [variant, setVariant] = useState<string | null>(
    item.variants.find((v) => v.is_default)?.id ?? item.variants[0]?.id ?? null,
  );
  const [modifiers, setModifiers] = useState<string[]>([]);
  const [notes, setNotes] = useState("");
  const [tried, setTried] = useState(false);
  const choice = { variant, modifiers };
  const problem = checkChoice(menu, item, choice);
  const groups = item.modifier_groups.map((id) => menu.modifier_groups.find((g) => g.id === id)).filter((g) => g !== undefined);

  function toggle(groupId: string, optionId: string, single: boolean) {
    const group = menu.modifier_groups.find((g) => g.id === groupId);
    const inGroup = new Set(group?.options.map((o) => o.id));
    setModifiers((current) => {
      if (current.includes(optionId)) return current.filter((m) => m !== optionId);
      return single ? [...current.filter((m) => !inGroup.has(m)), optionId] : [...current, optionId];
    });
  }

  return (
    <form
      className="grid gap-5"
      onSubmit={(e) => {
        e.preventDefault();
        setTried(true);
        if (!problem) onAdd(choice, notes.trim());
      }}
    >
      {item.variants.length > 0 && (
        <fieldset>
          <legend className="mb-2 font-semibold">Size</legend>
          <div className="grid gap-2">
            {item.variants.map((v) => (
              <label key={v.id} className="flex items-center justify-between rounded-input border border-line px-3 py-2">
                <span className="flex items-center gap-2">
                  <input type="radio" name="variant" checked={variant === v.id} onChange={() => setVariant(v.id)} />
                  {v.name}
                </span>
                <span>{formatINR(v.price)}</span>
              </label>
            ))}
          </div>
        </fieldset>
      )}
      {groups.map((group) => {
        const single = group.max_select === 1;
        return (
          <fieldset key={group.id}>
            <legend className="mb-2 font-semibold">
              {group.name}
              <span className="ml-2 text-sm font-normal text-muted">
                {group.min_select > 0 ? `choose ${group.min_select === group.max_select ? group.min_select : `${group.min_select}-${group.max_select}`}` : `optional, up to ${group.max_select}`}
              </span>
            </legend>
            <div className="grid gap-2">
              {group.options.map((o) => (
                <label key={o.id} className="flex items-center justify-between rounded-input border border-line px-3 py-2">
                  <span className="flex items-center gap-2">
                    <input
                      type={single ? "radio" : "checkbox"}
                      name={`group-${group.id}`}
                      checked={modifiers.includes(o.id)}
                      onChange={() => toggle(group.id, o.id, single)}
                      onClick={(e) => {
                        // a second tap on a chosen radio clears it when the group is optional
                        if (single && group.min_select === 0 && modifiers.includes(o.id)) {
                          e.preventDefault();
                          toggle(group.id, o.id, single);
                        }
                      }}
                    />
                    {o.name}
                  </span>
                  {o.price_delta !== "0.00" && <span>{o.price_delta.startsWith("-") ? "" : "+"}{formatINR(o.price_delta)}</span>}
                </label>
              ))}
            </div>
          </fieldset>
        );
      })}
      <TextField label="Note for the kitchen" value={notes} maxLength={200} placeholder="Less oil, no onion…" onChange={(e) => setNotes(e.target.value)} />
      {tried && problem && <Notice tone="error">{problem}</Notice>}
      <Button type="submit">Add · {formatINR(unitPrice(menu, item, choice))}</Button>
    </form>
  );
}
