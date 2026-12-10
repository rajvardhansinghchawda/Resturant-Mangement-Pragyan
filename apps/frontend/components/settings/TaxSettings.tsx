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
import { formatDate } from "@/lib/format/date";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { useSave } from "@/lib/data/useSave";
import {
  REGISTRATION_LABELS,
  createTaxCategory,
  createTaxConfiguration,
  createTaxRate,
  setTaxVerified,
  settingsPaths,
  type Outlet,
  type Profile,
  type RegistrationType,
  type TaxCategory,
  type TaxConfiguration,
} from "@/lib/settings/api";

const pct = (value: string) => `${Number(value)}%`;

function period(from: string, to: string | null | undefined): string {
  return to ? `${formatDate(from)} to ${formatDate(to)}` : `from ${formatDate(from)}`;
}

/**
 * PRD SET-04 / build plan §7. GST set-up, honestly labelled: the rates the system starts
 * with are templates, and go-live waits until an owner ticks "verified". Any change
 * unticks it again (the server does that).
 */
export function TaxSettings() {
  const profile = useApiData<Profile>(settingsPaths.profile);
  const configs = useApiData<Page<TaxConfiguration>>(settingsPaths.taxConfigurations);
  const categories = useApiData<Page<TaxCategory>>(settingsPaths.taxCategories);
  const outlets = useApiData<Page<Outlet>>(settingsPaths.outlets);
  const save = useSave();
  const reloadAll = () => {
    profile.reload();
    configs.reload();
    categories.reload();
  };

  const error = profile.error ?? configs.error ?? categories.error;
  if (error && !(profile.data && configs.data && categories.data)) return <ApiErrorState error={error} />;
  if (!profile.data || !configs.data || !categories.data) return <p className="text-muted">Loading…</p>;
  const outletName = new Map((outlets.data?.results ?? []).map((o) => [o.public_id, o.name]));
  const verified = profile.data.tax_verified;

  return (
    <>
      <PageSection title="Verification" description="Rates here decide what every bill charges. Have your accountant check them.">
        <Notice tone={verified ? "success" : "warning"}>
          {verified
            ? `Tax setup verified on ${formatDate(profile.data.tax_verified_at ?? "")}. Changing anything below unticks this.`
            : "Not verified yet. The rates below include templates; go-live is blocked until someone confirms them."}
        </Notice>
        <div className="mt-4">
          <Button
            block={false}
            variant={verified ? "secondary" : "primary"}
            busy={save.busy}
            onClick={async () => {
              if (await save.run(() => setTaxVerified(!verified))) profile.reload();
            }}
          >
            {verified ? "Untick 'verified'" : "Tax setup verified with my accountant"}
          </Button>
        </div>
      </PageSection>

      <PageSection title="GST registration" description="For the business, with optional periods for single outlets. Periods can't overlap.">
        <ul className="mb-4 divide-y divide-line">
          {configs.data.results.map((c) => (
            <li key={c.public_id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
              <span>
                <span className="font-medium">{c.outlet ? outletName.get(c.outlet) ?? "Outlet" : "Whole business"}</span>
                <span className="text-muted"> · {REGISTRATION_LABELS[c.registration_type]}</span>
                <span className="block text-xs text-muted">
                  {period(c.effective_from, c.effective_to)} · prices {c.prices_include_tax ? "include" : "exclude"} tax · bill
                  title “{c.document_title}”
                </span>
              </span>
            </li>
          ))}
        </ul>
        <AddConfiguration outlets={(outlets.data?.results ?? []).filter((o) => o.is_active)} onAdded={reloadAll} />
      </PageSection>

      <PageSection title="Tax categories and rates" description="Every menu item has a tax category. A new rate applies to bills from its start date.">
        <ul className="space-y-4">
          {categories.data.results.map((category) => (
            <CategoryRow key={category.public_id} category={category} onChanged={reloadAll} />
          ))}
        </ul>
        <AddCategory onAdded={reloadAll} />
      </PageSection>
      {save.message && <Notice tone={save.tone}>{save.message}</Notice>}
    </>
  );
}

function CategoryRow({ category, onChanged }: { category: TaxCategory; onChanged: () => void }) {
  const [adding, setAdding] = useState(false);
  const rate = category.current_rate;
  return (
    <li className="rounded-card border border-line p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="font-medium">
            {category.name} {category.is_template && <Badge tone="warn">Template</Badge>}{" "}
            {!category.is_active && <Badge>Inactive</Badge>}
          </p>
          <p className="text-xs text-muted">
            {category.hsn_sac ? `HSN/SAC ${category.hsn_sac}` : "No HSN/SAC"}
            {category.template_note && ` · ${category.template_note}`}
          </p>
        </div>
        <p className="text-right">
          {rate ? (
            <>
              <span className="font-semibold">{pct(String(Number(rate.cgst) + Number(rate.sgst)))}</span>
              <span className="block text-xs text-muted">
                CGST {pct(rate.cgst)} + SGST {pct(rate.sgst)}
                {Number(rate.cess) > 0 && ` + cess ${pct(rate.cess)}`}
              </span>
            </>
          ) : (
            <Badge tone="bad">No rate today</Badge>
          )}
        </p>
      </div>
      {category.rates.length > 0 && (
        <ul className="mt-3 space-y-1 text-xs text-muted">
          {category.rates.map((r) => (
            <li key={r.public_id}>
              {period(r.effective_from, r.effective_to)}: CGST {pct(r.cgst)}, SGST {pct(r.sgst)}, IGST {pct(r.igst)}
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3">
        {adding ? (
          <AddRate category={category} onDone={() => { setAdding(false); onChanged(); }} />
        ) : (
          <button type="button" className="text-sm font-medium text-green hover:underline" onClick={() => setAdding(true)}>
            Add a rate change
          </button>
        )}
      </div>
    </li>
  );
}

function AddRate({ category, onDone }: { category: TaxCategory; onDone: () => void }) {
  const save = useSave();
  const [v, setV] = useState({ cgst: "", sgst: "", igst: "", cess: "0", effective_from: "", close_previous: true });

  async function submit(event: FormEvent) {
    event.preventDefault();
    const done = await save.run(() => createTaxRate(category.public_id, v));
    if (done) onDone();
  }

  const field = (key: "cgst" | "sgst" | "igst" | "cess", label: string) => (
    <div className="w-28">
      <TextField label={label} inputMode="decimal" value={v[key]} onChange={(e) => setV((s) => ({ ...s, [key]: e.target.value }))} errors={save.fieldErrors[key]} />
    </div>
  );

  return (
    <form onSubmit={submit} className="space-y-3 rounded-card bg-paper p-3">
      <div className="flex flex-wrap items-end gap-3">
        {field("cgst", "CGST %")}
        {field("sgst", "SGST %")}
        {field("igst", "IGST %")}
        {field("cess", "Cess %")}
        <div className="w-44">
          <TextField label="From" type="date" value={v.effective_from} onChange={(e) => setV((s) => ({ ...s, effective_from: e.target.value }))} errors={save.fieldErrors.effective_from} />
        </div>
      </div>
      <Toggle
        label="End the current rate the day before"
        checked={v.close_previous}
        onChange={(c) => setV((s) => ({ ...s, close_previous: c }))}
      />
      {save.message && <Notice tone={save.tone}>{save.message}</Notice>}
      <div className="flex gap-3">
        <Button type="submit" block={false} busy={save.busy}>
          Save rate
        </Button>
        <Button block={false} variant="secondary" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function AddCategory({ onAdded }: { onAdded: () => void }) {
  const save = useSave();
  const [name, setName] = useState("");
  const [hsn, setHsn] = useState("");
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (await save.run(() => createTaxCategory({ name, hsn_sac: hsn }), { success: `Added ${name}. Now add its rate.` })) {
      setName("");
      setHsn("");
      onAdded();
    }
  }
  return (
    <form onSubmit={submit} className="mt-5 flex flex-wrap items-end gap-3 border-t border-line pt-4">
      <div className="w-64">
        <TextField label="New tax category" value={name} onChange={(e) => setName(e.target.value)} errors={save.fieldErrors.name} />
      </div>
      <div className="w-36">
        <TextField label="HSN/SAC" value={hsn} onChange={(e) => setHsn(e.target.value)} errors={save.fieldErrors.hsn_sac} inputMode="numeric" />
      </div>
      <Button type="submit" block={false} variant="secondary" busy={save.busy} disabled={!name}>
        Add category
      </Button>
      {save.message && (
        <div className="w-full">
          <Notice tone={save.tone}>{save.message}</Notice>
        </div>
      )}
    </form>
  );
}

function AddConfiguration({ outlets, onAdded }: { outlets: Outlet[]; onAdded: () => void }) {
  const save = useSave();
  const [v, setV] = useState({
    outlet: "",
    registration_type: "REGULAR" as RegistrationType,
    prices_include_tax: false,
    effective_from: "",
    close_previous: true,
  });
  async function submit(event: FormEvent) {
    event.preventDefault();
    const done = await save.run(() => createTaxConfiguration({ ...v, outlet: v.outlet || null }), {
      success: "Registration period added.",
    });
    if (done) onAdded();
  }
  return (
    <form onSubmit={submit} className="space-y-3 border-t border-line pt-4">
      <p className="font-medium">Change registration from a date</p>
      <div className="grid gap-3 tablet:grid-cols-2 desktop:grid-cols-3">
        <SelectField
          label="For"
          value={v.outlet}
          onChange={(e) => setV((s) => ({ ...s, outlet: e.target.value }))}
          options={[{ value: "", label: "Whole business" }, ...outlets.map((o) => ({ value: o.public_id, label: o.name }))]}
        />
        <SelectField
          label="Registration"
          value={v.registration_type}
          onChange={(e) => setV((s) => ({ ...s, registration_type: e.target.value as RegistrationType }))}
          options={Object.entries(REGISTRATION_LABELS).map(([value, label]) => ({ value, label }))}
        />
        <TextField label="From" type="date" value={v.effective_from} onChange={(e) => setV((s) => ({ ...s, effective_from: e.target.value }))} errors={save.fieldErrors.effective_from} />
      </div>
      <div className="flex flex-wrap gap-6">
        <Toggle label="Menu prices include tax" checked={v.prices_include_tax} onChange={(c) => setV((s) => ({ ...s, prices_include_tax: c }))} />
        <Toggle label="End the current period the day before" checked={v.close_previous} onChange={(c) => setV((s) => ({ ...s, close_previous: c }))} />
      </div>
      {save.message && <Notice tone={save.tone}>{save.message}</Notice>}
      <Button type="submit" block={false} variant="secondary" busy={save.busy} disabled={!v.effective_from}>
        Add period
      </Button>
    </form>
  );
}
