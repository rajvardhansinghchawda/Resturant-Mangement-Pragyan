"use client";

import type { ReactNode } from "react";
import { useSession } from "@/components/session/SessionProvider";
import { AppShell } from "./AppShell";

/** Connects the signed-in session to the presentational AppShell. */
export function TenantShell({ children }: { children: ReactNode }) {
  const { me, branding, permissions, logout } = useSession();
  return (
    <AppShell
      branding={branding}
      permissions={permissions}
      user={{
        fullName: me.user.full_name,
        email: me.user.email,
        roleName: me.role_name,
        outlets: me.all_outlets ? "All outlets" : me.outlets.map((o) => o.name).join(", "),
      }}
      onLogout={() => void logout()}
    >
      {children}
    </AppShell>
  );
}
