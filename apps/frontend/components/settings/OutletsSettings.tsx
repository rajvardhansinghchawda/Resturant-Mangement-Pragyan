"use client";

import { useState, type FormEvent } from "react";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { Toggle } from "@/components/ui/Toggle";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { useSave, type SaveState } from "@/lib/data/useSave";
import { STATES } from "@/lib/india";
import {
  createOutlet,
  settingsPaths,
  updateOutlet,
  updateOutletSettings,
  type Outlet,
  type OutletSettings,
  type OutletUpdate,
  type TaxCategory,
} from "@/lib/settings/api";

/** PRD SET-02 and SET-05/06: outlets, and the settings each one has. */
export function OutletsSettings() {
  const outlets = useApiData<Page<Outlet>>(settingsPaths.outlets);
  const [chosen, setChosen] = useState<string | null>(null);
  const list = outlets.data?.results ?? [];
  const selected = list.find((o) => o.public_id === chosen) ?? list[0];

  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;

  return (
    <>
      <PageSection title="Outlets" description="Each branch has its own tables, kitchen stations, invoice numbers and settings.">
        <ul className="divide-y divide-line">
          {list.map((o) => (
            <li key={o.public_id} className="flex flex-wrap items-center justify-between gap-3 py-3">
              <div>
                <p className="font-medium">
                  {o.name} <span className="text-muted">· {o.code}</span>
                </p>
                <p className="text-xs text-muted">{[o.address, o.city].filter(Boolean).join(", ") || "No address yet"}</p>
              </div>
              <div className="flex items-center gap-3">
                {o.is_active ? <Badge tone="good">Active</Badge> : <Badge>Inactive</Badge>}
                <Button
                  block={false}
                  variant={selected?.public_id === o.public_id ? "primary" : "secondary"}
                  onClick={() => setChosen(o.public_id)}
                  aria-pressed={selected?.public_id === o.public_id}
                >
                  {selected?.public_id === o.public_id ? "Editing" : "Edit"}
                </Button>
              </div>
            </li>
          ))}
        </ul>
        <AddOutlet onAdded={(id) => {
          outlets.reload();
          setChosen(id);
        }} />
      </PageSection>
      {selected && (
        <>
          <OutletDetails key={`${selected.public_id}:${selected.version}`} outlet={selected} onSaved={outlets.reload} />
          <OutletSettingsSection key={`settings:${selected.public_id}`} outlet={selected} />
        </>
      )}
    </>
  );
}

function AddOutlet({ onAdded }: { onAdded: (id: string) => void }) {
  const save = useSave();
  const [code, setCode] = useState("");
  const [name, setName] = useState("");

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const outlet = await save.run(() => createOutlet({ code, name }), { success: `Outlet ${name} added.` });
    if (outlet) {
      setCode("");
      setName("");
      onAdded(outlet.public_id);
    }
  }

  return (
    <form onSubmit={onSubmit} className="mt-4 grid items-end gap-3 border-t border-line pt-4 min-[520px]:grid-cols-[140px_1fr_auto]">
      <TextField label="Code" value={code} onChange={(e) => setCode(e.target.value)} errors={save.fieldErrors.code} placeholder="NAP" maxLength={20} />
      <TextField label="New outlet name" value={name} onChange={(e) => setName(e.target.value)} errors={save.fieldErrors.name} placeholder="Napier Town" />
      <Button type="submit" block={false} busy={save.busy} disabled={!code || !name}>
        Add outlet
      </Button>
      {save.message && (
        <div className="tablet:col-span-3">
          <Notice tone={save.tone}>{save.message}</Notice>
        </div>
      )}
    </form>
  );
}

function OutletDetails({ outlet, onSaved }: { outlet: Outlet; onSaved: () => void }) {
  const save = useSave();
  const [v, setV] = useState({
    name: outlet.name,
    address: outlet.address ?? "",
    city: outlet.city ?? "",
    state_code: outlet.state_code ?? "",
    pincode: outlet.pincode ?? "",
    gstin: outlet.gstin ?? "",
    phone: outlet.phone ?? "",
    business_day_cutoff: (outlet.business_day_cutoff ?? "04:00").slice(0, 5),
  });
  const [warnings, setWarnings] = useState<string[]>([]);
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV((s) => ({ ...s, [k]: e.target.value }));

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const result = await save.run(() => updateOutlet(outlet.public_id, { ...v, state_code: v.state_code as OutletUpdate["state_code"], version: outlet.version }), {
      success: "Outlet saved.",
      onConflict: onSaved,
    });
    if (result) {
      setWarnings(result.warnings);
      onSaved();
    }
  }

  async function toggleActive() {
    const result = await save.run(
      () => updateOutlet(outlet.public_id, { is_active: !outlet.is_active, version: outlet.version }),
      { success: outlet.is_active ? "Outlet deactivated." : "Outlet reactivated.", onConflict: onSaved },
    );
    if (result) onSaved();
  }

  return (
    <form onSubmit={onSubmit} noValidate>
      <PageSection
        title={`${outlet.name}: details`}
        description="An outlet GSTIN is only needed if this branch is registered separately; otherwise the business GSTIN is used."
        actions={
          <Button block={false} variant={outlet.is_active ? "danger" : "secondary"} onClick={toggleActive} busy={save.busy}>
            {outlet.is_active ? "Deactivate outlet" : "Reactivate outlet"}
          </Button>
        }
      >
        <div className="grid gap-4 tablet:grid-cols-2">
          <TextField label="Name" value={v.name} onChange={set("name")} errors={save.fieldErrors.name} />
          <TextField label="Phone" value={v.phone} onChange={set("phone")} errors={save.fieldErrors.phone} />
          <TextField label="Address" value={v.address} onChange={set("address")} errors={save.fieldErrors.address} />
          <TextField label="City" value={v.city} onChange={set("city")} errors={save.fieldErrors.city} />
          <SelectField
            label="State"
            value={v.state_code}
            onChange={set("state_code")}
            errors={save.fieldErrors.state_code}
            options={[{ value: "", label: "Choose…" }, ...STATES.map(([c, n]) => ({ value: c, label: `${c} · ${n}` }))]}
          />
          <TextField label="PIN code" value={v.pincode} onChange={set("pincode")} errors={save.fieldErrors.pincode} inputMode="numeric" maxLength={6} />
          <TextField label="Outlet GSTIN (optional)" value={v.gstin} onChange={set("gstin")} errors={save.fieldErrors.gstin} maxLength={15} />
          <TextField
            label="Business day ends at"
            type="time"
            value={v.business_day_cutoff}
            onChange={set("business_day_cutoff")}
            errors={save.fieldErrors.business_day_cutoff}
            hint="Bills before this time count for the previous day (default 04:00)."
          />
        </div>
        {warnings.map((w) => (
          <div key={w} className="mt-4">
            <Notice tone="warning">{w}</Notice>
          </div>
        ))}
        {save.message && (
          <div className="mt-4">
            <Notice tone={save.tone}>{save.message}</Notice>
          </div>
        )}
        <div className="mt-4">
          <Button type="submit" block={false} busy={save.busy} busyLabel="Saving…">
            Save details
          </Button>
        </div>
      </PageSection>
    </form>
  );
}

function OutletSettingsSection({ outlet }: { outlet: Outlet }) {
  const settings = useApiData<OutletSettings>(settingsPaths.outletSettings(outlet.public_id));
  const taxes = useApiData<Page<TaxCategory>>(settingsPaths.taxCategories);
  const save = useSave();
  if (settings.error && !settings.data) return <ApiErrorState error={settings.error} />;
  if (!settings.data) return <p className="text-muted">Loading settings…</p>;
  return (
    <OutletSettingsForm
      key={settings.data.version}
      outlet={outlet}
      settings={settings.data}
      taxCategories={(taxes.data?.results ?? []).filter((t) => t.is_active)}
      save={save}
      onSaved={settings.reload}
    />
  );
}

const PAYMENT_METHODS = [
  ["CASH", "Cash"],
  ["UPI", "UPI"],
  ["CARD", "Card"],
  ["OTHER", "Other"],
] as const;

type SettingsValues = Omit<OutletSettings, "outlet" | "updated_at" | "version">;

export function OutletSettingsForm({
  outlet,
  settings,
  taxCategories,
  save,
  onSaved,
}: {
  outlet: Outlet;
  settings: OutletSettings;
  taxCategories: TaxCategory[];
  save: SaveState;
  onSaved: () => void;
}) {
  const [v, setV] = useState<SettingsValues>(() => {
    const values: Record<string, unknown> = { ...settings };
    delete values.outlet;
    delete values.updated_at;
    delete values.version;
    return values as unknown as SettingsValues;
  });
  const set = <K extends keyof SettingsValues>(key: K, value: SettingsValues[K]) => setV((s) => ({ ...s, [key]: value }));
  const text = (key: keyof SettingsValues) => (e: { target: { value: string } }) => set(key, e.target.value as never);
  const num = (key: keyof SettingsValues) => (e: { target: { value: string } }) => set(key, Number(e.target.value) as never);
  const err = (key: string) => save.fieldErrors[key];

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const result = await save.run(
      () => updateOutletSettings(outlet.public_id, { ...v, version: settings.version } as never),
      { success: `Settings for ${outlet.name} saved.`, onConflict: onSaved },
    );
    if (result) onSaved();
  }

  return (
    <form onSubmit={onSubmit} noValidate>
      <PageSection title={`${outlet.name}: billing`} description="How bills are rounded, service charge, and what the bill footer says.">
        <div className="grid gap-4 tablet:grid-cols-2">
          <SelectField
            label="Round the bill total"
            value={v.rounding}
            onChange={text("rounding")}
            errors={err("rounding")}
            options={[
              { value: "1.00", label: "To the nearest rupee" },
              { value: "0.50", label: "To the nearest 50 paise" },
              { value: "NONE", label: "Don't round" },
            ]}
          />
          <TextField label="Bill footer text" value={v.invoice_footer_text} onChange={text("invoice_footer_text")} errors={err("invoice_footer_text")} placeholder="Thank you! Visit again." />
        </div>
        <div className="mt-5 space-y-3">
          <Toggle label="Charge a service charge" checked={v.service_charge_enabled} onChange={(c) => set("service_charge_enabled", c)} />
          {v.service_charge_enabled && (
            <div className="grid gap-4 pl-4 tablet:grid-cols-2 tablet:pl-7">
              <TextField label="Service charge %" inputMode="decimal" value={v.service_charge_pct} onChange={text("service_charge_pct")} errors={err("service_charge_pct")} />
              <SelectField
                label="Taxed as"
                value={v.service_charge_tax_category ?? ""}
                onChange={(e) => set("service_charge_tax_category", e.target.value || null)}
                errors={err("service_charge_tax_category")}
                options={[{ value: "", label: "Same as food (default)" }, ...taxCategories.map((t) => ({ value: t.public_id, label: t.name }))]}
              />
              <Toggle
                label="Guest may ask to remove it"
                checked={v.service_charge_removable}
                onChange={(c) => set("service_charge_removable", c)}
                hint="Service charge is voluntary in India; keep this on unless your accountant says otherwise."
              />
            </div>
          )}
        </div>
        <fieldset className="mt-5">
          <legend className="mb-2 font-medium">Payment methods accepted</legend>
          <div className="flex flex-wrap gap-5">
            {PAYMENT_METHODS.map(([code, label]) => (
              <Toggle
                key={code}
                label={label}
                checked={v.payment_methods.includes(code)}
                onChange={(on) =>
                  set("payment_methods", on ? [...v.payment_methods, code] : v.payment_methods.filter((m) => m !== code))
                }
              />
            ))}
          </div>
          {err("payment_methods") && <p className="mt-1 text-xs text-red">{err("payment_methods")?.join(" ")}</p>}
        </fieldset>
      </PageSection>

      <PageSection title={`${outlet.name}: staff limits and approvals`} description="Above these limits a manager approves with their PIN.">
        <div className="grid gap-4 tablet:grid-cols-2 desktop:grid-cols-3">
          <TextField label="Cashier discount limit %" inputMode="decimal" value={v.cashier_discount_limit_pct} onChange={text("cashier_discount_limit_pct")} errors={err("cashier_discount_limit_pct")} />
          <TextField label="Manager discount limit %" inputMode="decimal" value={v.manager_discount_limit_pct} onChange={text("manager_discount_limit_pct")} errors={err("manager_discount_limit_pct")} />
          <TextField label="Cashier can cancel within (minutes)" type="number" min={0} value={v.cashier_cancel_window_min} onChange={num("cashier_cancel_window_min")} errors={err("cashier_cancel_window_min")} />
          <TextField label="Wastage approval above ₹" inputMode="decimal" value={v.wastage_approval_value} onChange={text("wastage_approval_value")} errors={err("wastage_approval_value")} />
          <TextField label="Stock adjustment approval above ₹" inputMode="decimal" value={v.adjustment_approval_value} onChange={text("adjustment_approval_value")} errors={err("adjustment_approval_value")} />
          <TextField label="Cash difference approval above ₹" inputMode="decimal" value={v.cash_variance_approval} onChange={text("cash_variance_approval")} errors={err("cash_variance_approval")} />
        </div>
      </PageSection>

      <PageSection title={`${outlet.name}: kitchen and stock`}>
        <div className="grid gap-4 tablet:grid-cols-2 desktop:grid-cols-3">
          <TextField label="Ticket turns amber after (min)" type="number" min={1} value={v.kot_age_amber_min} onChange={num("kot_age_amber_min")} errors={err("kot_age_amber_min")} />
          <TextField label="Ticket turns red after (min)" type="number" min={1} value={v.kot_age_red_min} onChange={num("kot_age_red_min")} errors={err("kot_age_red_min")} />
          <TextField label="Low-stock summary at" type="time" value={v.low_stock_digest_time.slice(0, 5)} onChange={text("low_stock_digest_time")} errors={err("low_stock_digest_time")} />
          <SelectField
            label="Use up stock when"
            value={v.consumption_trigger}
            onChange={text("consumption_trigger")}
            options={[
              { value: "PLACED", label: "The order is sent to the kitchen" },
              { value: "READY", label: "The kitchen marks it ready" },
            ]}
          />
          <SelectField
            label="If stock would go below zero"
            value={v.negative_stock_policy}
            onChange={text("negative_stock_policy")}
            options={[
              { value: "ALLOW_WITH_ALERT", label: "Allow the sale and alert" },
              { value: "ALLOW", label: "Allow quietly" },
              { value: "BLOCK", label: "Block the sale" },
            ]}
          />
        </div>
        <div className="mt-5 flex flex-wrap gap-6">
          <Toggle label="Kitchen display screen" checked={v.kitchen_display_enabled} onChange={(c) => set("kitchen_display_enabled", c)} />
          <Toggle label="Print kitchen tickets automatically" checked={v.auto_print_kot} onChange={(c) => set("auto_print_kot", c)} />
          <Toggle label="Print bills automatically" checked={v.auto_print_bill} onChange={(c) => set("auto_print_bill", c)} />
        </div>
      </PageSection>

      {save.message && (
        <div className="mb-4">
          <Notice tone={save.tone}>{save.message}</Notice>
        </div>
      )}
      <Button type="submit" block={false} busy={save.busy} busyLabel="Saving…">
        Save settings for {outlet.name}
      </Button>
    </form>
  );
}
