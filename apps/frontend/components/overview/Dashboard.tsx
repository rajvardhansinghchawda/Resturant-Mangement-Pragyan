"use client";

import Link from "next/link";
import { useEffect } from "react";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { PAYMENT_METHOD_LABELS, type PaymentMethod } from "@/lib/billing/api";
import { useApiData } from "@/lib/data/useApiData";
import { formatDate } from "@/lib/format/date";
import { formatINR } from "@/lib/money";
import type { Dashboard as Data } from "@/lib/reports/api";

const REFRESH_MS = 60_000; // the server caches for the same time

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Card>
      <p className="text-sm text-muted">{label}</p>
      <p className="text-2xl font-semibold tabular-nums">{value}</p>
      {hint && <p className="mt-1 text-xs text-muted">{hint}</p>}
    </Card>
  );
}

export function DashboardFigures({ data }: { data: Data }) {
  const { sales, orders, last_week: last } = data;
  const lastDay = formatDate(`${last.business_date}T12:00:00+05:30`);
  if (sales.invoices === 0 && orders.total === 0 && orders.open === 0) {
    return (
      <Card>
        <EmptyState
          title="No sales yet today"
          description={`Today's sales show here as soon as the first order is taken. Same day last week: ${formatINR(last.total_billed)}.`}
        />
      </Card>
    );
  }
  return (
    <>
      <div className="mb-4 grid gap-3 min-[520px]:grid-cols-2 desktop:grid-cols-4">
        <Stat label="Net sales" value={formatINR(sales.net)} hint={`Gross ${formatINR(sales.gross)}, before tax`} />
        <Stat label="Total billed" value={formatINR(sales.total_billed)} hint={`${lastDay}: ${formatINR(last.total_billed)}`} />
        <Stat label="Bills" value={String(sales.invoices)} hint={`${lastDay}: ${last.invoices}`} />
        <Stat label="Average order value" value={formatINR(sales.aov)} hint="Net sales ÷ paid bills" />
      </div>
      {orders.open_from_earlier_days > 0 && (
        <div className="mb-4">
          <Notice tone="warning">
            {orders.open_from_earlier_days} order(s) from an earlier day are still open.{" "}
            <Link href="/orders" className="font-semibold underline">
              See orders
            </Link>
          </Notice>
        </div>
      )}
      <div className="mb-4 grid gap-4 desktop:grid-cols-3">
        <Card>
          <h2 className="mb-2 text-base font-semibold">Money received</h2>
          {data.payments.length === 0 ? (
            <p className="text-muted">No payments yet.</p>
          ) : (
            <ul className="divide-y divide-line">
              {data.payments.map((p) => (
                <li key={p.method} className="flex justify-between py-1.5">
                  <span>{PAYMENT_METHOD_LABELS[p.method as PaymentMethod] ?? p.method}</span>
                  <span className="tabular-nums">{formatINR(p.net)}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-2 text-sm text-muted">
            Still to be paid: {formatINR(sales.outstanding)}
            {data.refunds.count > 0 && ` · Refunds: ${formatINR(data.refunds.total)}`}
          </p>
        </Card>
        <Card>
          <h2 className="mb-2 text-base font-semibold">Top items</h2>
          {data.top_items.length === 0 ? (
            <p className="text-muted">Nothing billed yet.</p>
          ) : (
            <ol className="divide-y divide-line">
              {data.top_items.map((i) => (
                <li key={i.name} className="flex justify-between gap-3 py-1.5">
                  <span className="min-w-0 truncate">
                    {i.name} × {Number(i.quantity)}
                  </span>
                  <span className="shrink-0 tabular-nums">{formatINR(i.net)}</span>
                </li>
              ))}
            </ol>
          )}
        </Card>
        <Card>
          <h2 className="mb-2 text-base font-semibold">Orders</h2>
          <p className="text-2xl font-semibold tabular-nums">{orders.open} open</p>
          <ul className="mt-2 text-sm text-muted">
            {orders.by_status.map((s) => (
              <li key={s.status} className="flex justify-between">
                <span>{s.status.charAt(0) + s.status.slice(1).toLowerCase()}</span>
                <span className="tabular-nums">{s.count}</span>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}

/** Today at one outlet (report R1): refreshed every minute. */
export function Dashboard() {
  const { outlets, list, outlet, choose } = useOutletChoice("reports.outlet");
  const found = useApiData<Data>(outlet ? `/dashboard?outlet=${outlet.public_id}` : null);
  const { reload } = found;
  useEffect(() => {
    const timer = setInterval(reload, REFRESH_MS);
    return () => clearInterval(timer);
  }, [reload]);

  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;
  return (
    <>
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <OutletPicker list={list} outlet={outlet} choose={choose} />
        <Link href="/reports" className="font-semibold text-green hover:underline">
          All reports
        </Link>
      </div>
      {found.error && <ApiErrorState error={found.error} />}
      {!found.data && !found.error && <p className="text-muted">Loading today&apos;s sales…</p>}
      {found.data && <DashboardFigures data={found.data} />}
    </>
  );
}
