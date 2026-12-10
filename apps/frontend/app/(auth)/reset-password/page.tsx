import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthFrame } from "@/components/auth/AuthFrame";
import { ResetPasswordForm } from "@/components/auth/ResetPasswordForm";

export const metadata: Metadata = { title: "Set a new password · Restaurant OS" };

export default function ResetPasswordPage() {
  return (
    <AuthFrame title="Set a new password">
      {/* The form reads ?uid= and ?token= from the emailed link. */}
      <Suspense fallback={<p className="text-muted">Loading…</p>}>
        <ResetPasswordForm />
      </Suspense>
    </AuthFrame>
  );
}
