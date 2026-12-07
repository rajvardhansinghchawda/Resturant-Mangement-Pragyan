import { AppShell } from "@/components/layout/AppShell";
import { DEFAULT_BRANDING } from "@/lib/branding";

// Branding comes from /api/v1/tenant/context once Sprint 1 adds it.
export default function TenantLayout({ children }: LayoutProps<"/">) {
  return <AppShell branding={DEFAULT_BRANDING}>{children}</AppShell>;
}
