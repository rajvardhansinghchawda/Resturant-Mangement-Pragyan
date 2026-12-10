"use client";

import { useState, type FormEvent } from "react";
import { useSession } from "@/components/session/SessionProvider";
import { ApiErrorState } from "@/components/ui/ApiErrorState";
import { Button } from "@/components/ui/Button";
import { Notice } from "@/components/ui/Notice";
import { PageSection } from "@/components/ui/PageSection";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { useApiData } from "@/lib/data/useApiData";
import { useSave, type SaveState } from "@/lib/data/useSave";
import { STATES } from "@/lib/india";
import { settingsPaths, updateProfile, type Profile } from "@/lib/settings/api";

const FIELDS = [
  "brand_name",
  "legal_name",
  "gstin",
  "state_code",
  "fssai_no",
  "address",
  "city",
  "pincode",
  "phone",
  "email",
  "brand_color",
  "logo_url",
] as const;
type Field = (typeof FIELDS)[number];
type Values = Record<Field, string>;

/** PRD SET-01: who the business is, as printed on every bill. */
export function ProfileSettings() {
  const { data, error, reload } = useApiData<Profile>(settingsPaths.profile);
  // Kept here, not in the form: the form remounts after a save and the message must stay.
  const save = useSave();
  if (error && !data) return <ApiErrorState error={error} />;
  if (!data) return <p className="text-muted">Loading…</p>;
  // A new version (after a save or a reload) resets the form to what the server has.
  return <ProfileForm key={data.version} profile={data} onSaved={reload} save={save} />;
}

export function ProfileForm({
  profile,
  onSaved,
  save,
}: {
  profile: Profile;
  onSaved: () => void;
  save: SaveState;
}) {
  const { refresh } = useSession();
  const [values, setValues] = useState<Values>(
    () => Object.fromEntries(FIELDS.map((f) => [f, String(profile[f] ?? "")])) as Values,
  );
  const placeholders = new Set(profile.placeholder_fields as string[]);

  const set = (field: Field) => (e: { target: { value: string } }) =>
    setValues((v) => ({ ...v, [field]: e.target.value }));

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const changed = Object.fromEntries(FIELDS.filter((f) => values[f] !== String(profile[f] ?? "")).map((f) => [f, values[f]]));
    const result = await save.run(() => updateProfile({ ...changed, version: profile.version }), {
      success: "Business profile saved.",
      onConflict: onSaved,
    });
    if (result) {
      onSaved();
      void refresh();
    }
  }

  const field = (name: Field, label: string, extra: Record<string, unknown> = {}) => (
    <TextField
      label={label}
      value={values[name]}
      onChange={set(name)}
      errors={save.fieldErrors[name]}
      hint={placeholders.has(name) ? "Sample value from the demo set-up: replace it with the real one." : undefined}
      {...extra}
    />
  );

  return (
    <form onSubmit={onSubmit} noValidate>
      {placeholders.size > 0 && (
        <div className="mb-5">
          <Notice tone="warning">
            Some details are sample values ({[...placeholders].join(", ").replaceAll("_", " ")}). Bills must show
            your real details, so go-live stays blocked until they are replaced.
          </Notice>
        </div>
      )}
      <PageSection title="Business" description="Printed at the top of every bill.">
        <div className="grid gap-4 tablet:grid-cols-2">
          {field("brand_name", "Brand name", { placeholder: "Desi Rasoi" })}
          {field("legal_name", "Legal name (as registered)")}
          {field("phone", "Phone")}
          {field("email", "Email", { type: "email" })}
        </div>
      </PageSection>
      <PageSection title="GST and licences" description="The GSTIN's first two digits must match the state.">
        <div className="grid gap-4 tablet:grid-cols-2">
          {field("gstin", "GSTIN", { maxLength: 15, autoCapitalize: "characters", placeholder: "23ABCDE1234F1Z5" })}
          <SelectField
            label="State"
            value={values.state_code}
            onChange={set("state_code")}
            errors={save.fieldErrors.state_code}
            options={[{ value: "", label: "Choose…" }, ...STATES.map(([code, name]) => ({ value: code, label: `${code} · ${name}` }))]}
          />
          {field("fssai_no", "FSSAI licence number", { inputMode: "numeric", maxLength: 14 })}
        </div>
      </PageSection>
      <PageSection title="Address">
        <div className="grid gap-4 tablet:grid-cols-2">
          {field("address", "Address")}
          {field("city", "City")}
          {field("pincode", "PIN code", { inputMode: "numeric", maxLength: 6 })}
        </div>
      </PageSection>
      <PageSection title="Look" description="Shown on the sign-in page and in the app.">
        <div className="grid gap-4 tablet:grid-cols-2">
          {field("brand_color", "Brand colour", { placeholder: "#B5452C" })}
          {field("logo_url", "Logo URL", { type: "url" })}
        </div>
      </PageSection>
      {save.message && (
        <div className="mb-4">
          <Notice tone={save.tone}>{save.message}</Notice>
        </div>
      )}
      <Button type="submit" block={false} busy={save.busy} busyLabel="Saving…">
        Save profile
      </Button>
    </form>
  );
}
