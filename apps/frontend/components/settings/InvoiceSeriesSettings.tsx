"use client";

import { useState } from "react";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { TextField } from "@/components/ui/TextField";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { useSave } from "@/lib/data/useSave";
import { settingsPaths, updateSeriesPrefix, type InvoiceSeries } from "@/lib/settings/api";

const KIND_LABELS: Record<InvoiceSeries["kind"], string> = { INVOICE: "Invoices", CREDIT_NOTE: "Credit notes" };

/**
 * PRD SET-05 / §12.4, ADR 0012: invoice numbers look like DRV/2627/00123 (GST allows 16
 * characters, so the prefix is at most 5 and unique within the year). The prefix can change
 * until the first number of the financial year is used; after that it is locked (S3).
 */
export function InvoiceSeriesSettings() {
  const series = useApiData<Page<InvoiceSeries>>(settingsPaths.invoiceSeries);
  if (series.error && !series.data) return <ApiErrorState error={series.error} />;
  if (!series.data) return <p className="text-muted">Loading…</p>;
  return (
    <PageSection
      title="Invoice numbering"
      description="Numbers are given only when a bill is issued, one after another with no gaps. They look like DRV/2627/00123: a prefix of up to 5 characters, the financial year, then the number. A new financial year starts again at 00001 with the same prefix."
    >
      <ul className="divide-y divide-line">
        {series.data.results.map((row) => (
          <SeriesRow key={`${row.public_id}:${row.version}`} row={row} onSaved={series.reload} />
        ))}
      </ul>
    </PageSection>
  );
}

function SeriesRow({ row, onSaved }: { row: InvoiceSeries; onSaved: () => void }) {
  const save = useSave();
  const [prefix, setPrefix] = useState(row.prefix);
  return (
    <li className="flex flex-wrap items-end justify-between gap-3 py-3">
      <div>
        <p className="font-medium">
          {KIND_LABELS[row.kind]} · {row.fy} {row.prefix_locked && <Badge>Locked</Badge>}
        </p>
        <p className="text-xs text-muted">Next number: {row.next_document_number}</p>
      </div>
      {row.prefix_locked ? (
        <p className="text-xs text-muted">Already used this year; the prefix can change from next April.</p>
      ) : (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={async (e) => {
            e.preventDefault();
            if (await save.run(() => updateSeriesPrefix(row.public_id, prefix, row.version), { onConflict: onSaved })) onSaved();
          }}
        >
          <div className="w-full max-w-32 min-w-[100px]">
            <TextField label="Prefix" value={prefix} onChange={(e) => setPrefix(e.target.value.toUpperCase())} errors={save.fieldErrors.prefix} maxLength={5} />
          </div>
          <Button type="submit" block={false} variant="secondary" busy={save.busy} disabled={prefix === row.prefix}>
            Save
          </Button>
        </form>
      )}
      {save.message && (
        <div className="w-full">
          <Notice tone={save.tone}>{save.message}</Notice>
        </div>
      )}
    </li>
  );
}
