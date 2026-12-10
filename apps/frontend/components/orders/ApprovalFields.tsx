"use client";

import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { useApiData, type Page } from "@/lib/data/useApiData";
import { orderPaths, type Approval, type Approver } from "@/lib/orders/api";

/**
 * "A manager must approve this": pick who approves and type their PIN on this device
 * (build plan §3 approval flow). The PIN is sent once with the action and never stored.
 */
export function ApprovalFields({
  permission,
  outlet,
  value,
  onChange,
  errors = [],
}: {
  permission: string;
  outlet: string;
  value: Approval;
  onChange: (value: Approval) => void;
  errors?: string[];
}) {
  const approvers = useApiData<Page<Approver>>(orderPaths.approvers(permission, outlet));
  const list = approvers.data?.results ?? [];
  if (approvers.data && list.length === 0) {
    return (
      <p className="rounded-card border border-orange/40 bg-orange-bg px-4 py-3">
        Nobody who can approve this has set an approval PIN yet. An owner or manager can set one under their
        profile.
      </p>
    );
  }
  const approver = value.approver_id || list[0]?.public_id || "";
  return (
    <fieldset className="grid gap-3 rounded-card border border-line p-4">
      <legend className="px-1 font-semibold">Manager approval</legend>
      <SelectField
        label="Approved by"
        value={approver}
        onChange={(e) => onChange({ ...value, approver_id: e.target.value })}
        options={list.map((a) => ({ value: a.public_id, label: `${a.full_name} (${a.role.toLowerCase()})` }))}
      />
      <TextField
        label="Their PIN"
        type="password"
        inputMode="numeric"
        autoComplete="off"
        maxLength={6}
        value={value.pin}
        errors={errors}
        onChange={(e) => onChange({ approver_id: approver, pin: e.target.value.replace(/\D/g, "") })}
      />
    </fieldset>
  );
}
