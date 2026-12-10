"use client";

import { useState, type FormEvent } from "react";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/EmptyState";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { useSave } from "@/lib/data/useSave";
import {
  createChild,
  settingsPaths,
  updateChild,
  type Area,
  type Outlet,
  type Station,
  type Table,
} from "@/lib/settings/api";

/**
 * PRD SET-03: areas and tables, and the kitchen stations tickets are sent to. Nothing is
 * deleted: "Remove" deactivates, so old orders still show the table they were at.
 */
export function FloorSettings() {
  const outlets = useApiData<Page<Outlet>>(settingsPaths.outlets);
  const [chosen, setChosen] = useState<string>("");
  const active = (outlets.data?.results ?? []).filter((o) => o.is_active);
  const outlet = active.find((o) => o.public_id === chosen) ?? active[0];

  if (outlets.error && !outlets.data) return <ApiErrorState error={outlets.error} />;
  if (!outlets.data) return <p className="text-muted">Loading…</p>;
  if (!outlet) return <EmptyState title="No active outlet" description="Add or reactivate an outlet first." />;

  return (
    <>
      {active.length > 1 && (
        <div className="mb-5 max-w-xs">
          <SelectField
            label="Outlet"
            value={outlet.public_id}
            onChange={(e) => setChosen(e.target.value)}
            options={active.map((o) => ({ value: o.public_id, label: o.name }))}
          />
        </div>
      )}
      <FloorForOutlet key={outlet.public_id} outlet={outlet} />
    </>
  );
}

function FloorForOutlet({ outlet }: { outlet: Outlet }) {
  const areas = useApiData<Page<Area>>(settingsPaths.areas(outlet.public_id));
  const tables = useApiData<Page<Table>>(settingsPaths.tables(outlet.public_id));
  const stations = useApiData<Page<Station>>(settingsPaths.stations(outlet.public_id));
  const save = useSave();
  const error = areas.error ?? tables.error ?? stations.error;
  if (error && !(areas.data && tables.data && stations.data)) return <ApiErrorState error={error} />;
  const areaList = areas.data?.results ?? [];
  const areaName = new Map(areaList.map((a) => [a.public_id, a.name]));

  const remove = async (kind: "areas" | "tables" | "stations", row: { public_id: string; version: number }, label: string, reload: () => void) => {
    const done = await save.run(() => updateChild(kind, row.public_id, { is_active: false, version: row.version }), {
      success: `${label} removed.`,
      onConflict: reload,
    });
    if (done) reload();
  };

  return (
    <>
      {save.message && (
        <div className="mb-4">
          <Notice tone={save.tone}>{save.message}</Notice>
        </div>
      )}
      <PageSection title="Areas" description="Group tables by where they are (Ground floor, Terrace).">
        <ul className="mb-4 flex flex-wrap gap-2">
          {areaList.map((a) => (
            <li key={a.public_id} className="flex items-center gap-2 rounded-button border border-line px-3 py-1.5">
              {a.name}
              <button type="button" className="text-xs text-red hover:underline" onClick={() => remove("areas", a, a.name, areas.reload)}>
                Remove
              </button>
            </li>
          ))}
          {areaList.length === 0 && <li className="text-muted">No areas yet. Tables can do without one.</li>}
        </ul>
        <AddRow
          fields={[{ name: "name", label: "New area", placeholder: "Terrace" }]}
          submitLabel="Add area"
          onSubmit={(values) => createChild("areas", { outlet: outlet.public_id, name: values.name })}
          onAdded={areas.reload}
        />
      </PageSection>

      <PageSection title="Tables" description="Codes are what staff call the table (T1, R2). Each code is used once per outlet.">
        <ul className="mb-4 grid grid-cols-[repeat(auto-fill,minmax(170px,1fr))] gap-2">
          {(tables.data?.results ?? []).map((t) => (
            <li key={t.public_id} className="flex items-center justify-between rounded-button border border-line px-3 py-2">
              <span>
                <span className="font-semibold">{t.code}</span>
                <span className="text-xs text-muted">
                  {" "}
                  · {t.seats} seats{t.area ? ` · ${areaName.get(t.area) ?? ""}` : ""}
                </span>
              </span>
              <button type="button" className="text-xs text-red hover:underline" onClick={() => remove("tables", t, `Table ${t.code}`, tables.reload)}>
                Remove
              </button>
            </li>
          ))}
        </ul>
        {tables.data?.results.length === 0 && (
          <p className="mb-4 text-muted">No tables yet. Takeaway-only outlets can skip this.</p>
        )}
        <AddRow
          fields={[
            { name: "code", label: "Table code", placeholder: "T9" },
            { name: "seats", label: "Seats", placeholder: "4", inputMode: "numeric" },
          ]}
          select={{
            name: "area",
            label: "Area",
            options: [{ value: "", label: "No area" }, ...areaList.map((a) => ({ value: a.public_id, label: a.name }))],
          }}
          submitLabel="Add table"
          onSubmit={(values) =>
            createChild("tables", {
              outlet: outlet.public_id,
              code: values.code,
              seats: Number(values.seats || 4),
              area: values.area || null,
            })
          }
          onAdded={tables.reload}
        />
      </PageSection>

      <PageSection
        title="Kitchen stations"
        description="Where kitchen tickets go. Items not mapped to a station go to the default one."
      >
        <ul className="mb-4 divide-y divide-line">
          {(stations.data?.results ?? []).map((s) => (
            <li key={s.public_id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
              <span className="font-medium">
                {s.name} {s.is_default && <Badge tone="good">Default</Badge>}
              </span>
              {!s.is_default && (
                <span className="flex gap-3">
                  <button
                    type="button"
                    className="text-xs text-green hover:underline"
                    onClick={async () => {
                      const done = await save.run(
                        () => updateChild("stations", s.public_id, { is_default: true, version: s.version }),
                        { success: `${s.name} is now the default station.`, onConflict: stations.reload },
                      );
                      if (done) stations.reload();
                    }}
                  >
                    Make default
                  </button>
                  <button type="button" className="text-xs text-red hover:underline" onClick={() => remove("stations", s, s.name, stations.reload)}>
                    Remove
                  </button>
                </span>
              )}
            </li>
          ))}
        </ul>
        <AddRow
          fields={[{ name: "name", label: "New station", placeholder: "Tandoor" }]}
          submitLabel="Add station"
          onSubmit={(values) => createChild("stations", { outlet: outlet.public_id, name: values.name })}
          onAdded={stations.reload}
        />
      </PageSection>
    </>
  );
}

type FieldSpec = { name: string; label: string; placeholder?: string; inputMode?: "numeric" };

/** A one-line "add" form: a few text fields, an optional select, a button. */
function AddRow({
  fields,
  select,
  submitLabel,
  onSubmit,
  onAdded,
}: {
  fields: FieldSpec[];
  select?: { name: string; label: string; options: { value: string; label: string }[] };
  submitLabel: string;
  onSubmit: (values: Record<string, string>) => Promise<unknown>;
  onAdded: () => void;
}) {
  const save = useSave();
  const empty = Object.fromEntries([...fields.map((f) => f.name), ...(select ? [select.name] : [])].map((n) => [n, ""]));
  const [values, setValues] = useState<Record<string, string>>(empty);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const done = await save.run(() => onSubmit(values));
    if (done) {
      setValues(empty);
      onAdded();
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3 border-t border-line pt-4">
      {fields.map((f) => (
        <div key={f.name} className="w-full min-w-[130px] flex-1 tablet:max-w-44">
          <TextField
            label={f.label}
            placeholder={f.placeholder}
            inputMode={f.inputMode}
            value={values[f.name]}
            onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
            errors={save.fieldErrors[f.name]}
          />
        </div>
      ))}
      {select && (
        <div className="w-full min-w-[150px] flex-1 tablet:max-w-48">
          <SelectField
            label={select.label}
            value={values[select.name]}
            onChange={(e) => setValues((v) => ({ ...v, [select.name]: e.target.value }))}
            options={select.options}
            errors={save.fieldErrors[select.name]}
          />
        </div>
      )}
      <Button type="submit" block={false} variant="secondary" busy={save.busy} disabled={!values[fields[0]?.name ?? ""]}>
        {submitLabel}
      </Button>
      {save.message && save.tone !== "success" && (
        <p role="alert" className="w-full text-xs text-red">
          {save.message}
        </p>
      )}
    </form>
  );
}
