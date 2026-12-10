"use client";

import { useEffect, useState } from "react";
import { PrintKotButton } from "@/components/kitchen/KotSlip";
import { CancelOrderDialog } from "@/components/orders/CancelOrderDialog";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { useCan } from "@/components/session/SessionProvider";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { Panel } from "@/components/ui/Panel";
import { TextField } from "@/components/ui/TextField";
import { apiFetch } from "@/lib/api/client";
import { isApiError } from "@/lib/api/errors";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { useOnline } from "@/lib/data/useOnline";
import { newIdempotencyKey } from "@/lib/idempotency";
import { shortagesOf, type Shortage } from "@/lib/inventory/api";
import { addMoney, formatINR, lineAmount } from "@/lib/money";
import {
  createOrder,
  editItems,
  holdOrder,
  isOpen,
  orderPaths,
  placeOrder,
  resumeOrder,
  sendKot,
  STATUS_LABELS,
  statusTone,
  TYPE_LABELS,
  type Floor,
  type FloorTable,
  type Order,
  type OrderLine,
  type OrderSummary,
  type OrderType,
  type PosItem,
  type PosMenu,
  type StockOverride,
} from "@/lib/orders/api";
import {
  addToCart,
  cartCount,
  cartTotal,
  changeQuantity,
  emptyDraft,
  loadDraft,
  needsChoices,
  saveDraft,
  setNotes,
  toLineAdds,
  type Draft,
} from "@/lib/orders/cart";
import type { Outlet } from "@/lib/settings/api";
import { ItemOptions } from "./ItemOptions";
import { MenuGrid } from "./MenuGrid";
import { StockShortage } from "./StockShortage";
import { TablePicker } from "./TablePicker";

/**
 * The order-taking screen (build plan task 3.6). Pick a table (dine-in) or an order type,
 * tap items into the cart, send to the kitchen. The cart survives a reload; a send that
 * failed half-way is retried with the same Idempotency-Keys, so it can never produce a
 * second KOT or a second order.
 */
export function PosScreen() {
  const { outlets, list, outlet, choose } = useOutletChoice("pos.outlet");
  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;
  return <OutletPos key={outlet.public_id} outlet={outlet} picker={<OutletPicker list={list} outlet={outlet} choose={choose} />} />;
}

type Message = { tone: "success" | "error" | "warning"; text: string } | null;

function newer(a: Order | null | undefined, b: Order | null | undefined): Order | null {
  if (!a) return b ?? null;
  if (!b) return a;
  return b.version > a.version ? b : a;
}

function OutletPos({ outlet, picker }: { outlet: Outlet; picker: React.ReactNode }) {
  const outletId = outlet.public_id;
  const online = useOnline();
  const canSend = useCan("orders.send_kot");
  const menu = useApiData<PosMenu>(orderPaths.posMenu(outletId));
  const floor = useApiData<Floor>(orderPaths.floor(outletId));
  const held = useApiData<Page<OrderSummary>>(orderPaths.orders({ outlet: outletId, on_hold: "true", status: "open" }));
  const [draft, setDraft] = useState<Draft>(() => loadDraft(outletId));
  const loaded = useApiData<Order>(draft.order_id ? orderPaths.order(draft.order_id) : null);
  const [latest, setLatest] = useState<Order | null>(null);
  const [view, setView] = useState<"tables" | "menu">(() => (draft.order_type === "DINE_IN" && !draft.table ? "tables" : "menu"));
  const [picking, setPicking] = useState<PosItem | null>(null);
  const [cancelling, setCancelling] = useState<{ line: OrderLine | null } | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [sent, setSent] = useState<Order | null>(null);
  const [shortages, setShortages] = useState<Shortage[]>([]);

  useEffect(() => saveDraft(outletId, draft), [outletId, draft]);

  const fromServer = loaded.error?.status === 404 ? null : (loaded.data ?? null);
  const order = draft.order_id ? newer(fromServer, latest?.public_id === draft.order_id ? latest : null) : null;
  const locked = Boolean(order && order.status !== "DRAFT");
  const finished = order ? !isOpen(order.status) : false;

  if (menu.error && !menu.data) return <ApiErrorState error={menu.error} />;
  if (!menu.data) return <p className="text-muted">Loading the menu…</p>;
  const posMenu = menu.data;

  const update = (change: Partial<Draft>) => setDraft((d) => ({ ...d, ...change }));
  const reset = (orderType: OrderType = draft.order_type) => {
    setDraft(emptyDraft(orderType));
    setLatest(null);
    setFieldErrors({});
    setView(orderType === "DINE_IN" ? "tables" : "menu");
  };

  function pick(item: PosItem) {
    if (needsChoices(item)) setPicking(item);
    else update({ lines: addToCart(draft.lines, posMenu, item) });
  }

  async function openOrder(id: string) {
    setMessage(null);
    try {
      const existing = await apiFetch<Order>(orderPaths.order(id));
      setLatest(existing);
      setDraft({
        ...emptyDraft(existing.order_type),
        order_id: existing.public_id,
        table: existing.table ?? null,
        table_code: existing.table_code ?? "",
      });
      setView("menu");
    } catch (err) {
      if (isApiError(err)) setMessage({ tone: "error", text: err.message });
    }
  }

  /** Create the order on the server if it isn't there yet, then add the cart lines. */
  async function pushCart(keys: NonNullable<Draft["pending"]>, id: string): Promise<Order> {
    let current = order;
    if (!current) {
      current = await createOrder({
        public_id: id,
        outlet: outletId,
        order_type: draft.order_type,
        table: draft.order_type === "DINE_IN" ? draft.table : null,
        guests: draft.details.guests ? Number(draft.details.guests) : null,
        customer_name: draft.details.customer_name,
        customer_phone: draft.details.customer_phone,
        delivery_address: draft.details.delivery_address,
      });
    }
    if (draft.lines.length) {
      current = await editItems(id, { version: current.version, add: toLineAdds(draft.lines) }, keys.add);
      setDraft((d) => ({ ...d, lines: [] })); // on the server now; a retry won't add them twice
    }
    setLatest(current);
    return current;
  }

  async function run(action: (keys: NonNullable<Draft["pending"]>, id: string) => Promise<Order>, success: (o: Order) => string) {
    const keys = draft.pending ?? { add: newIdempotencyKey(), send: newIdempotencyKey() };
    const id = draft.order_id ?? crypto.randomUUID();
    setDraft((d) => ({ ...d, order_id: id, pending: keys }));
    setBusy(true);
    setMessage(null);
    setFieldErrors({});
    try {
      const result = await action(keys, id);
      setShortages([]);
      setMessage({ tone: "success", text: success(result) });
      floor.reload();
      held.reload();
      return result;
    } catch (err) {
      if (!isApiError(err)) throw err;
      setFieldErrors(err.fieldErrors);
      if (err.code === "concurrent_update") loaded.reload();
      // A wrong or missing PIN on "Send anyway" keeps the shortage on screen to try again.
      if (err.code !== "approval_required") setShortages(shortagesOf(err));
      if (err.code === "invalid_transition" && typeof err.details["existing_order"] === "string") {
        // O1: someone opened this table a moment ago. Offer theirs instead.
        setDraft((d) => ({ ...d, order_id: null, pending: null }));
        setMessage({ tone: "warning", text: `${err.message} Open it from the tables view.` });
        floor.reload();
        return undefined;
      }
      const hint = err.status === 0 ? " Nothing was lost: tap again to retry." : "";
      setMessage({ tone: err.code === "concurrent_update" ? "warning" : "error", text: err.message + hint });
      return undefined;
    } finally {
      setBusy(false);
    }
  }

  async function sendToKitchen(stock?: StockOverride) {
    const result = await run(
      async (keys, id) => {
        const current = await pushCart(keys, id);
        return current.status === "DRAFT" ? placeOrder(id, current.version, keys.send, stock) : sendKot(id, keys.send, stock);
      },
      (o) => {
        const kots = o.tickets.filter((t) => t.kind === "NEW").length;
        return `Order #${o.order_no} sent to the kitchen${kots ? ` (${kots} KOT${kots === 1 ? "" : "s"} in all)` : ""}.`;
      },
    );
    if (result) {
      setSent(result);
      reset(result.order_type);
    }
  }

  async function hold() {
    const result = await run(
      async (keys, id) => {
        const current = await pushCart(keys, id);
        return current.is_on_hold ? current : holdOrder(id);
      },
      (o) => (o.order_no ? `Order #${o.order_no} is on hold.` : "The order is on hold."),
    );
    if (result) reset(result.order_type);
  }

  const sentLines = (order?.items ?? []).filter((l) => l.status === "ACTIVE");
  const total = addMoney(order?.subtotal ?? "0", cartTotal(draft.lines));
  const needsTable = draft.order_type === "DINE_IN" && !draft.table;
  const heldOrders = (held.data?.results ?? []).filter((o) => o.public_id !== draft.order_id);

  // Tablets and up: the order sits beside the menu, so it stays in view while items are tapped.
  return (
    <div className="grid gap-4 tablet:grid-cols-[minmax(0,1fr)_minmax(270px,320px)] desktop:grid-cols-[minmax(0,1fr)_minmax(320px,380px)]">
      <section aria-label="Menu and tables" className="min-w-0">
        <Card className="mb-4">
          <div className="flex flex-wrap items-end gap-x-4 gap-y-3">
            <div className="min-w-0 basis-48 empty:hidden">{picker}</div>
            <div role="group" aria-label="Order type" className="flex flex-wrap gap-2">
              {(["DINE_IN", "TAKEAWAY", "DELIVERY"] as const).map((type) => (
                <button
                  key={type}
                  type="button"
                  aria-pressed={draft.order_type === type}
                  disabled={locked || Boolean(order)}
                  onClick={() => {
                    update({ order_type: type, table: type === "DINE_IN" ? draft.table : null, table_code: type === "DINE_IN" ? draft.table_code : "" });
                    setView(type === "DINE_IN" && !draft.table ? "tables" : "menu");
                  }}
                  className={[
                    "rounded-button px-3 py-2 font-semibold disabled:opacity-60",
                    draft.order_type === type ? "bg-green text-white" : "bg-white ring-1 ring-line",
                  ].join(" ")}
                >
                  {TYPE_LABELS[type]}
                </button>
              ))}
            </div>
            <p className="ml-auto flex items-center gap-2 pb-2 text-sm" aria-live="polite">
              <span aria-hidden="true" className={`size-2.5 shrink-0 rounded-full ${online ? "bg-green2" : "bg-red"}`} />
              {online ? "Online" : "Offline: orders can't be sent"}
            </p>
          </div>
          {draft.order_type === "DINE_IN" && (
            <div className="mt-3 flex flex-wrap gap-2">
              <Button block={false} variant={view === "tables" ? "primary" : "secondary"} onClick={() => setView("tables")}>
                Tables
              </Button>
              <Button block={false} variant={view === "menu" ? "primary" : "secondary"} onClick={() => setView("menu")} disabled={needsTable}>
                Menu
              </Button>
            </div>
          )}
        </Card>
        {heldOrders.length > 0 && (
          <Card className="mb-4">
            <h2 className="mb-2 font-semibold">On hold</h2>
            <ul className="flex flex-wrap gap-2">
              {heldOrders.map((o) => (
                <li key={o.public_id}>
                  <Button
                    block={false}
                    variant="secondary"
                    className="px-3 py-1.5 text-sm"
                    onClick={async () => {
                      try {
                        await resumeOrder(o.public_id);
                      } catch (err) {
                        if (!isApiError(err)) throw err;
                      }
                      held.reload();
                      await openOrder(o.public_id);
                    }}
                  >
                    {o.order_no ? `#${o.order_no}` : TYPE_LABELS[o.order_type]} {o.table_code ? `· ${o.table_code}` : ""}
                    {o.customer_name ? ` · ${o.customer_name}` : ""} · {formatINR(o.subtotal)}
                  </Button>
                </li>
              ))}
            </ul>
          </Card>
        )}
        <Card>
          {view === "tables" && draft.order_type === "DINE_IN" ? (
            floor.data ? (
              <TablePicker
                floor={floor.data}
                selected={draft.table}
                onFree={(table: FloorTable) => {
                  if (order) return; // an order already has its table; move it from Orders
                  update({ table: table.public_id, table_code: table.code });
                  setView("menu");
                }}
                onOccupied={(table: FloorTable) => table.order && void openOrder(table.order.public_id)}
              />
            ) : floor.error ? (
              <ApiErrorState error={floor.error} />
            ) : (
              <p className="text-muted">Loading tables…</p>
            )
          ) : (
            <MenuGrid menu={posMenu} onPick={pick} />
          )}
        </Card>
        {(cartCount(draft.lines) > 0 || sentLines.length > 0) && (
          <div className="sticky bottom-2 z-10 mt-3 flex items-center justify-between gap-3 rounded-card border border-line bg-white/95 px-4 py-2.5 shadow-card backdrop-blur tablet:hidden">
            <span className="min-w-0 truncate text-sm font-medium">
              {draft.table_code ? `${draft.table_code} · ` : ""}
              {cartCount(draft.lines) + sentLines.length} item{cartCount(draft.lines) + sentLines.length === 1 ? "" : "s"} in order
            </span>
            <Button
              block={false}
              variant="primary"
              className="px-3 py-2 text-sm"
              onClick={() => document.getElementById("pos-cart")?.scrollIntoView({ behavior: "smooth" })}
            >
              View order
            </Button>
          </div>
        )}
      </section>

      <aside id="pos-cart" aria-label="Current order" className="min-w-0 tablet:sticky tablet:top-24 tablet:max-h-[calc(100dvh-7rem)] tablet:self-start tablet:overflow-y-auto tablet:overscroll-contain tablet:rounded-card">
        <Card className="flex flex-col gap-3">
          <header className="flex items-start justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold">
                {order?.order_no ? `Order #${order.order_no}` : "New order"} · {TYPE_LABELS[draft.order_type]}
                {draft.table_code ? ` · ${draft.table_code}` : ""}
              </h2>
              {order && (
                <Badge tone={statusTone(order.status)}>
                  {STATUS_LABELS[order.status]}
                  {order.is_on_hold ? " · on hold" : ""}
                </Badge>
              )}
            </div>
            {(order || draft.lines.length > 0 || draft.table) && (
              <button type="button" className="text-sm text-muted underline" onClick={() => reset()}>
                {order ? "Close" : "Clear"}
              </button>
            )}
          </header>

          {finished && <Notice tone="warning">This order is {STATUS_LABELS[order!.status].toLowerCase()}. Start a new one.</Notice>}

          {draft.order_type !== "DINE_IN" && !locked && (
            <div className="grid gap-2">
              <TextField label="Customer name" value={draft.details.customer_name} errors={fieldErrors.customer_name} onChange={(e) => update({ details: { ...draft.details, customer_name: e.target.value } })} />
              {draft.order_type === "DELIVERY" && (
                <>
                  <TextField label="Phone" inputMode="tel" value={draft.details.customer_phone} errors={fieldErrors.customer_phone} onChange={(e) => update({ details: { ...draft.details, customer_phone: e.target.value } })} />
                  <TextField label="Address" value={draft.details.delivery_address} errors={fieldErrors.delivery_address} onChange={(e) => update({ details: { ...draft.details, delivery_address: e.target.value } })} />
                </>
              )}
            </div>
          )}
          {draft.order_type === "DINE_IN" && !order && (
            <TextField label="Guests" type="number" min={1} max={99} value={draft.details.guests} errors={fieldErrors.guests} onChange={(e) => update({ details: { ...draft.details, guests: e.target.value } })} />
          )}
          {fieldErrors.table && <Notice tone="error">{fieldErrors.table.join(" ")}</Notice>}

          {sentLines.length > 0 && (
            <div>
              <h3 className="mb-1 text-sm font-semibold text-muted">Sent to the kitchen</h3>
              <ul className="divide-y divide-line">
                {sentLines.map((line) => (
                  <li key={line.public_id} className="flex items-start justify-between gap-2 py-1.5">
                    <span>
                      {Number(line.quantity)} × {line.name}
                      {line.variant_name ? ` (${line.variant_name})` : ""}
                      {line.modifiers.length > 0 && <span className="block text-xs text-muted">+ {line.modifiers.map((m) => m.name).join(", ")}</span>}
                      {line.kot_no && <span className="block text-xs text-muted">KOT {line.kot_no}</span>}
                    </span>
                    <span className="flex flex-col items-end">
                      {formatINR(line.amount)}
                      {!finished && (
                        <button type="button" className="text-xs text-red underline" onClick={() => setCancelling({ line })}>
                          Cancel
                        </button>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div>
            {draft.lines.length > 0 && <h3 className="mb-1 text-sm font-semibold text-muted">{order ? "New items" : "Items"}</h3>}
            <ul className="divide-y divide-line">
              {draft.lines.map((line) => (
                <li key={line.key} className="py-2">
                  <div className="flex items-start justify-between gap-2">
                    <span>
                      <span className="font-medium">{line.name}</span>
                      {line.variant_name && <span className="text-muted"> ({line.variant_name})</span>}
                      {line.modifier_names.length > 0 && <span className="block text-xs text-muted">+ {line.modifier_names.join(", ")}</span>}
                    </span>
                    <span className="font-semibold">{formatINR(lineAmount(line.unit_price, line.quantity))}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-2">
                    <button type="button" aria-label={`One less ${line.name}`} className="size-9 rounded-button ring-1 ring-line" onClick={() => update({ lines: changeQuantity(draft.lines, line.key, -1) })}>
                      −
                    </button>
                    <span className="min-w-6 text-center" aria-label="Quantity">
                      {line.quantity}
                    </span>
                    <button type="button" aria-label={`One more ${line.name}`} className="size-9 rounded-button ring-1 ring-line" onClick={() => update({ lines: changeQuantity(draft.lines, line.key, 1) })}>
                      +
                    </button>
                    <input
                      aria-label={`Note for ${line.name}`}
                      placeholder="Note"
                      maxLength={200}
                      value={line.notes}
                      onChange={(e) => update({ lines: setNotes(draft.lines, line.key, e.target.value) })}
                      className="min-w-[120px] flex-1 rounded-input border border-field px-2 py-1.5 text-sm"
                    />
                  </div>
                </li>
              ))}
            </ul>
            {draft.lines.length === 0 && sentLines.length === 0 && (
              <p className="py-6 text-center text-muted">{needsTable ? "Choose a table to start." : "Tap items to add them."}</p>
            )}
          </div>

          <div className="flex items-center justify-between border-t border-line pt-3 text-base font-semibold">
            <span>Total before tax{draft.lines.length ? ` · ${cartCount(draft.lines)} new` : ""}</span>
            <span>{formatINR(total)}</span>
          </div>
          <p className="-mt-2 text-xs text-muted">Tax and discounts are added on the bill.</p>

          {message && <Notice tone={message.tone}>{message.text}</Notice>}
          {fieldErrors.items && <Notice tone="error">{fieldErrors.items.join(" ")}</Notice>}
          {shortages.length > 0 && canSend && <StockShortage shortages={shortages} outlet={outletId} busy={busy} onSend={(stock) => void sendToKitchen(stock)} />}

          {canSend && (
            <Button busy={busy} busyLabel="Sending…" disabled={finished || needsTable || !online || (draft.lines.length === 0 && order?.status !== "DRAFT")} onClick={() => void sendToKitchen()}>
              {order && order.status !== "DRAFT" ? "Send new items (KOT)" : "Send to kitchen"}
            </Button>
          )}
          <div className="grid grid-cols-1 gap-2 min-[380px]:grid-cols-2">
            <Button variant="secondary" disabled={busy || finished || needsTable || (!order && draft.lines.length === 0) || Boolean(order?.is_on_hold)} onClick={() => void hold()}>
              Hold
            </Button>
            <Button variant="danger" disabled={busy || !order || finished} onClick={() => setCancelling({ line: null })}>
              Cancel order
            </Button>
          </div>
        </Card>

        {sent && sent.tickets.length > 0 && (
          <Card className="mt-4">
            <h2 className="mb-2 font-semibold">Order #{sent.order_no}: print KOTs</h2>
            <ul className="grid gap-2">
              {sent.tickets.map((t) => (
                <li key={t.public_id} className="flex items-center justify-between gap-2">
                  <span>
                    KOT {t.kot_no} · {t.station_name}
                    {t.kind === "CANCEL" ? " · cancel" : ""}
                  </span>
                  <PrintKotButton ticketId={t.public_id} onError={(text) => setMessage({ tone: "error", text })} />
                </li>
              ))}
            </ul>
          </Card>
        )}
      </aside>

      <Panel title={picking ? picking.name : "Item"} open={picking !== null} onClose={() => setPicking(null)}>
        {picking && (
          <ItemOptions
            key={picking.id}
            menu={posMenu}
            item={picking}
            onAdd={(choice, notes) => {
              update({ lines: addToCart(draft.lines, posMenu, picking, choice, notes) });
              setPicking(null);
            }}
          />
        )}
      </Panel>
      {order && (
        <CancelOrderDialog
          order={order}
          line={cancelling?.line ?? null}
          open={cancelling !== null}
          onClose={() => setCancelling(null)}
          onDone={(result) => {
            setCancelling(null);
            setLatest(result);
            floor.reload();
            if (!isOpen(result.status)) {
              setMessage({ tone: "success", text: `Order ${result.order_no ? `#${result.order_no} ` : ""}${STATUS_LABELS[result.status].toLowerCase()}.` });
              reset(result.order_type);
            }
          }}
        />
      )}
    </div>
  );
}
