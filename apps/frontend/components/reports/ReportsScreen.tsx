"use client";

import { useState } from "react";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { useSession } from "@/components/session/SessionProvider";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { canAny } from "@/lib/auth/permissions";
import { useApiData } from "@/lib/data/useApiData";
import { CSV_MAX_ROWS, REPORTS, addDays, businessToday, reportQuery, type Report } from "@/lib/reports/api";
import { ReportTable } from "./ReportTable";

/** Pick a report, an outlet and dates; see it, or download it as CSV (build plan §13). */
export function ReportsScreen() {
  const { permissions } = useSession();
  const available = REPORTS.filter((r) => canAny(permissions, r.anyOf));
  const { outlets, list, outlet, choose } = useOutletChoice("reports.outlet");
  const today = businessToday();
  const [slug, setSlug] = useState("");
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const [page, setPage] = useState(1);
  const chosen = available.find((r) => r.slug === slug) ?? available[0];
  const path = chosen && outlet && from && to ? `/reports/${chosen.slug}?${reportQuery(outlet.public_id, from, to, page)}` : null;
  const report = useApiData<Report>(path);

  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet || !chosen) return <EmptyState title="No reports" description="You aren't assigned to an outlet yet." />;

  const range = (start: string, end: string) => {
    setFrom(start);
    setTo(end);
    setPage(1);
  };
  // While another report loads, the last one is still in `data`; don't show it as this one.
  const data = report.data?.report === chosen.slug && !report.error ? report.data : undefined;
  const pages = data ? Math.ceil(data.row_count / data.page_size) : 0;

  return (
    <>
      <Card className="mb-4">
        <div className="grid items-end gap-3 min-[520px]:grid-cols-2 desktop:grid-cols-4">
          <SelectField
            label="Report"
            value={chosen.slug}
            onChange={(e) => {
              setSlug(e.target.value);
              setPage(1);
            }}
            options={available.map((r) => ({ value: r.slug, label: r.title }))}
          />
          <OutletPicker list={list} outlet={outlet} choose={choose} />
          {chosen.usesDates && (
            <>
              <TextField label="From" type="date" value={from} max={to} onChange={(e) => range(e.target.value, to)} />
              <TextField label="To" type="date" value={to} min={from} onChange={(e) => range(from, e.target.value)} />
            </>
          )}
        </div>
        {chosen.usesDates && (
          <div className="mt-3 flex flex-wrap gap-2">
            <Button block={false} variant="secondary" onClick={() => range(today, today)}>
              Today
            </Button>
            <Button block={false} variant="secondary" onClick={() => range(addDays(today, -1), addDays(today, -1))}>
              Yesterday
            </Button>
            <Button block={false} variant="secondary" onClick={() => range(addDays(today, -6), today)}>
              Last 7 days
            </Button>
            <Button block={false} variant="secondary" onClick={() => range(`${today.slice(0, 8)}01`, today)}>
              This month
            </Button>
          </div>
        )}
      </Card>

      {report.error && (
        <Notice tone="error">{Object.values(report.error.fieldErrors).flat().join(" ") || report.error.message}</Notice>
      )}
      {!data && !report.error && <p className="text-muted">Loading report…</p>}
      {data && (
        <>
          {data.summary.length > 0 && (
            <dl className="mb-4 grid gap-3 min-[520px]:grid-cols-2 desktop:grid-cols-4">
              {data.summary.map((s) => (
                <Card key={s.label}>
                  <dt className="text-sm text-muted">{s.label}</dt>
                  <dd className="text-xl font-semibold tabular-nums">{s.value}</dd>
                </Card>
              ))}
            </dl>
          )}
          <Card className="p-0">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
              <h2 className="text-base font-semibold">
                {data.title} · {data.outlet_name}
              </h2>
              {data.row_count > CSV_MAX_ROWS ? (
                <span className="text-sm text-muted">Too many rows to download. Narrow the dates.</span>
              ) : (
                <a
                  href={`/api/v1/reports/${chosen.slug}?${reportQuery(outlet.public_id, from, to)}&export=csv`}
                  download
                  className="text-sm font-semibold text-green hover:underline"
                >
                  Download CSV
                </a>
              )}
            </div>
            <ReportTable report={data} />
            {pages > 1 && (
              <div className="flex items-center justify-between gap-3 border-t border-line p-4">
                <Button block={false} variant="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                  Previous
                </Button>
                <span className="text-sm text-muted">
                  Page {data.page} of {pages} ({data.row_count} rows)
                </span>
                <Button block={false} variant="secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>
                  Next
                </Button>
              </div>
            )}
          </Card>
          {data.notes.length > 0 && (
            <ul className="mt-3 space-y-1 text-sm text-muted">
              {data.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </>
      )}
    </>
  );
}
