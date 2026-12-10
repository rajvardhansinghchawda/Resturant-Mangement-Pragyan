"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { isApiError, type ApiError } from "@/lib/api/errors";
import { confirmPasswordReset } from "@/lib/auth/api";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { FormError } from "./FormError";

/**
 * Set a new password from an emailed link: ?uid=<user public id>&token=<one-time token>.
 * Used both for "forgot password" and for a new member's first password (invite email).
 * The link works once, for 30 minutes (T10); setting the password ends every other
 * session of this user.
 */
export function ResetPasswordForm() {
  const params = useSearchParams();
  const uid = params.get("uid") ?? "";
  const token = params.get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [mismatch, setMismatch] = useState(false);

  if (!uid || !token) return <BadLink />;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (password !== confirm) {
      setMismatch(true);
      return;
    }
    setMismatch(false);
    setBusy(true);
    setError(null);
    try {
      await confirmPasswordReset(uid, token, password);
      setDone(true);
    } catch (err) {
      if (!isApiError(err)) throw err;
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <div className="space-y-4" role="status">
        <p>Your password is set. Sign in with it now.</p>
        <Link href="/login" className="block rounded-button bg-green px-4 py-2.5 text-center font-semibold text-white">
          Sign in
        </Link>
      </div>
    );
  }
  const fieldErrors = error?.fieldErrors ?? {};
  if (fieldErrors["token"] || fieldErrors["uid"]) return <BadLink />;

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
      <FormError error={error} />
      <TextField
        label="New password"
        type="password"
        name="new-password"
        autoComplete="new-password"
        autoFocus
        required
        hint="At least 10 characters. Avoid common passwords."
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        errors={fieldErrors["new_password"]}
      />
      <TextField
        label="Type it again"
        type="password"
        name="confirm-password"
        autoComplete="new-password"
        required
        value={confirm}
        onChange={(e) => setConfirm(e.target.value)}
        errors={mismatch ? ["The two passwords are different."] : []}
      />
      <Button type="submit" busy={busy} busyLabel="Saving…">
        Set password
      </Button>
    </form>
  );
}

function BadLink() {
  return (
    <div className="space-y-4" role="alert">
      <p>This link has expired or was already used. Links work once, for 30 minutes.</p>
      <Link href="/forgot-password" className="flex min-h-(--target-size) items-center justify-center text-green hover:underline">
        Get a new link
      </Link>
    </div>
  );
}
