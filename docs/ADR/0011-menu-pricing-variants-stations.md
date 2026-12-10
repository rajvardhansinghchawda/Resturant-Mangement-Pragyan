# ADR 0011: Menu pricing with variants, and kitchen stations per outlet

- Status: Accepted (changes build plan §8)
- Date: 2026-12-09
- Build plan: §8 (Data, Rules, API), §7.1 (KitchenStation), edge cases S7, M3, M5
- Code: `apps/tenant/menu/pricing.py`, `apps/tenant/menu/pos.py`, `apps/tenant/menu/services.py`

## Context

Build plan §8 makes three statements that clash once real items are entered:

1. **Price rule:** effective price = outlet price override ?? variant price ?? base price, then add the modifier deltas.
2. **Data:** `MenuItem` has a `station` field.
3. **API:** a separate `items/{id}/variants/` endpoint.

**The override problem.** Take "Veg Biryani" with variants Half ₹150 and Full ₹220, and an outlet override of ₹180. Read literally, rule 1 sells *both* Half and Full at ₹180 at that outlet. One override number can't stand for two prices, so it either hides the variant prices or has to be ignored.

**The station problem.** Kitchen stations belong to an outlet (§7.1: one default per outlet; S7 is about deleting a station). A `station` foreign key on `MenuItem`, which is shared by every outlet, can only point at one outlet's station. The Tandoor at Vijaynagar is a different row from the Tandoor at a second outlet.

**The variants endpoint.** An item is edited in one form: name, price, tax, variants and modifier groups together. A separate variants endpoint would need a second save and a second version check for one edit, and could leave the item half-saved.

## Decision

**Pricing** (`pricing.unit_price`):

```
item has active variants  →  price = chosen variant's price   (a variant must be chosen)
item has no variants      →  price = outlet override ?? base price
then                      →  + price_delta of each chosen modifier option, never below 0
```

- A price override on an item with variants is refused (`validation_error` on `price_override`). Adding variants to an item clears any override it had; each cleared override is audited as a `menu.price_changed` event (after = null).
- To charge a different variant price at one outlet, create a separate item for now. Per-outlet variant prices can come later as their own table (`OutletVariantPrice`) without changing this rule's shape.

**Stations:** the station is chosen **per outlet**, on `OutletMenuItem.station` (nullable).
- Empty means "this outlet's default station".
- The station must belong to that outlet (`validation_error`).
- When a station is deactivated, every item routed to it falls back to the default station (S7). The move is recorded in the audit event as `items_moved_to_default`.
- The default station can't be deactivated or lose its default flag.
- The POS menu (`pos-menu/?outlet=`) always sends a resolved station for each item, so Sprint 3 never has to work out the fallback.

**Variants and modifier groups** are written with the item: `POST/PATCH menu/items/` take `variants: [{public_id?, name, price, is_default}]` and `modifier_group_ids: [public_id…]`.
- The service syncs the list. Rows that are missing are archived (`is_active=false`), never deleted (M5).
- Exactly one active variant is the default (the first, if none is marked).
- There is no `items/{id}/variants/` endpoint.

**Snapshots:** `unit_price` is what Sprint 3 stores on the order line when an item is added. Later price changes never touch a line already in an order (M3).

## Consequences

- The price shown on the POS, the price in `pos-menu` and the price charged all come from one function. A test checks that variants win over overrides and that modifier limits are enforced.
- Item forms send one request per save, with one version check (409 `concurrent_update` if someone else saved first).
- Price changes are audited per price (`menu.price_changed`, with `price: "base" | "outlet override" | "variant <name>"`, before and after).
- A restaurant that wants Half/Full at different prices per outlet must wait for `OutletVariantPrice` or use separate items. Desi Rasoi has one outlet, so the pilot isn't affected.

## Options turned down

- **Override applies to every variant** (the plan read literally): it silently charges the wrong price for one of the two sizes.
- **Override as a delta added to the variant price:** workable, but a "price" field that is really a difference is easy to misread on the screen. It also isn't what the PRD describes.
- **`MenuItem.station` plus a per-outlet override:** two places to look and a fallback chain for every item. Per-outlet only is simpler and covers the single-outlet case just as well (empty = default).
