"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useLayoutEffect, useState, type FormEvent } from "react";
import { isApiError, type ApiError } from "@/lib/api/errors";
import { login } from "@/lib/auth/api";
import { safeNext } from "@/lib/auth/redirect";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { FormError } from "./FormError";

/**
 * Email + password sign-in (PRD AUTH-01). The API's own message is shown for every
 * failure: "Email or password is wrong." (never which one), the lockout after 5 tries
 * (429), or "account suspended" (423). On success: back to `?next=` or the home page.
 */
export function LoginForm() {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  // Next.js 16 Cache Components keeps visited routes mounted inside React <Activity>;
  // reset transient form state when hidden so returning via logout doesn't leave "Sign in" disabled.
  useLayoutEffect(() => {
    return () => {
      setBusy(false);
      setPassword("");
      setError(null);
    };
  }, []);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      setPassword("");
      router.replace(next);
    } catch (err) {
      if (!isApiError(err)) throw err;
      setError(err);
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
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
      <TextField
        label="Password"
        type="password"
        name="password"
        autoComplete="current-password"
        required
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        errors={error?.fieldErrors["password"]}
      />
      <Button type="submit" busy={busy} busyLabel="Signing in…">
        Sign in
      </Button>
      <p className="text-center">
        <Link href="/forgot-password" className="inline-flex min-h-(--target-size) items-center px-1 text-green underline-offset-2 hover:underline">
          Forgot password?
        </Link>
      </p>
    </form>
  );
}
