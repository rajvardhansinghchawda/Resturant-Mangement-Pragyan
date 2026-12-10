"use client";

import { useEffect, useState, type FormEvent } from "react";
import { ApprovalFields } from "@/components/orders/ApprovalFields";
import { OutletPicker, useOutletChoice } from "@/components/orders/useOutletChoice";
import { useCan } from "@/components/session/SessionProvider";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { isApiError } from "@/lib/api/errors";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { formatDate } from "@/lib/format/date";
import { newIdempotencyKey } from "@/lib/idempotency";
import {
  INVENTORY,
  WASTAGE_REASONS,
  adjustStock,
  formatQty,
  inventoryPaths,
  previewStock,
  recordWastage,
  unitChoices,
  type Adjustment,
  type Direction,
  type Ingredient,
  type Preview,
  type Unit,
  type Wastage,
  type WastageReason,
} from "@/lib/inventory/api";
import { formatINR } from "@/lib/money";
import type { Approval } from "@/lib/orders/api";

type Kind = "WASTAGE" | "ADJUSTMENT";
const QTY = /^\d+(\.\d{1,3})?$/;

/**
 * Wastage and adjustments (build plan §12.7, §12.9). Both say what the quantity means in
 * the base unit and in rupees before saving (edge case I17: "2" typed in kg instead of g),
 * and ask for a manager's PIN above the outlet's limit. Stock never goes below zero here.
 */
export function StockOutScreen({ kind }: { kind: Kind }) {
  const { outlets, list, outlet, choose } = useOutletChoice("inventory.outlet");
  const ingredients = useApiData<Page<Ingredient>>(inventoryPaths.ingredients());
  const units = useApiData<Page<Unit>>(inventoryPaths.units);
  const history = useApiData<Page<Wastage | Adjustment>>(
    outlet ? (kind === "WASTAGE" ? inventoryPaths.wastage(outlet.public_id) : inventoryPaths.adjustments(outlet.public_id)) : null,
  );
  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data || !ingredients.data || !units.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No outlet" description="You aren't assigned to an outlet yet." />;

  return (
    <>
      <Card className="mb-4">
        <div className="max-w-xs">
          <OutletPicker list={list} outlet={outlet} choose={choose} />
        </div>
      </Card>
      <StockOutForm
        key={outlet.public_id}
        kind={kind}
        outlet={outlet.public_id}
        ingredients={ingredients.data.results}
        units={units.data.results}
        onSaved={history.reload}
      />
      <PageSection title={kind === "WASTAGE" ? "Recent wastage" : "Recent adjustments"}>
        {!history.data ? (
          <p className="text-muted">Loading…</p>
        ) : history.data.results.length === 0 ? (
          <p className="text-muted">Nothing recorded at this outlet yet.</p>
        ) : (
          <ul className="divide-y divide-line">
            {history.data.results.map((r) => {
              const out = !("direction" in r) || r.direction === "OUT";
              const label = "direction" in r ? r.reason : (WASTAGE_REASONS.find((w) => w.value === r.reason)?.label ?? r.reason);
              return (
                <li key={r.public_id} className="grid grid-cols-[1fr_auto] gap-3 py-2.5">
                  <span>
                    <span className="font-medium">{r.ingredient_name}</span> <Badge tone={out ? "bad" : "good"}>{out ? "Out" : "In"}</Badge>
                    <span className="block text-xs text-muted">
                      {formatDate(r.business_date)} · {label}
                      {r.note ? ` · ${r.note}` : ""}
                    </span>
                  </span>
                  <span className="text-right">
                    <span className="block font-semibold tabular-nums">{formatQty(r.base_quantity, r.base_uom)}</span>
                    {r.value && <span className="block text-xs text-muted">{formatINR(r.value)}</span>}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </PageSection>
    </>
  );
}

export function StockOutForm({
  kind,
  outlet,
  ingredients,
  units,
  onSaved,
}: {
  kind: Kind;
  outlet: string;
  ingredients: Ingredient[];
  units: Unit[];
  onSaved: () => void;
}) {
  const approveCode = kind === "WASTAGE" ? INVENTORY.wastageApprove : INVENTORY.adjustApprove;
  const canApprove = useCan(approveCode);
  const [ingredient, setIngredient] = useState("");
  const [quantity, setQuantity] = useState("");
  const [uom, setUom] = useState("");
  const [direction, setDirection] = useState<Direction>("OUT");
  const [reason, setReason] = useState<string>(kind === "WASTAGE" ? "SPOILED" : "");
  const [note, setNote] = useState("");
  const [preview, setPreview] = useState<{ for: string; data: Preview | null; error: string | null } | null>(null);
  const [approval, setApproval] = useState<Approval>({ approver_id: "", pin: "" });
  const [asked, setAsked] = useState(false);
  const [key, setKey] = useState(newIdempotencyKey);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string; fields: Record<string, string[]> } | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const picked = ingredients.find((i) => i.public_id === ingredient);
  const choices = picked ? unitChoices(picked, units) : [];
  const ready = Boolean(picked && uom && QTY.test(quantity.trim()) && Number(quantity) > 0);
  const previewFor = ready ? `${ingredient}|${quantity.trim()}|${uom}` : "";

  useEffect(() => {
    if (!previewFor) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      previewStock({ outlet, ingredient, quantity: quantity.trim(), uom, kind }).then(
        (data) => !cancelled && setPreview({ for: previewFor, data, error: null }),
        (err: unknown) => !cancelled && setPreview({ for: previewFor, data: null, error: isApiError(err) ? err.message : String(err) }),
      );
    }, 300);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [previewFor, outlet, ingredient, quantity, uom, kind]);

  const shown = preview?.for === previewFor ? preview : null;
  const p = shown?.data ?? null;
  const short = p !== null && (kind === "WASTAGE" || direction === "OUT") && Number(p.base_quantity) > Number(p.on_hand);
  const needsPin = (p?.needs_approval ?? false) || (asked && !canApprove);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setDone(null);
    const withApproval = needsPin && approval.pin ? { approval } : {};
    try {
      const common = { outlet, ingredient, quantity: quantity.trim(), uom, note: note.trim(), ...withApproval };
      const saved =
        kind === "WASTAGE"
          ? await recordWastage({ ...common, reason: reason as WastageReason }, key)
          : await adjustStock({ ...common, direction, reason: reason.trim() }, key);
      setDone(`${kind === "WASTAGE" ? "Wastage" : "Adjustment"} saved: ${saved.ingredient_name} ${formatQty(saved.base_quantity, saved.base_uom)}.`);
      setQuantity("");
      setNote("");
      if (kind === "ADJUSTMENT") setReason("");
      setApproval({ approver_id: "", pin: "" });
      setAsked(false);
      setKey(newIdempotencyKey());
      onSaved();
    } catch (err) {
      if (!isApiError(err)) throw err;
      if (err.code === "approval_required") setAsked(true);
      setError({ message: err.message, fields: err.fieldErrors });
    } finally {
      setBusy(false);
    }
  }

  const fields = error?.fields ?? {};
  return (
    <PageSection
      title={kind === "WASTAGE" ? "Record wastage" : "Adjust stock"}
      description={
        kind === "WASTAGE"
          ? "Spoiled, expired or spilt: it comes off stock at its average cost."
          : "Correct the stock when it is wrong and you know why. For a full recount, use a stock count."
      }
    >
      <form onSubmit={(e) => void submit(e)} className="grid gap-3" aria-label={kind === "WASTAGE" ? "Record wastage" : "Adjust stock"}>
        <SelectField
          label="Ingredient"
          value={ingredient}
          errors={fields.ingredient}
          onChange={(e) => {
            setIngredient(e.target.value);
            setUom(ingredients.find((i) => i.public_id === e.target.value)?.base_uom ?? "");
          }}
          options={[{ value: "", label: "Choose…" }, ...ingredients.map((i) => ({ value: i.public_id, label: i.name }))]}
        />
        <div className="grid grid-cols-2 gap-3 tablet:grid-cols-3">
          {kind === "ADJUSTMENT" && (
            <SelectField
              label="Direction"
              value={direction}
              onChange={(e) => setDirection(e.target.value as Direction)}
              options={[
                { value: "OUT", label: "Less than recorded" },
                { value: "IN", label: "More than recorded" },
              ]}
            />
          )}
          <TextField label="Quantity" inputMode="decimal" value={quantity} errors={fields.quantity} onChange={(e) => setQuantity(e.target.value)} />
          <SelectField
            label="Unit"
            value={uom}
            errors={fields.uom}
            onChange={(e) => setUom(e.target.value)}
            options={choices.length ? choices.map((u) => ({ value: u, label: u })) : [{ value: "", label: "—" }]}
          />
        </div>
        {p && (
          <p data-testid="preview" className={["rounded-input px-3 py-2 text-sm", short ? "bg-red-bg text-red" : p.needs_approval ? "bg-orange-bg" : "bg-paper"].join(" ")}>
            That is <strong>{formatQty(p.base_quantity, p.base_uom)}</strong>, worth <strong>{formatINR(p.value)}</strong>. On hand:{" "}
            {formatQty(p.on_hand, p.base_uom)}.
            {short && " That is more than there is."}
            {p.needs_approval && ` Above the ${formatINR(p.limit)} limit: a manager must approve.`}
          </p>
        )}
        {shown?.error && <Notice tone="error">{shown.error}</Notice>}
        {kind === "WASTAGE" ? (
          <SelectField label="Reason" value={reason} errors={fields.reason} onChange={(e) => setReason(e.target.value)} options={WASTAGE_REASONS} />
        ) : (
          <TextField label="Reason" value={reason} maxLength={120} placeholder="Spilt while moving, miscounted delivery…" errors={fields.reason} onChange={(e) => setReason(e.target.value)} />
        )}
        <TextField label="Note" value={note} maxLength={200} errors={fields.note} onChange={(e) => setNote(e.target.value)} />
        {needsPin && <ApprovalFields permission={approveCode} outlet={outlet} value={approval} onChange={setApproval} errors={fields.pin} />}
        {error && <Notice tone="error">{error.message}</Notice>}
        {done && <Notice tone="success">{done}</Notice>}
        <Button type="submit" variant={kind === "WASTAGE" ? "danger" : "primary"} busy={busy} busyLabel="Saving…" disabled={!ready || !reason.trim() || short}>
          {kind === "WASTAGE" ? "Record wastage" : "Save adjustment"}
        </Button>
      </form>
    </PageSection>
  );
}
