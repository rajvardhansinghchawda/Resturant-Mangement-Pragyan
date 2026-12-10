"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { isApiError, type ApiError } from "@/lib/api/errors";
import { requestPasswordReset } from "@/lib/auth/api";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { FormError } from "./FormError";

/**
 * Ask for a reset link (PRD AUTH-03). The answer is the same whether or not the email
 * belongs to someone at this restaurant, so nobody can use this page to find accounts.
 */
export function ForgotPasswordForm() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await requestPasswordReset(email);
      setSent(true);
    } catch (err) {
      if (!isApiError(err)) throw err;
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  if (sent) {
    return (
      <div className="space-y-4" role="status">
        <p>
          If <strong>{email}</strong> belongs to someone here, we&apos;ve emailed a link to set a new password.
          It works once, for 30 minutes.
        </p>
        <Link href="/login" className="flex min-h-(--target-size) items-center justify-center text-green hover:underline">
          Back to sign in
        </Link>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
      <p className="text-muted">Enter the email you sign in with. We&apos;ll send a link to set a new password.</p>
      <FormError error={error} />
      <TextField
        label="Email"
        type="email"
        name="email"
        autoComplete="username"
        autoFocus
        required
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        errors={error?.fieldErrors["email"]}
      />
      <Button type="submit" busy={busy} busyLabel="Sending…">
        Send link
      </Button>
      <Link href="/login" className="flex min-h-(--target-size) items-center justify-center text-green hover:underline">
        Back to sign in
      </Link>
    </form>
  );
}
