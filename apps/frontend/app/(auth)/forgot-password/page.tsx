import type { Metadata } from "next";
import { AuthFrame } from "@/components/auth/AuthFrame";
import { ForgotPasswordForm } from "@/components/auth/ForgotPasswordForm";

export const metadata: Metadata = { title: "Forgot password · Restaurant OS" };

export default function ForgotPasswordPage() {
  return (
    <AuthFrame title="Forgot password">
      <ForgotPasswordForm />
    </AuthFrame>
  );
}
