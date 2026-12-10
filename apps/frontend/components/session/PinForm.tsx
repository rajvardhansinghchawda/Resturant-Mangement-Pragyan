"use client";

import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Notice } from "@/components/ui/Notice";
import { TextField } from "@/components/ui/TextField";
import { apiFetch } from "@/lib/api/client";
import { useSave } from "@/lib/data/useSave";
import { useSession } from "./SessionProvider";

/**
 * Set or change your approval PIN (build plan §3 "Manager PIN rules", ADR 0009): 4-6
 * digits, confirmed with your password. Managers need one before they can approve a void
 * or a cancellation on a cashier's device.
 */
export function PinForm() {
  const session = useSession();
  const save = useSave();
  const [password, setPassword] = useState("");
  const [pin, setPin] = useState("");
  const [again, setAgain] = useState("");
  const mismatch = again.length > 0 && pin !== again;

  return (
    <Card className="max-w-lg">
      <h2 className="text-base font-semibold">Approval PIN</h2>
      <p className="mt-1 text-muted">
        {session.me.has_pin
          ? "You have a PIN. Set a new one here; the old one stops working at once."
          : "You haven't set a PIN yet. Managers need one to approve voids and cancellations on another device."}
      </p>
      <form
        className="mt-4 grid gap-3"
        onSubmit={async (e) => {
          e.preventDefault();
          if (mismatch) return;
          const done = await save.run(
            () => apiFetch<void>("/auth/pin", { method: "PUT", body: { current_password: password, pin } }).then(() => true),
            { success: "PIN saved." },
          );
          if (done) {
            setPassword("");
            setPin("");
            setAgain("");
            await session.refresh();
          }
        }}
      >
        <TextField label="Your password" type="password" autoComplete="current-password" required value={password} errors={save.fieldErrors.current_password} onChange={(e) => setPassword(e.target.value)} />
        <TextField label="New PIN (4 to 6 digits)" type="password" inputMode="numeric" autoComplete="off" required minLength={4} maxLength={6} value={pin} errors={save.fieldErrors.pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))} />
        <TextField label="The same PIN again" type="password" inputMode="numeric" autoComplete="off" required maxLength={6} value={again} errors={mismatch ? ["The two PINs differ."] : []} onChange={(e) => setAgain(e.target.value.replace(/\D/g, ""))} />
        {save.message && <Notice tone={save.tone}>{save.message}</Notice>}
        <Button type="submit" busy={save.busy} busyLabel="Saving…" disabled={mismatch || pin.length < 4}>
          Save PIN
        </Button>
      </form>
    </Card>
  );
}
