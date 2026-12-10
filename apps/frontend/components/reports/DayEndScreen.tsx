"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useBillPaper } from "@/components/billing/BillSlip";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { useCan } from "@/components/session/SessionProvider";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { TextField } from "@/components/ui/TextField";
import { PAYMENT_METHOD_LABELS, type PaymentMethod } from "@/lib/billing/api";
import { useApiData } from "@/lib/data/useApiData";
import { useSave } from "@/lib/data/useSave";
import { formatDate, formatTime } from "@/lib/format/date";
import { newIdempotencyKey } from "@/lib/idempotency";
import { formatINR } from "@/lib/money";
import { businessToday, closeDay, dayEndPath, printDay, type DayEnd } from "@/lib/reports/api";
import { ZSlip } from "./ZSlip";

function Figure({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className={`flex justify-between gap-3 py-1.5 ${strong ? "font-semibold" : ""}`}>
      <dt>{label}</dt>
      <dd className="tabular-nums">{value}</dd>
    </div>
  );
}

function Figures({ day }: { day: DayEnd }) {
  const s = day.summary;
  return (
    <div className="grid gap-4 desktop:grid-cols-2">
      <PageSection title="Sales">
        <dl className="divide-y divide-line">
          <Figure label="Bills" value={String(s.sales.invoices)} />
          <Figure label="Gross sales" value={formatINR(s.sales.gross)} />
          <Figure label="Discounts" value={formatINR(s.sales.discounts)} />
          <Figure label="Complimentary" value={formatINR(s.sales.complimentary)} />
          <Figure label="Net sales" value={formatINR(s.sales.net)} strong />
          <Figure label="Tax" value={formatINR(s.sales.tax)} />
          <Figure label="Service charge" value={formatINR(s.sales.service_charge)} />
          <Figure label="Round-off" value={formatINR(s.sales.round_off)} />
          <Figure label="Total billed" value={formatINR(s.sales.total_billed)} strong />
          <Figure label={`Still to be paid (${s.sales.outstanding_count})`} value={formatINR(s.sales.outstanding)} />
        </dl>
      </PageSection>
      <PageSection title="Money and corrections">
        <dl className="divide-y divide-line">
          {s.payments.map((p) => (
            <Figure key={p.method} label={`${PAYMENT_METHOD_LABELS[p.method as PaymentMethod] ?? p.method} (net)`} value={formatINR(p.net)} />
          ))}
          <Figure label="Collections" value={formatINR(s.collections)} strong />
          <Figure label={`Voided bills (${s.voids.count})`} value={formatINR(s.voids.total)} />
          <Figure label={`Refunds (${s.refunds.count})`} value={formatINR(s.refunds.total)} />
          <Figure label={`Cancelled after KOT (${s.cancelled_after_kot.count})`} value={formatINR(s.cancelled_after_kot.total)} />
          <Figure label="Cash difference" value={formatINR(s.cash_variance)} />
          <Figure label="Kitchen tickets" value={String(s.kitchen.tickets)} />
        </dl>
      </PageSection>
    </div>
  );
}

function CloseForm({ day, outlet, onClosed }: { day: DayEnd; outlet: string; onClosed: () => void }) {
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [key, setKey] = useState(newIdempotencyKey);
  const save = useSave();
  const blockers = day.blockers ?? { open_sessions: [], open_orders: [] };
  const missing = blockers.open_orders.filter((o) => !reasons[o.order]?.trim()).length;
  const blocked = blockers.open_sessions.length > 0 || missing > 0;

  return (
    <PageSection title="Close the day" description="Closing keeps a copy of today's figures. Later corrections show as revisions.">
      {blockers.open_sessions.length > 0 && (
        <Notice tone="warning">
          Close these cash drawers first: {blockers.open_sessions.map((s) => s.cashier).join(", ")}.{" "}
          <Link href="/cash" className="font-semibold underline">
            Open cash drawer
          </Link>
        </Notice>
      )}
      {blockers.open_orders.length > 0 && (
        <div className="mt-3 space-y-3">
          <p>
            These orders are still open. Settle or cancel them in{" "}
            <Link href="/orders" className="font-semibold text-green underline">
              Orders
            </Link>
            , or say why each one is carried over.
          </p>
          {blockers.open_orders.map((o) => (
            <TextField
              key={o.order}
              label={`Why order ${o.order_no ?? "(draft)"}${o.table ? ` at table ${o.table}` : ""} stays open`}
              value={reasons[o.order] ?? ""}
              maxLength={200}
              onChange={(e) => {
                setReasons({ ...reasons, [o.order]: e.target.value });
                setKey(newIdempotencyKey());
              }}
            />
          ))}
        </div>
      )}
      <div className="mt-3 space-y-3">
        <TextField
          label="Note (optional)"
          value={note}
          maxLength={500}
          onChange={(e) => {
            setNote(e.target.value);
            setKey(newIdempotencyKey());
          }}
        />
        {save.message && <Notice tone={save.tone}>{save.message}</Notice>}
        <Button
          block={false}
          disabled={blocked}
          busy={save.busy}
          busyLabel="Closing…"
          onClick={async () => {
            const done = await save.run(() =>
              closeDay(
                {
                  outlet,
                  business_date: day.business_date,
                  carry_over: blockers.open_orders.map((o) => ({ order: o.order, reason: reasons[o.order]!.trim() })),
                  note,
                },
                key,
              ),
            );
            if (done) onClosed();
          }}
        >
          Close the day
        </Button>
      </div>
    </PageSection>
  );
}

function PrintZ({ outlet, date, onPrinted }: { outlet: string; date: string; onPrinted: () => void }) {
  const paper = useBillPaper();
  const [printed, setPrinted] = useState<DayEnd | null>(null);
  const save = useSave();

  useEffect(() => {
    if (!printed) return;
    const done = () => {
      setPrinted(null);
      onPrinted();
    };
    window.addEventListener("afterprint", done, { once: true });
    window.print();
    return () => window.removeEventListener("afterprint", done);
  }, [printed, onPrinted]);

  return (
    <>
      <Button
        block={false}
        busy={save.busy}
        busyLabel="Printing…"
        onClick={async () => {
          const found = await save.run(() => printDay(outlet, date));
          if (found) setPrinted(found);
        }}
      >
        Print Z-report
      </Button>
      {save.message && <span className="text-sm text-red">{save.message}</span>}
      {printed && createPortal(<ZSlip day={printed} paper={paper} />, document.body)}
    </>
  );
}

/** The day-end screen (build plan §11): the day's figures, what blocks closing, print. */
export function DayEndScreen() {
  const canClose = useCan("cash_session.manage");
  const { outlets, list, outlet, choose } = useOutletChoice("reports.outlet");
  const [date, setDate] = useState(() => businessToday());
  const found = useApiData<DayEnd>(outlet && date ? dayEndPath(outlet.public_id, date) : null);

  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;
  const day = found.data?.business_date === date && !found.error ? found.data : undefined;

  return (
    <>
      <Card className="mb-4">
        <div className="grid items-end gap-3 min-[520px]:grid-cols-2 desktop:grid-cols-4">
          <OutletPicker list={list} outlet={outlet} choose={choose} />
          <TextField label="Business date" type="date" value={date} max={businessToday()} onChange={(e) => setDate(e.target.value)} />
        </div>
      </Card>
      {found.error && <ApiErrorState error={found.error} />}
      {!day && !found.error && <p className="text-muted">Loading the day…</p>}
      {day && (
        <>
          <Card className="mb-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <Badge tone={day.status === "CLOSED" ? "good" : "warn"}>{day.status === "CLOSED" ? "Closed" : "Not closed"}</Badge>
                {day.close && (
                  <span className="text-sm text-muted">
                    {formatDate(day.close.closed_at)} {formatTime(day.close.closed_at)} by {day.close.closed_by}
                  </span>
                )}
              </div>
              {day.status === "CLOSED" && <PrintZ outlet={outlet.public_id} date={date} onPrinted={found.reload} />}
            </div>
          </Card>
          {day.changes.length > 0 && (
            <div className="mb-4">
              <Notice tone="warning">
                <strong>Revised after close.</strong>
                <ul className="mt-1">
                  {day.changes.map((c) => (
                    <li key={c.label}>
                      {c.label}: was {c.at_close}, now {c.now}
                    </li>
                  ))}
                </ul>
              </Notice>
            </div>
          )}
          <Figures day={day} />
          {day.status === "OPEN" && canClose && <CloseForm key={`${outlet.public_id}-${date}`} day={day} outlet={outlet.public_id} onClosed={found.reload} />}
        </>
      )}
    </>
  );
}
