"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { BillDialog } from "@/components/billing/BillDialog";
import { PrintBillButton } from "@/components/billing/BillSlip";
import { PaymentDialog } from "@/components/billing/PaymentForm";
import { PrintKotButton } from "@/components/kitchen/KotSlip";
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
import { isApiError } from "@/lib/api/errors";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { usePolling } from "@/lib/data/usePolling";
import { formatTime } from "@/lib/format/date";
import { INVOICE_STATUS_LABELS } from "@/lib/billing/api";
import { formatINR } from "@/lib/money";
import {
  cancelKind,
  holdOrder,
  isOpen,
  moveTable,
  orderPaths,
  resumeOrder,
  STATUS_LABELS,
  statusTone,
  transitionOrder,
  TYPE_LABELS,
  type Floor,
  type Order,
  type OrderLine,
  type OrderSummary,
} from "@/lib/orders/api";
import { emptyDraft, saveDraft } from "@/lib/orders/cart";
import type { OutletSettings } from "@/lib/settings/api";
import { CancelOrderDialog } from "./CancelOrderDialog";
import { OutletPicker, useOutletChoice } from "./useOutletChoice";

const TABS = [
  { id: "open", label: "Open", params: { status: "open", on_hold: "false" } },
  { id: "ready", label: "Ready", params: { status: "READY" } },
  { id: "hold", label: "On hold", params: { status: "open", on_hold: "true" } },
  { id: "done", label: "Finished", params: { status: "CLOSED,CANCELLED,VOIDED" } },
] as const;

/**
 * Orders queue (build plan task 3.6): what is open, ready to serve, parked, or finished,
 * refreshed every 10 seconds. Tap an order to serve it, bill it (Sprint 4.2), move its
 * table, cancel or void it, reprint its KOTs or its bill, or open it in the POS to add
 * items.
 */
export function OrdersQueue() {
  const { outlets, list, outlet, choose } = useOutletChoice("orders.outlet");
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("open");
  const [search, setSearch] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);
  const current = TABS.find((t) => t.id === tab)!;
  const params: Record<string, string> = outlet ? { outlet: outlet.public_id, ...current.params } : {};
  if (search.trim()) params.search = search.trim();
  const orders = usePolling<Page<OrderSummary>>(outlet ? orderPaths.orders(params) : null, 10_000);

  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;
  if (orders.error && !orders.data && !orders.offline) return <ApiErrorState error={orders.error} />;

  const rows = orders.data?.results ?? [];
  return (
    <>
      <Card className="mb-4">
        <div className="grid items-end gap-3 min-[520px]:grid-cols-2 desktop:grid-cols-[220px_220px_1fr]">
          <OutletPicker list={list} outlet={outlet} choose={choose} />
          <TextField label="Order number" type="search" inputMode="numeric" value={search} placeholder="#" onChange={(e) => setSearch(e.target.value)} />
          <div role="tablist" aria-label="Order lists" className="flex flex-wrap gap-2 pb-1 min-[520px]:col-span-2 desktop:col-span-1">
            {TABS.map((t) => (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={tab === t.id}
                onClick={() => setTab(t.id)}
                className={["rounded-full px-3 py-1.5 text-sm font-medium", tab === t.id ? "bg-green text-white" : "bg-white ring-1 ring-line"].join(" ")}
              >
                {t.label}
              </button>
            ))}
          </div>
        </div>
      </Card>
      {orders.offline && (
        <div className="mb-4">
          <Notice tone="warning">Connection lost; this list may be out of date. Retrying…</Notice>
        </div>
      )}
      <Card className="p-0">
        {!orders.data ? (
          <p className="p-5 text-muted">Loading orders…</p>
        ) : rows.length === 0 ? (
          <EmptyState title="Nothing here" description={tab === "ready" ? "Orders show up here when the kitchen marks them ready." : "Orders taken in the POS show up here."} />
        ) : (
          <ul className="divide-y divide-line">
            {rows.map((o) => (
              <li key={o.public_id}>
                <button type="button" onClick={() => setOpenId(o.public_id)} className="grid w-full grid-cols-[auto_1fr_auto] items-center gap-3 px-4 py-3 text-left hover:bg-paper tablet:grid-cols-[80px_1fr_auto] tablet:px-5">
                  <span className="text-base font-bold tablet:text-lg">{o.order_no ? `#${o.order_no}` : "draft"}</span>
                  <span className="min-w-0">
                    <span className="block font-medium">
                      {o.table_code ? `Table ${o.table_code}` : TYPE_LABELS[o.order_type]}
                      {o.customer_name ? ` · ${o.customer_name}` : ""}
                    </span>
                    <span className="block text-xs text-muted">
                      {o.item_count} item{o.item_count === 1 ? "" : "s"} · {formatTime(o.placed_at ?? o.created_at)} · {o.created_by_name}
                    </span>
                  </span>
                  <span className="flex flex-col items-end gap-1">
                    <Badge tone={statusTone(o.status)}>
                      {STATUS_LABELS[o.status]}
                      {o.is_on_hold ? " · hold" : ""}
                    </Badge>
                    {o.invoice && <Badge tone="neutral">Bill {INVOICE_STATUS_LABELS[o.invoice.status].toLowerCase()}</Badge>}
                    <span className="font-semibold">{formatINR(o.invoice?.grand_total ?? o.subtotal)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Panel title="Order" open={openId !== null} onClose={() => setOpenId(null)}>
        {openId && <OrderDetail key={openId} id={openId} outlet={outlet.public_id} onChanged={orders.refresh} />}
      </Panel>
    </>
  );
}

function OrderDetail({ id, outlet, onChanged }: { id: string; outlet: string; onChanged: () => void }) {
  const router = useRouter();
  const loaded = useApiData<Order>(orderPaths.order(id));
  const settings = useApiData<OutletSettings>(`/outlets/${outlet}/settings/`);
  const floor = useApiData<Floor>(orderPaths.floor(outlet));
  const canServe = useCan("orders.mark_served");
  const canEditOrders = useCan("orders.create");
  const canSettle = useCan("billing.settle");
  const [billing, setBilling] = useState(false);
  const [paying, setPaying] = useState(false);
  const [order, setOrder] = useState<Order | null>(null);
  const [cancelling, setCancelling] = useState<{ line: OrderLine | null } | null>(null);
  const [moveTo, setMoveTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  const shown = order && loaded.data && order.version >= loaded.data.version ? order : (loaded.data ?? order);
  if (loaded.error && !loaded.data) return <ApiErrorState error={loaded.error} />;
  if (!shown) return <p className="text-muted">Loading…</p>;
  const o = shown;
  const noDisplay = settings.data ? !settings.data.kitchen_display_enabled : false;
  const freeTables = (floor.data?.areas ?? []).flatMap((a) => a.tables).filter((t) => t.state === "FREE");

  async function act(fn: () => Promise<Order>, success: string) {
    setBusy(true);
    setMessage(null);
    try {
      const result = await fn();
      setOrder(result);
      setMessage({ tone: "success", text: success });
      onChanged();
      floor.reload();
    } catch (err) {
      if (!isApiError(err)) throw err;
      setMessage({ tone: "error", text: err.message });
      loaded.reload();
    } finally {
      setBusy(false);
    }
  }

  // O11: a billed order's items are fixed until the bill is voided.
  const canEdit = canEditOrders && !o.invoice;
  const live = o.items.filter((l) => l.status === "ACTIVE");
  const gone = o.items.filter((l) => l.status === "CANCELLED");
  const kind = cancelKind(o.status);

  return (
    <div className="grid gap-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-xl font-bold">{o.order_no ? `Order #${o.order_no}` : "Draft order"}</p>
          <p className="text-muted">
            {o.table_code ? `Table ${o.table_code}` : TYPE_LABELS[o.order_type]}
            {o.guests ? ` · ${o.guests} guests` : ""}
            {o.customer_name ? ` · ${o.customer_name}` : ""}
            {o.customer_phone ? ` · ${o.customer_phone}` : ""}
          </p>
          {o.delivery_address && <p className="text-sm">{o.delivery_address}</p>}
        </div>
        <Badge tone={statusTone(o.status)}>{STATUS_LABELS[o.status]}</Badge>
      </div>
      {o.notes && <p className="rounded-input bg-paper px-3 py-2">Note: {o.notes}</p>}
      {o.cancel_reason && <Notice tone="warning">Reason: {o.cancel_reason}</Notice>}

      <ul className="divide-y divide-line">
        {live.map((line) => (
          <li key={line.public_id} className="flex items-start justify-between gap-2 py-2">
            <span>
              {Number(line.quantity)} × {line.name}
              {line.variant_name ? ` (${line.variant_name})` : ""}
              {line.modifiers.length > 0 && <span className="block text-xs text-muted">+ {line.modifiers.map((m) => m.name).join(", ")}</span>}
              {line.notes && <span className="block text-xs text-orange">» {line.notes}</span>}
              <span className="block text-xs text-muted">{line.kot_no ? `KOT ${line.kot_no} · ${line.station_name}` : "not sent yet"}</span>
            </span>
            <span className="flex flex-col items-end">
              {formatINR(line.amount)}
              {isOpen(o.status) && canEdit && (
                <button type="button" className="text-xs text-red underline" onClick={() => setCancelling({ line })}>
                  Cancel
                </button>
              )}
            </span>
          </li>
        ))}
        {gone.map((line) => (
          <li key={line.public_id} className="flex justify-between gap-2 py-2 text-muted line-through">
            <span>
              {Number(line.quantity)} × {line.name}
            </span>
            <span>{formatINR(line.amount)}</span>
          </li>
        ))}
      </ul>
      <p className="flex justify-between border-t border-line pt-2 text-base font-semibold">
        <span>Total before tax</span>
        <span>{formatINR(o.subtotal)}</span>
      </p>

      {o.invoice && (
        <section className="grid gap-2 rounded-card border border-line p-4">
          <p className="flex justify-between gap-2 font-semibold">
            <span>Bill {o.invoice.invoice_no}</span>
            <span>{formatINR(o.invoice.grand_total)}</span>
          </p>
          <p className="text-sm text-muted">
            {INVOICE_STATUS_LABELS[o.invoice.status]}
            {o.invoice.amount_due !== "0.00" ? ` · due ${formatINR(o.invoice.amount_due)}` : ""}. Items can&apos;t change while the bill stands.
          </p>
          {canSettle && o.invoice.amount_due !== "0.00" && o.invoice.status !== "VOIDED" && (
            <Button onClick={() => setPaying(true)}>Take payment · {formatINR(o.invoice.amount_due)}</Button>
          )}
          {canSettle && <PrintBillButton invoiceId={o.invoice.public_id} onError={(text) => setMessage({ tone: "error", text })} />}
        </section>
      )}

      {message && <Notice tone={message.tone}>{message.text}</Notice>}

      {isOpen(o.status) && (
        <div className="grid gap-2">
          {canSettle && !o.invoice && o.status !== "DRAFT" && <Button onClick={() => setBilling(true)}>Bill</Button>}
          {canServe && o.status === "READY" && o.order_type === "DINE_IN" && (
            <Button busy={busy} onClick={() => void act(() => transitionOrder(o.public_id, "SERVED"), "Marked served.")}>
              Mark served
            </Button>
          )}
          {canServe && noDisplay && ["PLACED", "ACCEPTED", "PREPARING"].includes(o.status) && (
            <Button busy={busy} variant="secondary" onClick={() => void act(() => transitionOrder(o.public_id, "READY"), "Marked ready.")}>
              Mark ready (no kitchen screen)
            </Button>
          )}
          {canEdit && (
            <Button
              variant="secondary"
              onClick={() => {
                saveDraft(o.outlet, { ...emptyDraft(o.order_type), order_id: o.public_id, table: o.table ?? null, table_code: o.table_code ?? "" });
                router.push("/pos");
              }}
            >
              Add items in the POS
            </Button>
          )}
          {canEditOrders && (
            <Button
              variant="secondary"
              busy={busy}
              onClick={() => void act(() => (o.is_on_hold ? resumeOrder(o.public_id) : holdOrder(o.public_id)), o.is_on_hold ? "Resumed." : "On hold.")}
            >
              {o.is_on_hold ? "Resume" : "Hold"}
            </Button>
          )}
          {canEditOrders && o.order_type === "DINE_IN" && freeTables.length > 0 && (
            <div className="grid grid-cols-1 items-end gap-2 min-[400px]:grid-cols-[1fr_auto]">
              <SelectField
                label="Move to table"
                value={moveTo}
                onChange={(e) => setMoveTo(e.target.value)}
                options={[{ value: "", label: "Choose a free table" }, ...freeTables.map((t) => ({ value: t.public_id, label: t.code }))]}
              />
              <Button block={false} variant="secondary" disabled={!moveTo} busy={busy} onClick={() => void act(() => moveTable(o.public_id, moveTo), "Moved.")}>
                Move
              </Button>
            </div>
          )}
          {kind && !o.invoice && (
            <Button variant="danger" onClick={() => setCancelling({ line: null })}>
              {kind === "void" ? "Void order" : "Cancel order"}
            </Button>
          )}
        </div>
      )}

      {o.tickets.length > 0 && (
        <section>
          <h3 className="mb-2 font-semibold">KOTs</h3>
          <ul className="grid gap-2">
            {o.tickets.map((t) => (
              <li key={t.public_id} className="flex items-center justify-between gap-2">
                <span>
                  KOT {t.kot_no} · {t.station_name} · {t.kind === "CANCEL" ? "cancel slip" : t.status.toLowerCase()}
                </span>
                <PrintKotButton ticketId={t.public_id} label="Print" onError={(text) => setMessage({ tone: "error", text })} />
              </li>
            ))}
          </ul>
        </section>
      )}

      <BillDialog
        order={o}
        open={billing}
        onClose={() => setBilling(false)}
        onIssued={() => {
          loaded.reload();
          onChanged();
          floor.reload();
        }}
      />
      {o.invoice && (
        <PaymentDialog
          invoiceId={o.invoice.public_id}
          open={paying}
          onClose={() => {
            setPaying(false);
            loaded.reload();
            onChanged();
            floor.reload();
          }}
          onPaid={() => {
            loaded.reload();
            onChanged();
            floor.reload();
          }}
        />
      )}
      <CancelOrderDialog
        order={o}
        line={cancelling?.line ?? null}
        open={cancelling !== null}
        onClose={() => setCancelling(null)}
        onDone={(result) => {
          setCancelling(null);
          setOrder(result);
          onChanged();
        }}
      />
    </div>
  );
}
