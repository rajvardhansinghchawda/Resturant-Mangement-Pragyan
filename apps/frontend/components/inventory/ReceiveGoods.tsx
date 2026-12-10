"use client";

import { useState, type FormEvent } from "react";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { Panel } from "@/components/ui/Panel";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { isApiError } from "@/lib/api/errors";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { formatDate } from "@/lib/format/date";
import { newIdempotencyKey } from "@/lib/idempotency";
import {
  createReceipt,
  formatQty,
  inventoryPaths,
  lineTotals,
  postOpeningStock,
  unitChoices,
  type Ingredient,
  type Receipt,
  type StockLineInput,
  type Unit,
} from "@/lib/inventory/api";
import { addMoney, formatINR } from "@/lib/money";

type Mode = "receipt" | "opening";
const EMPTY: StockLineInput = { ingredient: "", quantity: "", uom: "", rate: "", gst_pct: "0" };

/**
 * Receive goods (build plan §12.6): what came in, in the unit it was bought in, at the
 * rate on the supplier's bill before GST. Stock goes up at once and the average cost
 * moves. "Opening stock" is the one-time starting quantity of each ingredient.
 */
export function ReceiveGoods() {
  const { outlets, list, outlet, choose } = useOutletChoice("inventory.outlet");
  const ingredients = useApiData<Page<Ingredient>>(inventoryPaths.ingredients());
  const units = useApiData<Page<Unit>>(inventoryPaths.units);
  const [mode, setMode] = useState<Mode>("receipt");
  const receipts = useApiData<Page<Receipt>>(outlet ? inventoryPaths.receipts(outlet.public_id) : null);
  const [open, setOpen] = useState<Receipt | null>(null);
  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data || !ingredients.data || !units.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;

  return (
    <>
      <Card className="mb-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-0 basis-48">
            <OutletPicker list={list} outlet={outlet} choose={choose} />
          </div>
          <div role="group" aria-label="What is this" className="flex flex-wrap gap-2">
            {(
              [
                ["receipt", "Goods received"],
                ["opening", "Opening stock"],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                aria-pressed={mode === value}
                onClick={() => setMode(value)}
                className={["rounded-button px-3 py-2 font-semibold", mode === value ? "bg-green text-white" : "bg-white ring-1 ring-line"].join(" ")}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </Card>
      <StockLinesForm
        key={`${mode}:${outlet.public_id}`}
        mode={mode}
        outlet={outlet.public_id}
        ingredients={ingredients.data.results}
        units={units.data.results}
        onPosted={receipts.reload}
      />
      <PageSection title="Recent receipts">
        {!receipts.data ? (
          <p className="text-muted">Loading…</p>
        ) : receipts.data.results.length === 0 ? (
          <p className="text-muted">Nothing received at this outlet yet.</p>
        ) : (
          <ul className="divide-y divide-line">
            {receipts.data.results.map((r) => (
              <li key={r.public_id}>
                <button type="button" onClick={() => setOpen(r)} className="grid w-full grid-cols-[1fr_auto] gap-3 py-2.5 text-left hover:bg-paper">
                  <span>
                    <span className="font-medium">{r.supplier_name}</span>
                    {r.supplier_invoice_no && <span className="text-xs text-muted"> · bill {r.supplier_invoice_no}</span>}
                    <span className="block text-xs text-muted">
                      {formatDate(r.business_date)} · {r.lines.length} line{r.lines.length === 1 ? "" : "s"} · {r.created_by_name}
                    </span>
                  </span>
                  <span className="font-semibold">{formatINR(r.total ?? "0.00")}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </PageSection>
      <Panel title={open ? `Receipt from ${open.supplier_name}` : "Receipt"} open={open !== null} onClose={() => setOpen(null)}>
        {open && <ReceiptDetail receipt={open} />}
      </Panel>
    </>
  );
}

function ReceiptDetail({ receipt }: { receipt: Receipt }) {
  return (
    <>
      <ul className="divide-y divide-line">
        {receipt.lines.map((l) => (
          <li key={l.line_no} className="grid grid-cols-[1fr_auto] gap-2 py-2">
            <span>
              <span className="font-medium">{l.ingredient_name}</span>
              <span className="block text-xs text-muted">
                {formatQty(l.quantity, l.uom)} × {formatINR(l.rate)}
                {Number(l.gst_pct) > 0 ? ` + ${Number(l.gst_pct)}% GST` : ""}
                {l.uom !== l.base_uom ? ` · ${formatQty(l.base_quantity, l.base_uom)}` : ""}
              </span>
            </span>
            <span className="tabular-nums">{formatINR(l.total)}</span>
          </li>
        ))}
      </ul>
      <dl className="mt-3 grid grid-cols-[1fr_auto] gap-1 border-t border-line pt-3 text-sm">
        <dt className="text-muted">Before GST</dt>
        <dd className="text-right">{formatINR(receipt.taxable_total ?? "0.00")}</dd>
        <dt className="text-muted">GST</dt>
        <dd className="text-right">{formatINR(receipt.tax_total ?? "0.00")}</dd>
        <dt className="font-semibold">Total</dt>
        <dd className="text-right font-semibold">{formatINR(receipt.total ?? "0.00")}</dd>
      </dl>
    </>
  );
}

export function StockLinesForm({
  mode,
  outlet,
  ingredients,
  units,
  onPosted,
}: {
  mode: Mode;
  outlet: string;
  ingredients: Ingredient[];
  units: Unit[];
  onPosted: () => void;
}) {
  const [supplier, setSupplier] = useState("");
  const [billNo, setBillNo] = useState("");
  const [billDate, setBillDate] = useState("");
  const [note, setNote] = useState("");
  const [lines, setLines] = useState<StockLineInput[]>([EMPTY]);
  const [key, setKey] = useState(newIdempotencyKey);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string; fields: Record<string, string[]> } | null>(null);
  const [done, setDone] = useState<{ text: string; warnings: string[] } | null>(null);
  const byId = new Map(ingredients.map((i) => [i.public_id, i]));
  const opening = mode === "opening";
  const totals = lines.map((l) => (l.ingredient ? lineTotals(l.quantity, l.rate, opening ? "0" : l.gst_pct) : null));
  const grand = addMoney("0.00", ...totals.map((t) => t?.total ?? "0.00"));

  function change(n: number, patch: Partial<StockLineInput>) {
    setLines(lines.map((l, i) => (i === n ? { ...l, ...patch } : l)));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const body = lines.filter((l) => l.ingredient && l.quantity).map((l) => ({ ...l, rate: l.rate || "0", gst_pct: opening ? "0" : l.gst_pct || "0" }));
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      if (opening) {
        const result = await postOpeningStock({ outlet, lines: body, note: note.trim() }, key);
        setDone({ text: `Opening stock entered for ${result.movements.length} ingredient(s).`, warnings: result.warnings });
      } else {
        const receipt = await createReceipt(
          { outlet, supplier_name: supplier.trim(), supplier_invoice_no: billNo.trim(), invoice_date: billDate || null, notes: note.trim(), lines: body },
          key,
        );
        setDone({ text: `Received ${receipt.lines.length} line(s) from ${receipt.supplier_name}: ${formatINR(receipt.total ?? "0.00")}.`, warnings: [] });
      }
      setLines([EMPTY]);
      setSupplier("");
      setBillNo("");
      setBillDate("");
      setNote("");
      setKey(newIdempotencyKey());
      onPosted();
    } catch (err) {
      if (!isApiError(err)) throw err;
      setError({ message: err.message, fields: err.fieldErrors });
    } finally {
      setBusy(false);
    }
  }

  const fields = error?.fields ?? {};
  return (
    <PageSection
      title={opening ? "Opening stock" : "Goods received"}
      description={
        opening
          ? "What is in the store right now, once per ingredient. Later changes are receipts, wastage or a stock count."
          : "Type what the supplier's bill says. Rates are before GST; stock is valued at that rate."
      }
    >
      <form onSubmit={(e) => void submit(e)} className="grid gap-3" aria-label={opening ? "Opening stock" : "Goods received"}>
        {!opening && (
          <div className="grid gap-3 min-[520px]:grid-cols-3">
            <TextField label="Supplier" value={supplier} maxLength={120} placeholder="Sharma Dairy" errors={fields.supplier_name} onChange={(e) => setSupplier(e.target.value)} />
            <TextField label="Bill number" value={billNo} maxLength={40} errors={fields.supplier_invoice_no} onChange={(e) => setBillNo(e.target.value)} />
            <TextField label="Bill date" type="date" value={billDate} errors={fields.invoice_date} onChange={(e) => setBillDate(e.target.value)} />
          </div>
        )}
        {lines.map((line, n) => {
          const ingredient = byId.get(line.ingredient);
          const choices = ingredient ? unitChoices(ingredient, units) : [];
          const t = totals[n];
          return (
            <fieldset key={n} className="grid items-end gap-2 rounded-card border border-line p-3 desktop:grid-cols-[2fr_1fr_1fr_1fr_1fr_auto]">
              <legend className="sr-only">Line {n + 1}</legend>
              <SelectField
                label="Ingredient"
                value={line.ingredient}
                errors={fields[`lines[${n}].ingredient`]}
                onChange={(e) => {
                  const picked = byId.get(e.target.value);
                  change(n, { ingredient: e.target.value, uom: picked?.purchase_uom ?? picked?.base_uom ?? "" });
                }}
                options={[{ value: "", label: "Choose…" }, ...ingredients.map((i) => ({ value: i.public_id, label: i.name }))]}
              />
              <TextField label="Quantity" inputMode="decimal" value={line.quantity} errors={fields[`lines[${n}].quantity`]} onChange={(e) => change(n, { quantity: e.target.value })} />
              <SelectField
                label="Unit"
                value={line.uom}
                errors={fields[`lines[${n}].uom`]}
                onChange={(e) => change(n, { uom: e.target.value })}
                options={choices.length ? choices.map((u) => ({ value: u, label: u })) : [{ value: "", label: "—" }]}
              />
              <TextField
                label={`Rate per ${line.uom || "unit"}`}
                inputMode="decimal"
                value={line.rate}
                errors={fields[`lines[${n}].rate`]}
                onChange={(e) => change(n, { rate: e.target.value })}
              />
              {opening ? (
                <p className="pb-3 text-sm text-muted tabular-nums">{t ? formatINR(t.total) : ""}</p>
              ) : (
                <TextField label="GST %" inputMode="decimal" value={line.gst_pct} errors={fields[`lines[${n}].gst_pct`]} onChange={(e) => change(n, { gst_pct: e.target.value })} />
              )}
              <button type="button" className="pb-3 text-sm text-red hover:underline" aria-label={`Remove line ${n + 1}`} onClick={() => setLines(lines.length > 1 ? lines.filter((_, i) => i !== n) : [EMPTY])}>
                Remove
              </button>
            </fieldset>
          );
        })}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button type="button" className="text-sm font-semibold text-green hover:underline" onClick={() => setLines([...lines, EMPTY])}>
            Add a line
          </button>
          <p className="font-semibold" data-testid="receipt-total">
            {opening ? "Value" : "Total with GST"} {formatINR(grand)}
          </p>
        </div>
        <TextField label="Note" value={note} maxLength={opening ? 200 : 300} onChange={(e) => setNote(e.target.value)} />
        {error && <Notice tone="error">{error.message}</Notice>}
        {done && <Notice tone="success">{done.text}</Notice>}
        {done?.warnings.map((w) => (
          <Notice key={w} tone="warning">
            {w}
          </Notice>
        ))}
        <Button type="submit" busy={busy} busyLabel="Saving…" disabled={(!opening && !supplier.trim()) || !lines.some((l) => l.ingredient && l.quantity)}>
          {opening ? "Enter opening stock" : "Receive goods"}
        </Button>
      </form>
    </PageSection>
  );
}
