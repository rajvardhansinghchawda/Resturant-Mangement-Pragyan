import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthFrame } from "@/components/auth/AuthFrame";
import { LoginForm } from "@/components/auth/LoginForm";

export const metadata: Metadata = { title: "Sign in · Restaurant OS" };

export default function LoginPage() {
  return (
    <AuthFrame title="Sign in">
      {/* LoginForm reads ?next=, which isn't known when the page is prerendered. */}
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <LoginForm />
      </Suspense>
    </AuthFrame>
  );
}
