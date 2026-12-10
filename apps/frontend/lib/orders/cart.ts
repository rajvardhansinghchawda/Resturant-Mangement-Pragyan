/**
 * The POS cart: lines picked on this device and not yet sent to the server.
 *
 * Prices here are a preview made with the same rules as the server (base or variant
 * price, plus modifier deltas, never below zero), in integer paise. The server's
 * order total is the one that counts.
 *
 * The cart and the order it belongs to are kept in localStorage per outlet, so a reload
 * or a crashed tab doesn't lose what the waiter typed (build plan §6.8).
 */
import { addMoney, lineAmount, parseMoney, toMoneyString } from "@/lib/money";
import type { OrderType, PosItem, PosMenu } from "./api";

export type CartLine = {
  key: string;
  menu_item: string;
  name: string;
  variant: string | null;
  variant_name: string;
  modifiers: string[];
  modifier_names: string[];
  unit_price: string;
  quantity: string;
  notes: string;
};

export type Details = { guests: string; customer_name: string; customer_phone: string; delivery_address: string };

export type Draft = {
  /** The order on the server, once created. Its id is made here, before the first call. */
  order_id: string | null;
  order_type: OrderType;
  table: string | null;
  table_code: string;
  details: Details;
  lines: CartLine[];
  /**
   * Idempotency keys of a "send to kitchen" in progress: made on the first tap, reused
   * by every retry (even after a reload), dropped when it succeeds.
   */
  pending: { add: string; send: string } | null;
};

export const emptyDetails = (): Details => ({ guests: "", customer_name: "", customer_phone: "", delivery_address: "" });

export const emptyDraft = (orderType: OrderType = "DINE_IN"): Draft => ({
  order_id: null,
  order_type: orderType,
  table: null,
  table_code: "",
  details: emptyDetails(),
  lines: [],
  pending: null,
});

type Choice = { variant: string | null; modifiers: string[] };

/** Unit price for an item with a variant and options, as the server prices it. */
export function unitPrice(menu: PosMenu, item: PosItem, choice: Choice): string {
  const variant = item.variants.find((v) => v.id === choice.variant);
  let paise = parseMoney(variant ? variant.price : item.price);
  for (const group of menu.modifier_groups) {
    for (const option of group.options) {
      if (choice.modifiers.includes(option.id)) paise += parseMoney(option.price_delta);
    }
  }
  return toMoneyString(paise < 0n ? 0n : paise);
}

/** Options chosen, checked against each group's min/max. Returns a problem or null. */
export function checkChoice(menu: PosMenu, item: PosItem, choice: Choice): string | null {
  if (item.variants.length > 0 && !choice.variant) return `Choose a size for ${item.name}.`;
  for (const groupId of item.modifier_groups) {
    const group = menu.modifier_groups.find((g) => g.id === groupId);
    if (!group) continue;
    const count = group.options.filter((o) => choice.modifiers.includes(o.id)).length;
    if (count < group.min_select) return `${group.name}: choose at least ${group.min_select}.`;
    if (count > group.max_select) return `${group.name}: choose at most ${group.max_select}.`;
  }
  return null;
}

/** An item needs the options dialog when it has variants or modifier groups. */
export const needsChoices = (item: PosItem) => item.variants.length > 0 || item.modifier_groups.length > 0;

function sameChoice(line: CartLine, item: PosItem, choice: Choice, notes: string): boolean {
  return (
    line.menu_item === item.id &&
    line.variant === choice.variant &&
    line.notes === notes &&
    line.modifiers.length === choice.modifiers.length &&
    line.modifiers.every((m) => choice.modifiers.includes(m))
  );
}

/** Add one of an item; the same item with the same choices adds to its line. */
export function addToCart(
  lines: CartLine[],
  menu: PosMenu,
  item: PosItem,
  choice: Choice = { variant: null, modifiers: [] },
  notes = "",
  makeKey: () => string = () => crypto.randomUUID(),
): CartLine[] {
  const existing = lines.find((l) => sameChoice(l, item, choice, notes));
  if (existing) return changeQuantity(lines, existing.key, 1);
  const variant = item.variants.find((v) => v.id === choice.variant);
  const names = menu.modifier_groups.flatMap((g) => g.options.filter((o) => choice.modifiers.includes(o.id)).map((o) => o.name));
  return [
    ...lines,
    {
      key: makeKey(),
      menu_item: item.id,
      name: item.name,
      variant: choice.variant,
      variant_name: variant?.name ?? "",
      modifiers: [...choice.modifiers],
      modifier_names: names,
      unit_price: unitPrice(menu, item, choice),
      quantity: "1",
      notes,
    },
  ];
}

/** Change a line's quantity by `delta`; at zero the line goes. Whole units only here. */
export function changeQuantity(lines: CartLine[], key: string, delta: number): CartLine[] {
  return lines.flatMap((line) => {
    if (line.key !== key) return [line];
    const next = Math.min(999, Math.round(Number(line.quantity)) + delta);
    return next <= 0 ? [] : [{ ...line, quantity: String(next) }];
  });
}

export const setNotes = (lines: CartLine[], key: string, notes: string): CartLine[] =>
  lines.map((line) => (line.key === key ? { ...line, notes: notes.slice(0, 200) } : line));

export const cartTotal = (lines: CartLine[]): string =>
  addMoney("0", ...lines.map((l) => lineAmount(l.unit_price, l.quantity)));

export const cartCount = (lines: CartLine[]): number =>
  lines.reduce((n, l) => n + Number(l.quantity), 0);

/** The body of POST /orders/{id}/items/ for the cart. */
export const toLineAdds = (lines: CartLine[]) =>
  lines.map((l) => ({
    menu_item: l.menu_item,
    variant: l.variant,
    modifiers: l.modifiers,
    quantity: l.quantity,
    notes: l.notes,
  }));

const storageKey = (outlet: string) => `pos.draft.${outlet}`;

export function loadDraft(outlet: string, storage: Pick<Storage, "getItem"> | undefined = globalThis.localStorage): Draft {
  try {
    const raw = storage?.getItem(storageKey(outlet));
    if (!raw) return emptyDraft();
    const parsed = JSON.parse(raw) as Partial<Draft>;
    if (!Array.isArray(parsed.lines)) return emptyDraft();
    return { ...emptyDraft(), ...parsed, lines: parsed.lines };
  } catch {
    return emptyDraft();
  }
}

export function saveDraft(
  outlet: string,
  draft: Draft,
  storage: Pick<Storage, "setItem" | "removeItem"> | undefined = globalThis.localStorage,
): void {
  try {
    if (!draft.order_id && draft.lines.length === 0 && !draft.table) storage?.removeItem(storageKey(outlet));
    else storage?.setItem(storageKey(outlet), JSON.stringify(draft));
  } catch {
    // Private mode or a full disk: the cart still works, it just won't survive a reload.
  }
}
