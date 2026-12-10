"use client";

import { useState } from "react";
import { ApprovalFields } from "@/components/orders/ApprovalFields";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { Panel } from "@/components/ui/Panel";
import { TextField } from "@/components/ui/TextField";
import { isApiError } from "@/lib/api/errors";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { formatDate, formatTime } from "@/lib/format/date";
import { newIdempotencyKey } from "@/lib/idempotency";
import {
  INVENTORY,
  cancelCount,
  enterCounts,
  formatQty,
  inventoryPaths,
  postCount,
  startCount,
  type Count,
  type CountSummary,
} from "@/lib/inventory/api";
import { formatINR } from "@/lib/money";
import type { Approval } from "@/lib/orders/api";

const QTY = /^\d+(\.\d{1,3})?$/;
const STATUS: Record<NonNullable<CountSummary["status"]>, { label: string; tone: "good" | "warn" | "neutral" }> = {
  OPEN: { label: "Counting", tone: "warn" },
  POSTED: { label: "Posted", tone: "good" },
  CANCELLED: { label: "Cancelled", tone: "neutral" },
};

/** counted - system, as a signed string with 3 places, or null when not counted yet. */
export function varianceOf(system: string, counted: string): string | null {
  if (!QTY.test(counted.trim())) return null;
  const milli = (s: string) => Math.round(Number(s) * 1000);
  const diff = milli(counted) - milli(system);
  return (diff / 1000).toFixed(3);
}

/**
 * Stock count (build plan §12.9): the system quantity is noted when the count starts;
 * when it is posted, each difference against the quantity at that moment becomes an
 * adjustment (sales during the count are allowed for, I12). One open count per outlet.
 */
export function StockCountsScreen() {
  const { outlets, list, outlet, choose } = useOutletChoice("inventory.outlet");
  const counts = useApiData<Page<CountSummary>>(outlet ? inventoryPaths.counts(outlet.public_id) : null);
  const [open, setOpen] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;
  const rows = counts.data?.results ?? [];
  const current = rows.find((c) => c.status === "OPEN");

  async function start() {
    if (!outlet) return;
    setStarting(true);
    setError(null);
    try {
      const count = await startCount({ outlet: outlet.public_id, note: "" });
      counts.reload();
      setOpen(count.public_id);
    } catch (err) {
      if (!isApiError(err)) throw err;
      setError(err.message);
    } finally {
      setStarting(false);
    }
  }

  return (
    <>
      <Card className="mb-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-0 basis-48">
            <OutletPicker list={list} outlet={outlet} choose={choose} />
          </div>
          {current ? (
            <Button block={false} className="ml-auto" onClick={() => setOpen(current.public_id)}>
              Continue counting
            </Button>
          ) : (
            <Button block={false} className="ml-auto" busy={starting} busyLabel="Starting…" onClick={() => void start()}>
              Start a stock count
            </Button>
          )}
        </div>
        {error && (
          <div className="mt-3">
            <Notice tone="error">{error}</Notice>
          </div>
        )}
      </Card>
      <PageSection title="Counts">
        {!counts.data ? (
          <p className="text-muted">Loading…</p>
        ) : rows.length === 0 ? (
          <p className="text-muted">No stock counts at this outlet yet.</p>
        ) : (
          <ul className="divide-y divide-line">
            {rows.map((c) => (
              <li key={c.public_id}>
                <button type="button" onClick={() => setOpen(c.public_id)} className="grid w-full grid-cols-[1fr_auto] gap-3 py-2.5 text-left hover:bg-paper">
                  <span>
                    <span className="font-medium">Started {formatDate(c.started_at)}</span> <Badge tone={STATUS[c.status ?? "OPEN"].tone}>{STATUS[c.status ?? "OPEN"].label}</Badge>
                    <span className="block text-xs text-muted">
                      {c.lines_counted} of {c.lines_total} counted
                    </span>
                  </span>
                  {c.status === "POSTED" && <span className="font-semibold">{formatINR(c.variance_value ?? "0.00")}</span>}
                </button>
              </li>
            ))}
          </ul>
        )}
      </PageSection>
      <Panel title="Stock count" open={open !== null} onClose={() => setOpen(null)}>
        {open && <CountSheet key={open} id={open} onChanged={counts.reload} />}
      </Panel>
    </>
  );
}

export function CountSheet({ id, onChanged }: { id: string; onChanged: () => void }) {
  const loaded = useApiData<Count>(inventoryPaths.count(id));
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<"save" | "post" | "cancel" | null>(null);
  const [error, setError] = useState<{ message: string; fields: Record<string, string[]> } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [asked, setAsked] = useState(false);
  const [approval, setApproval] = useState<Approval>({ approver_id: "", pin: "" });
  const [key] = useState(newIdempotencyKey);
  if (loaded.error && !loaded.data) return <ApiErrorState error={loaded.error} />;
  if (!loaded.data) return <p className="text-muted">Loading…</p>;
  const count = loaded.data;
  const editable = count.status === "OPEN";
  const value = (ingredient: string, saved: string | null | undefined) => typed[ingredient] ?? (saved != null ? String(Number(saved)) : "");
  const dirty = Object.keys(typed).length > 0;

  async function act(kind: "save" | "post" | "cancel", fn: () => Promise<Count>, success: string) {
    setBusy(kind);
    setError(null);
    setNotice(null);
    try {
      await fn();
      setTyped({});
      setNotice(success);
      loaded.reload();
      onChanged();
    } catch (err) {
      if (!isApiError(err)) throw err;
      if (err.code === "approval_required") setAsked(true);
      if (err.code === "concurrent_update" || err.code === "invalid_transition") loaded.reload();
      setError({ message: err.message, fields: err.fieldErrors });
    } finally {
      setBusy(null);
    }
  }

  const save = () =>
    act(
      "save",
      () =>
        enterCounts(
          id,
          Object.entries(typed).map(([ingredient, q]) => ({ ingredient, quantity: q.trim() === "" ? null : q.trim() })),
        ),
      "Counts saved.",
    );

  return (
    <div className="grid gap-4">
      <p className="text-sm text-muted">
        {count.outlet_name} · started {formatDate(count.started_at)} {formatTime(count.started_at)} · {count.lines_counted} of {count.lines_total} counted
      </p>
      {count.status === "POSTED" && <Notice tone="success">Posted. Differences were booked as adjustments worth {formatINR(count.variance_value ?? "0.00")}.</Notice>}
      {editable && <p className="text-sm text-muted">Service can carry on. Count the items that aren’t being used right now first, and post soon after counting.</p>}
      {count.status === "CANCELLED" && <Notice tone="info">This count was cancelled; nothing was changed.</Notice>}
      <ul className="divide-y divide-line">
        {count.lines.map((l) => {
          const shownValue = value(l.ingredient, l.counted_qty);
          const variance = editable ? varianceOf(l.system_qty_at_start, shownValue) : (l.variance_qty ?? null);
          return (
            <li key={l.ingredient} className="grid grid-cols-[1fr_8rem] items-end gap-3 py-2.5">
              <span>
                <span className="font-medium">{l.ingredient_name}</span>
                <span className="block text-xs text-muted">
                  System {formatQty(l.system_qty_at_start, l.base_uom)}
                  {variance !== null && Number(variance) !== 0 && (
                    <span className={Number(variance) < 0 ? "text-red" : "text-green"}>
                      {" "}
                      · {Number(variance) > 0 ? "+" : ""}
                      {formatQty(variance, l.base_uom)}
                    </span>
                  )}
                </span>
              </span>
              {editable ? (
                <TextField
                  label={`Counted (${l.base_uom})`}
                  inputMode="decimal"
                  value={shownValue}
                  onChange={(e) => setTyped({ ...typed, [l.ingredient]: e.target.value })}
                />
              ) : (
                <span className="text-right tabular-nums">{l.counted_qty != null ? formatQty(l.counted_qty, l.base_uom) : "—"}</span>
              )}
            </li>
          );
        })}
      </ul>
      {editable && asked && (
        <ApprovalFields permission={INVENTORY.adjustApprove} outlet={count.outlet} value={approval} onChange={setApproval} errors={error?.fields.pin} />
      )}
      {error && <Notice tone="error">{error.message}</Notice>}
      {notice && <Notice tone="success">{notice}</Notice>}
      {editable && (
        <div className="grid gap-2">
          <Button variant="secondary" busy={busy === "save"} busyLabel="Saving…" disabled={!dirty || busy !== null} onClick={() => void save()}>
            Save counts
          </Button>
          <Button
            busy={busy === "post"}
            busyLabel="Posting…"
            disabled={dirty || count.lines_counted === 0 || busy !== null}
            onClick={() => void act("post", () => postCount(id, asked && approval.pin ? { approval } : {}, key), "Count posted.")}
          >
            Post the count
          </Button>
          {dirty && <p className="text-xs text-muted">Save the counts before posting.</p>}
          <Button variant="danger" busy={busy === "cancel"} disabled={busy !== null} onClick={() => void act("cancel", () => cancelCount(id), "Count cancelled.")}>
            Cancel the count
          </Button>
        </div>
      )}
    </div>
  );
}
